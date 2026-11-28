#!/usr/bin/env python3
"""Paper Lab 런처: 가상환경 생성 → 의존성 설치 → 설정 로드 → 서버 실행 → 브라우저 열기.

표준 라이브러리만 사용하므로 시스템 파이썬(3.10+) 하나만 있으면 된다. Windows(start.bat)와 Linux/macOS(start.sh) 공용.
  python scripts/launcher.py              # 설치(필요 시) 후 실행
  python scripts/launcher.py --no-browser # 브라우저를 열지 않음
  python scripts/launcher.py --check      # 설치/구성만 검증하고 종료 (서버를 켜지 않음)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
REQ = ROOT / "backend" / "requirements.txt"
MARKER = VENV / ".requirements.installed"
ENV_FILE = ROOT / "paperlab.env"
ENV_EXAMPLE = ROOT / "paperlab.env.example"
DIST = ROOT / "frontend" / "dist" / "index.html"
MIN_PY = (3, 10)


def say(msg: str) -> None:
    print(f"[Paper Lab] {msg}", flush=True)


def die(msg: str, code: int = 1) -> "None":
    print(f"\n[Paper Lab] ❌ {msg}\n", flush=True)
    sys.exit(code)


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def check_python() -> None:
    if sys.version_info < MIN_PY:
        die(f"Python {MIN_PY[0]}.{MIN_PY[1]} 이상이 필요합니다 (현재 {sys.version.split()[0]}). https://www.python.org/downloads/ 에서 설치하세요.")


def ensure_venv() -> None:
    if venv_python().exists():
        return
    say("가상환경(.venv)을 만드는 중…")
    r = subprocess.run([sys.executable, "-m", "venv", str(VENV)])
    if r.returncode != 0 or not venv_python().exists():
        shutil.rmtree(VENV, ignore_errors=True)
        die("가상환경 생성에 실패했습니다. (Linux 에서는 `sudo apt install python3-venv` 가 필요할 수 있습니다)")


def deps_up_to_date() -> bool:
    return MARKER.exists() and MARKER.read_text(encoding="utf-8") == REQ.read_text(encoding="utf-8")


def ensure_deps(force: bool = False) -> None:
    if not force and deps_up_to_date():
        return
    say("필요한 패키지를 설치하는 중입니다. 처음 한 번만 1~3분 걸립니다…")
    base = [str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check"]
    r = subprocess.run(base + ["-r", str(REQ)])
    if r.returncode != 0:
        MARKER.unlink(missing_ok=True)
        die("패키지 설치에 실패했습니다. 위 오류의 마지막 10줄을 알려 주세요.\n"
            "  - 회사/학교망이면 프록시 설정이 필요할 수 있습니다: paperlab.env 에 HTTPS_PROXY=http://주소:포트 를 추가하세요.")
    MARKER.write_text(REQ.read_text(encoding="utf-8"), encoding="utf-8")


def ensure_frontend() -> None:
    if DIST.exists():
        return
    # 배포본에는 빌드 결과(frontend/dist)가 포함되어 있다. 없으면(개발 중 clone 등) Node 로 빌드를 시도한다.
    npm = shutil.which("npm")
    if not npm:
        die("frontend/dist 가 없고 Node.js(npm)도 없어 화면을 만들 수 없습니다.\n  최신 저장소를 다시 받거나 https://nodejs.org 에서 Node.js LTS 를 설치한 뒤 다시 실행하세요.")
    say("프런트엔드를 빌드하는 중… (Node.js)")
    fe = ROOT / "frontend"
    for cmd in ([npm, "ci"], [npm, "run", "build"]):
        if subprocess.run(cmd, cwd=fe, shell=(os.name == "nt")).returncode != 0:
            die("프런트엔드 빌드에 실패했습니다.")


def parse_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE 형식. '#' 주석, 빈 값(=미설정), 따옴표 허용."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v:
            out[k] = v
    return out


def ensure_env_file() -> None:
    if not ENV_FILE.exists() and ENV_EXAMPLE.exists():
        shutil.copy(ENV_EXAMPLE, ENV_FILE)
        say(f"설정 파일을 만들었습니다: {ENV_FILE.name}  (API 키 등은 선택 사항이며, 필요할 때 메모장으로 편집하세요)")


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def running_server_state(port: int) -> str:
    """이미 포트를 쓰고 있는 서버가 이 폴더의 최신 코드인지 확인한다.
    'current' | 'stale'(업데이트 전 코드로 실행 중, 또는 상태 API 를 모르는 더 옛 버전) | 'unknown'(Paper Lab 이 아니거나 응답 없음)"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=3) as r:
            body = r.read().decode("utf-8", "replace")
            ctype = r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        return "stale" if e.code == 404 else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"
    if "json" not in ctype:  # 옛 서버: 모르는 /api/status 에 화면(SPA) index.html 을 돌려준다
        return "stale" if "<div id=\"root\">" in body else "unknown"
    try:
        return "stale" if json.loads(body).get("code_stale") else "current"
    except ValueError:
        return "unknown"


def request_shutdown(port: int, wait: float = 10) -> bool:
    """실행 중인 서버에 종료 API 로 정중하게 요청하고 포트가 비워질 때까지 기다린다. 종료 API 가 없는 옛 서버는 False."""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", method="POST", headers={"X-Paperlab-Shutdown": "1"}, data=b"")
    try:
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:  # noqa: BLE001
        return False
    return wait_port_free(port, wait)


def wait_port_free(port: int, wait: float = 10) -> bool:
    end = time.time() + wait
    while time.time() < end:
        if not port_in_use(port):
            return True
        time.sleep(0.3)
    return not port_in_use(port)


# ---- 포트를 잡고 있는 프로세스(와 그 서버를 띄운 런처/실행 창)를 찾아 종료 -----------------
def _run(cmd: list[str], timeout: float = 8) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def listening_pid(port: int, run=_run) -> int | None:
    """이 포트에서 LISTEN 중인 프로세스의 PID."""
    if os.name == "nt":
        for line in run(["netstat", "-ano", "-p", "TCP"]).splitlines():
            parts = line.split()
            # 'TCP 127.0.0.1:8000 0.0.0.0:0 LISTENING 1234' — 상태 문자열은 Windows 언어에 따라 다르므로 원격 주소가 :0 인 줄을 LISTEN 으로 본다
            if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[1].rsplit(":", 1)[-1] == str(port) and parts[2].rsplit(":", 1)[-1] == "0":
                try:
                    return int(parts[-1])
                except ValueError:
                    pass
        return None
    out = run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"]).split()
    if out and out[0].isdigit():
        return int(out[0])
    m = re.search(r"pid=(\d+)", run(["ss", "-ltnpH", f"sport = :{port}"]))
    return int(m.group(1)) if m else None


def process_info(pid: int, run=_run) -> tuple[int, str] | None:
    """(부모 PID, 명령줄). 알 수 없으면 None."""
    if os.name == "nt":
        out = run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                   f"Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}' | Select-Object ParentProcessId,CommandLine | ConvertTo-Json -Compress"], timeout=15)
        try:
            d = json.loads(out)
            return int(d["ParentProcessId"]), str(d.get("CommandLine") or "")
        except (ValueError, KeyError, TypeError):
            return None
    out = run(["ps", "-o", "ppid=,args=", "-p", str(int(pid))]).strip()
    parts = out.split(None, 1)
    if len(parts) == 2 and parts[0].isdigit():
        return int(parts[0]), parts[1]
    return None


_LAUNCHER_MARKS = ("launcher.py", "start.bat", "update.bat", "start.sh")


def own_pids(info=process_info) -> set[int]:
    """이 런처 자신과 모든 상위 프로세스 (절대 종료하면 안 됨: 지금 실행 중인 start.bat 창 포함)."""
    pids, cur = {os.getpid()}, os.getpid()
    for _ in range(8):
        inf = info(cur)
        if not inf or inf[0] in pids or inf[0] <= 0:
            break
        pids.add(inf[0])
        cur = inf[0]
    return pids


def server_process_chain(pid: int, info=process_info) -> list[int]:
    """서버(uvicorn) 프로세스와, 그 서버를 띄운 옛 런처 / start.bat 창 프로세스. [서버, 런처, 창 ...] 순서."""
    chain, cur = [pid], pid
    for _ in range(3):
        inf = info(cur)  # (cur 의 부모 PID, cur 의 명령줄)
        if not inf:
            break
        parent = info(inf[0])  # (부모의 부모 PID, 부모의 명령줄)
        if parent and any(m in parent[1].lower() for m in _LAUNCHER_MARKS):
            chain.append(inf[0])
            cur = inf[0]
        else:
            break
    return chain


def is_paperlab_server(pid: int, info=process_info) -> bool:
    inf = info(pid)
    return bool(inf and "uvicorn" in inf[1].lower() and "app.main" in inf[1].lower())


def kill_pids(pids: list[int], run=_run) -> None:
    """상위(창/런처)부터 종료해야 서버가 고아로 남지 않고 창이 닫힌다. 하위 프로세스도 함께(Windows: /T)."""
    for pid in reversed(pids):
        if os.name == "nt":
            run(["taskkill", "/PID", str(pid), "/T", "/F"])
        else:
            try:
                os.kill(pid, 15)
            except OSError:
                pass


def stop_running_server(port: int, wait: float = 10, *, request=None, find=None, info=None, kill=None) -> tuple[bool, str]:
    """포트를 쓰는 기존 Paper Lab 서버를 종료한다. (성공 여부, 설명)
    1) 종료 API 로 정중하게 요청 → 2) 안 되면 포트를 잡은 프로세스와 그 서버를 띄운 런처/창을 종료.
    다른 프로그램은 건드리지 않는다: 이 서버가 Paper Lab 임이 확인될 때만 종료하고, 자기 자신과 상위 프로세스는 절대 종료하지 않는다."""
    request, find, info, kill = request or request_shutdown, find or listening_pid, info or process_info, kill or kill_pids
    if request(port, wait):
        return True, "종료 요청으로 정상 종료했습니다"
    pid = find(port)
    if pid is None:
        return wait_port_free(port, 2), "서버 프로세스를 찾지 못했습니다"
    own = own_pids(info)
    if pid in own:
        return False, "이 런처 자신이 포트를 사용 중입니다"
    ours = running_server_state(port) != "unknown" or is_paperlab_server(pid, info)
    if not ours:
        return False, f"포트 {port} 는 Paper Lab 이 아닌 다른 프로그램(PID {pid})이 사용 중입니다. 종료하지 않았습니다"
    chain = [p for p in server_process_chain(pid, info) if p not in own]
    kill(chain)
    return wait_port_free(port, wait), f"서버 프로세스 {chain} 를 종료했습니다"


def wait_ready(port: int, timeout: float = 40) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/papers", timeout=2).read()
            return True
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return False


# ---------------------------------------------------------------- 자동 업데이트 확인
TITLE = "Paper Lab 업데이트"


def git(*args: str, cwd: Path | None = None, timeout: float = 20) -> subprocess.CompletedProcess:
    """git 실행. 자격증명 프롬프트로 멈추지 않도록 터미널 입력을 막는다 (저장된 자격증명 관리자는 그대로 동작)."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    return subprocess.run(["git", *args], cwd=str(cwd or ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)


def check_for_update(root: Path | None = None, fetch_timeout: float = 10) -> dict | None:
    """원격에 새 커밋이 있는지 확인한다. git 저장소가 아니거나, git 이 없거나, 네트워크/인증 문제면 None (조용히 건너뜀).
    반환: {"behind": n, "ahead": m, "dirty": bool, "commits": [제목...], "upstream": "origin/브랜치"}"""
    root = root or ROOT
    if not (root / ".git").exists() or not shutil.which("git"):
        return None
    try:
        up = git("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", cwd=root)
        if up.returncode != 0 or "/" not in up.stdout.strip():
            return None  # 업스트림이 없는 브랜치
        upstream = up.stdout.strip()
        if git("fetch", "--quiet", upstream.split("/", 1)[0], cwd=root, timeout=fetch_timeout).returncode != 0:
            return None
        behind = int(git("rev-list", "--count", "HEAD..@{u}", cwd=root).stdout.strip() or 0)
        ahead = int(git("rev-list", "--count", "@{u}..HEAD", cwd=root).stdout.strip() or 0)
        commits: list[str] = []
        if behind:
            commits = [c for c in git("log", "--pretty=format:%s", "-n", "8", "HEAD..@{u}", cwd=root).stdout.splitlines() if c.strip()]
        dirty = bool(git("status", "--porcelain", "--untracked-files=no", cwd=root).stdout.strip())
        return {"behind": behind, "ahead": ahead, "dirty": dirty, "commits": commits, "upstream": upstream}
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return None


def update_message(info: dict) -> str:
    lines = [f"새 업데이트가 {info['behind']}개 있습니다.", ""]
    lines += [f"  • {c[:90]}" for c in info["commits"]]
    if info["behind"] > len(info["commits"]):
        lines.append(f"  … 외 {info['behind'] - len(info['commits'])}개")
    lines += ["", "지금 자동으로 업데이트하고 시작할까요?", "  [예] 업데이트 후 시작   [아니요] 업데이트 없이 시작"]
    if info["dirty"]:
        lines += ["", "※ 수정한 파일이 있습니다. 충돌하면 업데이트를 건너뛰고 현재 버전으로 시작합니다."]
    return "\n".join(lines)


def confirm_dialog(title: str, message: str) -> bool | None:
    """경고 창으로 예/아니요를 묻는다. True=예, False=아니요, None=물어볼 수단이 없음(창도 터미널도 없음)."""
    if os.name == "nt":
        try:
            import ctypes

            # MB_YESNO | MB_ICONWARNING | MB_TOPMOST — 표준 라이브러리만 사용 (tkinter 설치 여부와 무관)
            return ctypes.windll.user32.MessageBoxW(0, message, title, 0x4 | 0x30 | 0x40000) == 6
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            import tkinter
            from tkinter import messagebox

            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            ans = messagebox.askyesno(title, message, icon="warning", parent=root)
            root.destroy()
            return bool(ans)
        except Exception:  # noqa: BLE001  (디스플레이 없음/tkinter 없음)
            pass
    if sys.stdin and sys.stdin.isatty():
        print(f"\n[{title}]\n{message}\n", flush=True)
        return input("업데이트할까요? [Y/n] ").strip().lower() in ("", "y", "yes", "예")
    return None


def apply_update(root: Path | None = None) -> tuple[bool, str]:
    try:
        r = git("pull", "--ff-only", cwd=root or ROOT, timeout=120)
    except (subprocess.TimeoutExpired, OSError) as e:
        return False, f"{type(e).__name__}"
    return r.returncode == 0, (r.stderr or r.stdout).strip()[-400:]


def maybe_update(mode: str, root: Path | None = None, ask=confirm_dialog) -> str:
    """시작 시 업데이트 확인. 결과: 'updated' | 'declined' | 'failed' | 'none' | 'skipped'.
    mode: ask(기본, 경고 창으로 확인) | auto(묻지 않고 업데이트) | off(확인 안 함). 어떤 경우에도 실패하면 현재 버전으로 계속 시작한다."""
    if mode == "off":
        return "skipped"
    info = check_for_update(root)
    if info is None:
        return "skipped"
    if info["behind"] == 0:
        return "none"
    if info["ahead"] > 0:
        say(f"업데이트 {info['behind']}개가 있지만 이 폴더에 로컬 커밋이 있어 자동 업데이트를 건너뜁니다. 직접 `git pull` 하세요.")
        return "skipped"
    if mode != "auto":
        ans = ask(TITLE, update_message(info))
        if ans is None:
            say(f"업데이트 {info['behind']}개가 있습니다 (창을 띄울 수 없어 건너뜀). update.bat 으로 업데이트하세요.")
            return "skipped"
        if not ans:
            say("업데이트 없이 시작합니다.")
            return "declined"
    say("업데이트하는 중…")
    ok, msg = apply_update(root)
    if ok:
        say("✅ 업데이트했습니다. 새 버전으로 시작합니다.")
        return "updated"
    say(f"⚠️ 업데이트하지 못했습니다 (현재 버전으로 시작합니다): {msg}")
    return "failed"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--check", action="store_true", help="설치/구성만 검증하고 종료")
    ap.add_argument("--reinstall", action="store_true", help="패키지를 다시 설치")
    ap.add_argument("--no-update-check", action="store_true", help="시작 시 업데이트 확인을 하지 않음")
    a = ap.parse_args(argv)

    check_python()
    ensure_env_file()

    # 시작 시 업데이트 확인 (paperlab.env 의 PAPERLAB_UPDATE_CHECK = ask(기본) | auto | off)
    mode = parse_env_file(ENV_FILE).get("PAPERLAB_UPDATE_CHECK", "ask").lower()
    if not (a.check or a.no_update_check or os.environ.get("PAPERLAB_UPDATED")) and maybe_update(mode) == "updated":
        # 런처 자신도 바뀌었을 수 있으므로 새 코드로 다시 시작한다 (무한 반복 방지 플래그)
        r = subprocess.run([sys.executable, str(Path(__file__).resolve()), *(argv if argv is not None else sys.argv[1:])], env={**os.environ, "PAPERLAB_UPDATED": "1"})
        return r.returncode
    ensure_venv()
    ensure_deps(force=a.reinstall)
    ensure_frontend()

    env = {**os.environ, "PYTHONUTF8": "1", **parse_env_file(ENV_FILE)}
    port = int(env.get("PAPERLAB_PORT", "8000"))
    py = str(venv_python())

    # 설치 검증: 앱이 import 되는지
    r = subprocess.run([py, "-c", "import app.main"], cwd=ROOT / "backend", env=env, capture_output=True, text=True)
    if r.returncode != 0:
        die("앱을 불러오지 못했습니다:\n" + r.stderr[-1500:] + "\n(패키지가 깨졌다면 `start.bat --reinstall` 로 다시 설치해 보세요)")
    if a.check:
        say("✅ 설치와 구성이 정상입니다.")
        return 0

    url = f"http://localhost:{port}"
    if port_in_use(port):
        if env.get("PAPERLAB_ON_RUNNING", "restart").lower() == "open":
            say(f"이미 실행 중인 서버가 있어 브라우저만 엽니다: {url}")
            if not a.no_browser:
                webbrowser.open(url)
            return 0
        say("이미 실행 중인 서버가 있습니다. 기존 서버 창을 종료하고 다시 시작합니다…")
        ok, why = stop_running_server(port)
        if not ok:
            die(f"기존 서버를 종료하지 못했습니다: {why}\n  이전에 켜 둔 실행 창(start.bat)을 직접 닫은 뒤 다시 실행해 주세요.")
        say(f"✅ 기존 서버를 종료했습니다 ({why})")

    keys = [k for k in ("PAPERLAB_S2_API_KEY", "PAPERLAB_OPENALEX_API_KEY", "PAPERLAB_GITHUB_TOKEN") if env.get(k)]
    say(f"데이터 폴더: {env.get('PAPERLAB_DATA', ROOT / 'data')}")
    say("외부 API 키: " + (", ".join(keys) if keys else "없음 (선택 사항 — 관련 연구/코드 탐색이 느리거나 일부 제한될 수 있음)"))
    say(f"서버를 시작합니다: {url}   (종료: 이 창에서 Ctrl+C)")
    proc = subprocess.Popen([py, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT / "backend", env=env)
    try:
        if wait_ready(port):
            say(f"✅ 준비되었습니다. 브라우저에서 {url} 을 여세요.")
            if not a.no_browser:
                webbrowser.open(url)
        else:
            say("서버가 40초 안에 응답하지 않았습니다. 위 로그를 확인하세요.")
        return proc.wait()
    except KeyboardInterrupt:
        say("종료합니다…")
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
        return 0


if __name__ == "__main__":
    sys.exit(main())
