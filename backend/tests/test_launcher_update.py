"""시작 시 업데이트 확인: 실제 로컬 git 저장소(원격/개발자/사용자)로 검증."""
import importlib.util
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("launcher", ROOT / "scripts" / "launcher.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def g(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(autouse=True)
def git_identity(monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def repos(tmp_path):
    remote, dev, user = tmp_path / "remote.git", tmp_path / "dev", tmp_path / "user"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(dev)], check=True, capture_output=True)
    (dev / "app.txt").write_text("v1\n")
    g(dev, "add", "."), g(dev, "commit", "-qm", "첫 커밋"), g(dev, "push", "-q", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(remote), str(user)], check=True, capture_output=True)

    def publish(name="app.txt", text="v2\n", msg="새 기능 추가"):
        (dev / name).write_text(text)
        g(dev, "add", "."), g(dev, "commit", "-qm", msg), g(dev, "push", "-q", "origin", "main")

    return types.SimpleNamespace(remote=remote, dev=dev, user=user, publish=publish)


class Ask:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, title, message):
        self.calls.append((title, message))
        return self.answer


def test_no_update_means_no_prompt(repos):
    ask = Ask(True)
    assert launcher.check_for_update(repos.user)["behind"] == 0
    assert launcher.maybe_update("ask", repos.user, ask) == "none" and ask.calls == []


def test_update_available_prompts_with_changes_and_applies_on_yes(repos):
    repos.publish(msg="관련 연구 탭 개선")
    info = launcher.check_for_update(repos.user)
    assert info["behind"] == 1 and info["ahead"] == 0 and info["dirty"] is False
    assert info["commits"] == ["관련 연구 탭 개선"] and info["upstream"] == "origin/main"
    ask = Ask(True)
    assert launcher.maybe_update("ask", repos.user, ask) == "updated"
    title, msg = ask.calls[0]
    assert title == "Paper Lab 업데이트" and "새 업데이트가 1개" in msg and "관련 연구 탭 개선" in msg and "지금 자동으로 업데이트" in msg
    assert (repos.user / "app.txt").read_text() == "v2\n"  # 실제로 반영됨
    assert launcher.check_for_update(repos.user)["behind"] == 0


def test_declining_keeps_current_version(repos):
    repos.publish()
    assert launcher.maybe_update("ask", repos.user, Ask(False)) == "declined"
    assert (repos.user / "app.txt").read_text() == "v1\n"


def test_modes_off_and_auto(repos):
    repos.publish()
    ask = Ask(False)
    assert launcher.maybe_update("off", repos.user, ask) == "skipped" and ask.calls == []
    assert (repos.user / "app.txt").read_text() == "v1\n"
    assert launcher.maybe_update("auto", repos.user, ask) == "updated" and ask.calls == []  # 묻지 않고 업데이트
    assert (repos.user / "app.txt").read_text() == "v2\n"


def test_cannot_ask_skips_safely(repos):
    repos.publish()
    assert launcher.maybe_update("ask", repos.user, Ask(None)) == "skipped"
    assert (repos.user / "app.txt").read_text() == "v1\n"


def test_not_a_git_repo_or_no_upstream_or_offline_is_silent(repos, tmp_path):
    assert launcher.check_for_update(tmp_path / "plain") is None  # .git 없음 (ZIP 으로 받은 경우)
    (tmp_path / "plain").mkdir()
    assert launcher.maybe_update("ask", tmp_path / "plain", Ask(True)) == "skipped"
    g(repos.user, "checkout", "-q", "-b", "local-only")  # 업스트림 없는 브랜치
    assert launcher.check_for_update(repos.user) is None
    g(repos.user, "checkout", "-q", "main")
    repos.publish()
    repos.remote.rename(repos.remote.parent / "gone.git")  # 네트워크/원격 접근 불가
    ask = Ask(True)
    assert launcher.maybe_update("ask", repos.user, ask) == "skipped" and ask.calls == []


def test_local_commits_block_auto_update(repos):
    (repos.user / "mine.txt").write_text("x")
    g(repos.user, "add", "."), g(repos.user, "commit", "-qm", "내 변경")
    repos.publish()
    ask = Ask(True)
    assert launcher.maybe_update("ask", repos.user, ask) == "skipped" and ask.calls == []  # fast-forward 불가 → 묻지도 않음
    assert (repos.user / "app.txt").read_text() == "v1\n"


def test_dirty_tree_conflict_fails_gracefully_but_nonconflicting_dirty_is_ok(repos):
    (repos.user / "app.txt").write_text("내가 수정함\n")
    repos.publish(name="app.txt", text="v2\n")  # 같은 파일을 서버도 수정 → 충돌
    ask = Ask(True)
    assert launcher.maybe_update("ask", repos.user, ask) == "failed"
    assert "수정한 파일이 있습니다" in ask.calls[0][1]  # 경고에 표시됨
    assert (repos.user / "app.txt").read_text() == "내가 수정함\n"  # 사용자의 변경은 보존
    g(repos.user, "checkout", "--", "app.txt")
    (repos.user / "app.txt").write_text("로컬 수정\n")
    g(repos.user, "stash", "-q")
    (repos.user / "other.txt").write_text("o")  # 추적되지 않는 파일은 dirty 로 보지 않음
    assert launcher.check_for_update(repos.user)["dirty"] is False


def test_message_truncates_long_change_lists(repos):
    for i in range(10):
        repos.publish(text=f"v{i}\n", msg=f"변경 {i}")
    msg = launcher.update_message(launcher.check_for_update(repos.user))
    assert "새 업데이트가 10개" in msg and "외 2개" in msg and msg.count("•") == 8


def test_main_restarts_with_new_code_after_update_and_does_not_loop(monkeypatch):
    runs = []
    monkeypatch.setattr(launcher, "maybe_update", lambda mode: "updated")
    monkeypatch.setattr(launcher.subprocess, "run", lambda cmd, **k: runs.append((cmd, k)) or types.SimpleNamespace(returncode=7))
    monkeypatch.delenv("PAPERLAB_UPDATED", raising=False)
    assert launcher.main(["--no-browser"]) == 7
    cmd, kw = runs[0]
    assert cmd[1].endswith("launcher.py") and "--no-browser" in cmd and kw["env"]["PAPERLAB_UPDATED"] == "1"  # 재시작 + 반복 방지 플래그

    # 재시작된 프로세스(PAPERLAB_UPDATED=1)와 --check / --no-update-check 는 확인 자체를 건너뛴다
    def must_not_run(mode):
        raise AssertionError("업데이트 확인이 실행되면 안 됨")

    class Stop(Exception):
        pass

    def stop(*a, **k):
        raise Stop

    monkeypatch.setattr(launcher, "maybe_update", must_not_run)
    monkeypatch.setattr(launcher, "ensure_venv", stop)
    monkeypatch.setenv("PAPERLAB_UPDATED", "1")
    with pytest.raises(Stop):
        launcher.main([])
    monkeypatch.delenv("PAPERLAB_UPDATED")
    for flag in (["--check"], ["--no-update-check"]):
        with pytest.raises(Stop):
            launcher.main(flag)


def test_confirm_dialog_windows_uses_native_warning_box(monkeypatch):
    seen = {}

    def box(hwnd, msg, title, flags):
        seen.update(msg=msg, title=title, flags=flags)
        return seen.get("ret", 6)

    fake = types.SimpleNamespace(windll=types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=box)))
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    monkeypatch.setattr(launcher.os, "name", "nt")
    assert launcher.confirm_dialog("제목", "본문") is True
    assert seen["flags"] == 0x4 | 0x30 | 0x40000 and seen["title"] == "제목"  # 예/아니요 + 경고 아이콘 + 항상 위
    seen["ret"] = 7
    assert launcher.confirm_dialog("제목", "본문") is False  # '아니요'


def test_confirm_dialog_without_gui_or_terminal_returns_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "tkinter", None)  # 창을 띄울 수 없는 환경 (개발 PC 에서 실제 창이 뜨지 않게 차단)
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: False))
    assert launcher.confirm_dialog("t", "m") is None
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    assert launcher.confirm_dialog("t", "m") is False
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert launcher.confirm_dialog("t", "m") is True  # 엔터 = 예


# ---------------- 실행 중인 (구버전) 서버 처리 ----------------
import json as _json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer


def serve(handler_cls):
    srv = HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def make_handler(status_body, status_ctype="application/json", status_code=200, shutdown_code=None, on_shutdown=None):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status_code)
            self.send_header("Content-Type", status_ctype)
            self.end_headers()
            self.wfile.write(status_body.encode())

        def do_POST(self):
            if shutdown_code is None or self.headers.get("X-Paperlab-Shutdown") != "1":
                self.send_response(405)
                self.end_headers()
                return
            self.send_response(shutdown_code)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')
            if on_shutdown:
                on_shutdown(self.server)

        def log_message(self, *a):
            pass

    return H


def test_running_server_state_detection():
    spa = '<!doctype html><html><body><div id="root"></div></body></html>'
    cases = [
        (make_handler(_json.dumps({"code_stale": False})), "current"),
        (make_handler(_json.dumps({"code_stale": True})), "stale"),  # 서버 시작 후 코드가 업데이트됨
        (make_handler(spa, "text/html"), "stale"),  # 상태 API 를 모르는 옛 서버 (SPA index.html 응답)
        (make_handler("nope", "text/plain", status_code=404), "stale"),
        (make_handler("<html>다른 서비스</html>", "text/html"), "unknown"),  # Paper Lab 이 아님
        (make_handler("not json", "application/json"), "unknown"),
    ]
    for h, want in cases:
        srv = serve(h)
        try:
            assert launcher.running_server_state(srv.server_port) == want, (want, h)
        finally:
            srv.shutdown()
    assert launcher.running_server_state(1) == "unknown"  # 연결 불가


def test_request_shutdown_requires_support_and_waits_for_port_release():
    # 종료 API 가 없는 옛 서버: 정중한 요청은 실패 (그 다음 단계로 직접 종료)
    old = serve(make_handler("{}", shutdown_code=None))
    try:
        assert launcher.request_shutdown(old.server_port, wait=1) is False
    finally:
        old.shutdown()
    new = serve(make_handler("{}", shutdown_code=200, on_shutdown=lambda s: threading.Thread(target=lambda: (s.shutdown(), s.server_close()), daemon=True).start()))
    assert launcher.request_shutdown(new.server_port, wait=5) is True
    assert launcher.port_in_use(new.server_port) is False
    stuck = serve(make_handler("{}", shutdown_code=200))  # 요청은 받았지만 포트가 비워지지 않음
    try:
        assert launcher.request_shutdown(stuck.server_port, wait=1) is False
    finally:
        stuck.shutdown()


NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1004
  TCP    127.0.0.1:8000         0.0.0.0:0              수신 대기       4242
  TCP    127.0.0.1:8000         127.0.0.1:51514        ESTABLISHED     4242
  TCP    127.0.0.1:51514        127.0.0.1:8000         ESTABLISHED     7777
  TCP    [::1]:8001             [::]:0                 LISTENING       5151
"""


def test_listening_pid_parsing_windows_and_posix(monkeypatch):
    monkeypatch.setattr(launcher.os, "name", "nt")
    run = lambda cmd, timeout=8: NETSTAT  # noqa: E731
    assert launcher.listening_pid(8000, run) == 4242  # 한국어 Windows('수신 대기')처럼 상태 문자열이 달라도 인식
    assert launcher.listening_pid(8001, run) == 5151 and launcher.listening_pid(9999, run) is None
    assert launcher.listening_pid(51514, run) is None  # 클라이언트 쪽 연결(원격 포트가 :0 이 아님)은 LISTEN 이 아님
    monkeypatch.setattr(launcher.os, "name", "posix")
    assert launcher.listening_pid(8000, lambda cmd, timeout=8: "1234\n") == 1234
    ss = lambda cmd, timeout=8: "" if cmd[0] == "lsof" else 'LISTEN 0 2048 127.0.0.1:8000 0.0.0.0:* users:(("python3",pid=999,fd=6))'  # noqa: E731
    assert launcher.listening_pid(8000, ss) == 999
    assert launcher.listening_pid(8000, lambda cmd, timeout=8: "") is None


def test_process_info_parsing(monkeypatch):
    monkeypatch.setattr(launcher.os, "name", "posix")
    assert launcher.process_info(5, lambda cmd, timeout=8: "  321 python -m uvicorn app.main:app --port 8000\n") == (321, "python -m uvicorn app.main:app --port 8000")
    assert launcher.process_info(5, lambda cmd, timeout=8: "") is None
    monkeypatch.setattr(launcher.os, "name", "nt")
    ps = lambda cmd, timeout=8: '{"ParentProcessId":77,"CommandLine":"python.exe -m uvicorn app.main:app"}'  # noqa: E731
    assert launcher.process_info(5, ps) == (77, "python.exe -m uvicorn app.main:app")
    assert launcher.process_info(5, lambda cmd, timeout=8: "garbage") is None


# 프로세스 트리: cmd.exe(start.bat) ← python(launcher.py) ← python(uvicorn app.main) : 옛 서버 창
TREE = {
    100: (1, "explorer.exe"),
    200: (100, 'cmd.exe /c ""C:\\PaperLab\\start.bat" "'),      # 옛 start.bat 창
    300: (200, "python.exe scripts\\launcher.py"),             # 옛 런처
    400: (300, "python.exe -m uvicorn app.main:app --port 8000"),  # 옛 서버
    500: (100, 'cmd.exe /c ""C:\\PaperLab\\start.bat" "'),      # 지금 실행한 새 start.bat 창 (자기 자신의 상위)
    600: (500, "python.exe scripts\\launcher.py"),             # 이 런처
    900: (1, "notepad.exe"),
}


def test_chain_includes_old_launcher_and_window_but_never_ourselves(monkeypatch):
    info = lambda pid: TREE.get(pid)  # noqa: E731
    assert launcher.server_process_chain(400, info) == [400, 300, 200]  # 서버 ← 런처 ← 창
    monkeypatch.setattr(launcher.os, "getpid", lambda: 600)
    assert launcher.own_pids(info) == {600, 500, 100, 1} or launcher.own_pids(info) >= {600, 500, 100}
    killed = []
    ok, why = launcher.stop_running_server(8000, wait=0, request=lambda p, w: False, find=lambda p: 400, info=info, kill=lambda ch: killed.append(ch))
    assert killed == [[400, 300, 200]]  # 새 창(500/600)과 공통 부모(100, explorer)는 포함되지 않는다
    assert "400" in why


def test_stop_never_kills_other_programs_or_itself(monkeypatch):
    info = lambda pid: TREE.get(pid)  # noqa: E731
    monkeypatch.setattr(launcher, "running_server_state", lambda port: "unknown")
    killed = []
    kill = lambda ch: killed.append(ch)  # noqa: E731
    ok, why = launcher.stop_running_server(8000, wait=0, request=lambda p, w: False, find=lambda p: 900, info=info, kill=kill)
    assert ok is False and "다른 프로그램" in why and killed == []  # 메모장(다른 프로그램)이 포트를 쓰면 종료하지 않는다
    monkeypatch.setattr(launcher.os, "getpid", lambda: 600)
    ok, why = launcher.stop_running_server(8000, wait=0, request=lambda p, w: False, find=lambda p: 600, info=info, kill=kill)
    assert ok is False and "자신" in why and killed == []  # 자기 자신
    ok, why = launcher.stop_running_server(8000, wait=0, request=lambda p, w: False, find=lambda p: 500, info=info, kill=kill)
    assert ok is False and killed == []  # 자신의 상위(현재 start.bat 창)
    # 응답이 없는 Paper Lab 서버(상태 확인 불가)라도 명령줄이 uvicorn app.main 이면 종료 대상
    ok, why = launcher.stop_running_server(8000, wait=0, request=lambda p, w: False, find=lambda p: 400, info=info, kill=kill)
    assert killed == [[400, 300, 200]]


def test_stop_prefers_graceful_request(monkeypatch):
    called = []
    ok, why = launcher.stop_running_server(8000, request=lambda p, w: True, find=lambda p: called.append("find"), kill=lambda ch: called.append("kill"))
    assert ok and called == []  # 정중한 종료가 성공하면 프로세스를 찾거나 종료하지 않는다


def test_main_always_replaces_running_server(monkeypatch):
    seq = {"in_use": [True]}
    monkeypatch.setattr(launcher, "maybe_update", lambda mode: "none")
    monkeypatch.setattr(launcher, "ensure_venv", lambda: None)
    monkeypatch.setattr(launcher, "ensure_deps", lambda force=False: None)
    monkeypatch.setattr(launcher, "ensure_frontend", lambda: None)
    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stderr=""))
    monkeypatch.setattr(launcher, "port_in_use", lambda port: seq["in_use"].pop(0) if seq["in_use"] else False)
    monkeypatch.setattr(launcher, "confirm_dialog", lambda t, m: pytest.fail("묻지 않고 바로 교체해야 함"))
    stopped = []
    monkeypatch.setattr(launcher, "stop_running_server", lambda port, wait=10: stopped.append(port) or (True, "종료함"))

    class Started(Exception):
        pass

    def fake_popen(*a, **k):
        raise Started

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    for state in ("current", "stale", "unknown"):  # 버전과 무관하게 항상 교체
        seq["in_use"] = [True]
        stopped.clear()
        with pytest.raises(Started):
            launcher.main(["--no-browser", "--no-update-check"])
        assert stopped == [8000]
    # 종료에 실패하면 이유와 함께 알리고 멈춘다 (이전 서버로 조용히 접속시키지 않는다)
    seq["in_use"] = [True]
    monkeypatch.setattr(launcher, "stop_running_server", lambda port, wait=10: (False, "포트 8000 는 Paper Lab 이 아닌 다른 프로그램(PID 9)이 사용 중입니다. 종료하지 않았습니다"))
    with pytest.raises(SystemExit):
        launcher.main(["--no-browser", "--no-update-check"])


def test_on_running_open_mode_keeps_old_behaviour(monkeypatch, tmp_path):
    env = tmp_path / "paperlab.env"
    env.write_text("PAPERLAB_ON_RUNNING=open\n")
    monkeypatch.setattr(launcher, "ENV_FILE", env)
    monkeypatch.setattr(launcher, "maybe_update", lambda mode: "none")
    monkeypatch.setattr(launcher, "ensure_venv", lambda: None)
    monkeypatch.setattr(launcher, "ensure_deps", lambda force=False: None)
    monkeypatch.setattr(launcher, "ensure_frontend", lambda: None)
    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=0, stderr=""))
    monkeypatch.setattr(launcher, "port_in_use", lambda port: True)
    monkeypatch.setattr(launcher, "stop_running_server", lambda port, wait=10: pytest.fail("종료하면 안 됨"))
    opened = []
    monkeypatch.setattr(launcher.webbrowser, "open", lambda u: opened.append(u))
    assert launcher.main(["--no-update-check"]) == 0 and opened
