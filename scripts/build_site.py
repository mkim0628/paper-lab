#!/usr/bin/env python3
"""site/apps/* 를 스캔해 site/index.html(갤러리)을 생성한다. 표준 라이브러리만 사용.

앱 폴더 규칙: site/apps/<slug>/index.html (필수), meta.json (선택)
meta.json 예: {"title": "...", "paper": "논문 제목", "arxiv": "2401.00001", "description": "...", "date": "2026-12-01"}
`_` 로 시작하는 폴더는 갤러리에서 제외된다.
"""
import html, json, re, sys
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
APPS = SITE / "apps"


def read_meta(d: Path) -> dict:
    meta = {}
    mf = d / "meta.json"
    if mf.exists():
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"warn: {mf} 파싱 실패: {e}", file=sys.stderr)
    if "title" not in meta:
        m = re.search(r"<title>(.*?)</title>", (d / "index.html").read_text(encoding="utf-8", errors="ignore"), re.I | re.S)
        meta["title"] = html.unescape(m.group(1).strip()) if m and m.group(1).strip() else d.name
    return meta


def card(d: Path, m: dict) -> str:
    e = lambda k: html.escape(str(m.get(k, "")))
    paper = ""
    if m.get("paper"):
        link = f' · <a href="https://arxiv.org/abs/{e("arxiv")}">arXiv:{e("arxiv")}</a>' if m.get("arxiv") else ""
        paper = f'<div class="paper">📄 {e("paper")}{link}</div>'
    desc = f'<p>{e("description")}</p>' if m.get("description") else ""
    date = f'<span class="date">{e("date")}</span>' if m.get("date") else ""
    return (f'<article><a class="open" href="apps/{html.escape(d.name)}/">{e("title")}</a>{date}'
            f'{paper}{desc}</article>')


def main() -> None:
    items = []
    for d in sorted(APPS.iterdir()) if APPS.exists() else []:
        if d.is_dir() and not d.name.startswith("_") and (d / "index.html").exists():
            items.append((d, read_meta(d)))
    items.sort(key=lambda x: str(x[1].get("date", "")), reverse=True)
    cards = "\n".join(card(d, m) for d, m in items) or "<p>아직 등록된 앱이 없습니다.</p>"
    page = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Paper Lab — 논문 분석 앱</title>
<style>
:root{{--bg:#fff;--fg:#1a1a1a;--card:#f6f7f9;--bd:#e1e4e8;--ac:#2563eb}}
@media(prefers-color-scheme:dark){{:root{{--bg:#111;--fg:#e8e8e8;--card:#1b1b1d;--bd:#333;--ac:#7aa7ff}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,sans-serif}}
main{{max-width:880px;margin:0 auto;padding:32px 16px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}}
article{{background:var(--card);border:1px solid var(--bd);border-radius:10px;padding:14px 16px}}
.open{{font-weight:600;font-size:1.05em;color:var(--ac);text-decoration:none}}
.paper,.date{{font-size:.85em;opacity:.75}} .date{{float:right}} p{{margin:.4em 0 0;font-size:.92em}}
a{{color:var(--ac)}}
</style></head><body><main>
<h1>Paper Lab</h1>
<p>논문 분석 자료와 인터랙티브 웹앱 모음. <a href="https://github.com/mkim0628/paper-lab">GitHub</a></p>
<div class="grid">
{cards}
</div></main></body></html>
"""
    (SITE / "index.html").write_text(page, encoding="utf-8")
    print(f"site/index.html 생성: 앱 {len(items)}개")


if __name__ == "__main__":
    main()
