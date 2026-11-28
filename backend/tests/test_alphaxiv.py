import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import alphaxiv, config, storage

LONG = "Self attention lets every position exchange information with every other position in a single layer. " * 3

# alphaXiv /abs 페이지와 같은 구조를 흉내낸 합성 HTML (실제 페이지 문구는 쓰지 않음)
PAGE = f"""<html><head><title>Example Paper Title | alphaXiv</title><script>var x = "<p>script text must be ignored</p>";</script></head><body>
<header><h2>Not the overview</h2></header>
<section><h2>AI Overview</h2><button aria-label="Copy overview">Copy</button>
<div class="markdown-content blog-post mx-auto"><p>{LONG}<button class="cite"><sup>[p<!-- -->2<!-- -->]</sup></button></p>
<figure><picture><source srcset="x"/><img alt="Table of results" src="https://paper-assets.alphaxiv.org/paper-figures/abc/1.png"/></picture></figure>
<img alt="tracker" src="https://evil.example.com/pixel.png"/>
<h2><span><a data-heading-control="true" href="#why-it-works"><svg><path d="M0 0"/></svg></a><span>Why it works</span></span></h2>
<p>The score is <strong>28.4</strong> at <em>2.3</em> × 10<sup>19</sup> FLOPs, with d<sub>k</sub> = 64 and x<sup>n+1</sup> and y<sup>abc</sup>. See <a href="/abs/1409.0473">Bahdanau</a>, <a href="#why-it-works">here</a>, <a href="javascript:alert(1)">bad</a> and <a href="https://example.org/x">ext</a>.<button><sup>[p 8, 9]</sup></button> <button><sup>[p 3–5]</sup></button></p>
<h3>Details</h3><ul><li>first <code>point</code></li><li>second point</li></ul><ol><li>one</li><li>two</li></ol>
<button>Show more UI text must be ignored</button><svg><text>svg text ignored</text></svg>
</div></section>
<section><h2>Discussion</h2><p>A commenter's question that must NOT be imported.</p></section></body></html>"""

EMPTY = "<html><head><title>Other | alphaXiv</title></head><body><section><h2>AI Overview</h2><button>Generate</button></section></body></html>"


def test_parse_page_converts_structure():
    r = alphaxiv.parse_page(PAGE)
    md = r["markdown"]
    assert r["available"] and r["title"] == "Example Paper Title"
    assert md.startswith("Self attention lets every position")
    assert "[p.2]" in md and "[p.8][p.9]" in md and "[p.3]–[p.5]" in md  # 인용 정규화 ([p 2] → [p.2])
    assert "\n## Why it works\n" in md and "### Details" in md  # 제목 앵커/svg 제거
    assert "**28.4**" in md and "*2.3*" in md and "10¹⁹" in md and "d₍k₎" not in md and "d_(k)" in md  # 강조/위첨자/아래첨자
    assert "xⁿ⁺¹" in md and "y^(abc)" in md
    assert "[Bahdanau](https://arxiv.org/abs/1409.0473)" in md and "[ext](https://example.org/x)" in md
    assert "javascript:" not in md and "alert" not in md  # 위험한 링크는 텍스트만 남김
    assert "here" in md and "(#why-it-works)" not in md  # 문서 내부 앵커 링크 제거
    assert "- first `point`" in md and "- second point" in md and "- one" in md
    assert "![Table of results](https://paper-assets.alphaxiv.org/paper-figures/abc/1.png)" in md
    assert "evil.example.com" not in md and r["n_figures"] == 1  # 허용된 CDN 이미지만
    for forbidden in ("script text", "Not the overview", "Show more UI", "svg text", "commenter", "Copy"):
        assert forbidden not in md, forbidden
    assert r["n_citations"] >= 4


def test_parse_page_without_overview_is_unavailable():
    r = alphaxiv.parse_page(EMPTY)
    assert r["available"] is False and r["markdown"] == "" and r["title"] == "Other"
    assert alphaxiv.parse_page("<html>garbage <div")["available"] is False  # 깨진 HTML 에도 예외 없음


def run_fetch(handler, aid="1706.03762"):
    config.ALPHAXIV_MIN_INTERVAL = 0

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await alphaxiv.fetch(aid, client=c)

    return asyncio.run(go())


def test_fetch_is_polite_and_handles_statuses():
    seen = []

    def ok(req):
        seen.append(req)
        return httpx.Response(200, text=PAGE)

    r = run_fetch(ok)
    assert len(seen) == 1  # 요청은 정확히 1건
    assert str(seen[0].url) == "https://www.alphaxiv.org/abs/1706.03762" and seen[0].method == "GET"
    assert "paper-lab" in seen[0].headers["user-agent"]  # 식별 가능한 UA (브라우저 위장 없음)
    assert r["available"] and r["source_url"].endswith("/abs/1706.03762") and r["fetched_at"]
    assert run_fetch(lambda q: httpx.Response(200, text=EMPTY))["reason"].startswith("alphaXiv 에 이 논문의 AI 개요가 아직 없습니다")
    assert run_fetch(lambda q: httpx.Response(404))["available"] is False
    with pytest.raises(alphaxiv.AlphaxivError, match="HTTP 503"):
        run_fetch(lambda q: httpx.Response(503))

    def boom(req):
        raise httpx.ConnectError("x")

    with pytest.raises(alphaxiv.AlphaxivError, match="연결하지 못했습니다"):
        run_fetch(boom)


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import codefinder, related

    monkeypatch.setattr(config, "PAPERS_DIR", tmp_path / "papers")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    off = lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(404)))  # noqa: E731
    monkeypatch.setattr(codefinder, "_client", off)
    monkeypatch.setattr(related, "_client", off)
    from app.main import app

    with TestClient(app) as c:
        yield c


META = {"arxiv_id": "1706.03762", "version": "1706.03762v7", "title": "T", "abstract": "a", "authors": ["A"], "categories": ["cs.CL"],
        "abs_url": "x", "published": "", "updated": "", "primary_category": "cs.CL", "doi": "", "comment": "", "journal_ref": ""}


def test_api_fetch_caches_and_reports_errors(client, monkeypatch):
    storage.create(META)
    assert client.get("/api/papers/1706.03762/alphaxiv").json() == {"fetched": False}  # 자동 요청 없음
    calls = []

    async def fake_fetch(aid, client=None):
        calls.append(aid)
        return {"arxiv_id": aid, "source_url": f"https://www.alphaxiv.org/abs/{aid}", "fetched_at": "2026-01-01T00:00:00+00:00", **alphaxiv.parse_page(PAGE)}

    monkeypatch.setattr(alphaxiv, "fetch", fake_fetch)
    r = client.post("/api/papers/1706.03762/alphaxiv/fetch").json()
    assert r["available"] and r["fetched"] and "## Why it works" in r["markdown"] and calls == ["1706.03762"]
    cached = client.get("/api/papers/1706.03762/alphaxiv").json()
    assert cached["markdown"] == r["markdown"] and calls == ["1706.03762"]  # 조회(GET)는 외부 요청을 하지 않는다
    assert (storage.paper_dir("1706.03762") / "alphaxiv.json").exists()

    async def failing(aid, client=None):
        raise alphaxiv.AlphaxivError("alphaXiv 응답 오류 (HTTP 503)")

    monkeypatch.setattr(alphaxiv, "fetch", failing)
    r = client.post("/api/papers/1706.03762/alphaxiv/fetch")
    assert r.status_code == 502 and "503" in r.json()["detail"]
    assert client.get("/api/papers/1706.03762/alphaxiv").json()["available"] is True  # 실패해도 이전 저장본 유지
    assert client.get("/api/papers/not-an-id/alphaxiv").status_code == 400


# ---------------- 번역: 브라우저 번역 페이지 / LLM 번역 ----------------
HOSTILE = """## Title <script>alert(1)</script>

A paragraph with <img src=x onerror=alert(2)> and **bold** and *em* and `co<de>` and [link](https://example.org/a?b=1&c=2) and [bad](javascript:alert(3)) and [p.4].

![ok](https://paper-assets.alphaxiv.org/paper-figures/a/b.png)

![evil](https://evil.example.com/x.png)

- item <b>one</b>
- item two

<iframe src="https://evil.example.com"></iframe>"""


def test_markdown_to_html_escapes_everything_and_allows_only_safe_subset():
    h = alphaxiv.markdown_to_html(HOSTILE)
    for raw in ("<script", "<iframe", "<img src=x", "<b>one"):  # 원문 속 HTML 태그는 전부 이스케이프되어 글자로만 남는다
        assert raw not in h, raw
    assert "&lt;script&gt;" in h and "&lt;img src=x onerror=alert(2)&gt;" in h
    assert "<strong>bold</strong>" in h and "<em>em</em>" in h and "<code>co&lt;de&gt;</code>" in h
    assert '<a href="https://example.org/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer">link</a>' in h
    assert 'href="javascript' not in h and "<a href=\"javascript" not in h  # javascript: 는 링크가 되지 않는다
    assert '<span class="cite">p.4</span>' in h
    assert h.count("<img") == 1 and 'src="https://paper-assets.alphaxiv.org/paper-figures/a/b.png"' in h  # 허용된 CDN 이미지만 <img> 가 된다
    assert '<img src="https://evil' not in h  # 다른 호스트의 이미지는 자동 로드되지 않는다 (클릭해야 열리는 일반 링크로만 남음)
    assert "<ul><li>item &lt;b&gt;one&lt;/b&gt;</li><li>item two</li></ul>" in h


def test_standalone_page_is_english_for_browser_translation_with_strict_csp(client):
    from app import main

    storage.create(META)
    d = {"arxiv_id": "1706.03762", "source_url": "https://www.alphaxiv.org/abs/1706.03762", "fetched_at": "2026-11-28T00:00:00+00:00", **alphaxiv.parse_page(PAGE)}
    alphaxiv.save("1706.03762", d)
    r = client.get("/api/papers/1706.03762/alphaxiv/view")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert '<html lang="en">' in r.text and "번역 아이콘" in r.text and "alphaXiv AI Overview" in r.text  # 브라우저가 번역을 제안할 수 있게 lang=en
    assert "<script" not in r.text and "Why it works" in r.text
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "img-src https://paper-assets.alphaxiv.org" in csp and "script" not in csp
    assert r.headers["referrer-policy"] == "no-referrer" and r.headers["x-content-type-options"] == "nosniff"
    assert main  # import 사용
    # 가져온 적이 없는 논문은 404
    storage.create({**META, "arxiv_id": "1810.04805"})
    assert client.get("/api/papers/1810.04805/alphaxiv/view").status_code == 404


def seed_overview():
    storage.create(META)
    d = {"arxiv_id": "1706.03762", "source_url": "https://www.alphaxiv.org/abs/1706.03762", "fetched_at": "2026-11-28T00:00:00+00:00", **alphaxiv.parse_page(PAGE)}
    alphaxiv.save("1706.03762", d)
    return d


def test_llm_translation_flow_cache_validation_and_errors(client, tmp_path, monkeypatch):
    from app import llm

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    d = seed_overview()
    assert client.post("/api/papers/1706.03762/alphaxiv/translate", json={"lang": "xx"}).status_code == 400
    r = client.post("/api/papers/1706.03762/alphaxiv/translate", json={"lang": "ko"})
    assert r.status_code == 502 and "프로필" in r.json()["detail"]  # 키 없음 → 안내

    llm.upsert_profile("p", {"model": "m", "api_key": "k"})
    seen = {}

    def fake(system, user, max_tokens=8000, profile=None):
        seen.update(system=system, user=user)
        return "```markdown\n" + d["markdown"].replace("Self attention lets", "셀프 어텐션은") + "\n```"  # 인용/이미지 보존된 번역

    monkeypatch.setattr(llm, "complete", fake)
    r = client.post("/api/papers/1706.03762/alphaxiv/translate", json={"lang": "ko"}).json()
    t = r["translations"]["ko"]
    assert t["markdown"].startswith("셀프 어텐션은") and t["warnings"] == [] and t["model"] == "m"  # 코드펜스 제거
    assert "Korean" in seen["system"] and "DATA" in seen["system"] and "<doc>" in seen["user"]  # 대상 언어 + 인젝션 방어 + 데이터 태그
    # 번역본은 브라우저 번역 페이지에서도 해당 언어로 제공
    v = client.get("/api/papers/1706.03762/alphaxiv/view?lang=ko")
    assert '<html lang="ko">' in v.text and "셀프 어텐션은" in v.text and "LLM으로 번역한 결과" in v.text

    # 인용/그림이 훼손된 번역은 경고를 남긴다
    monkeypatch.setattr(llm, "complete", lambda *a, **k: d["markdown"].replace("[p.2]", "").replace("paper-assets.alphaxiv.org", "x.example.com"))
    w = client.post("/api/papers/1706.03762/alphaxiv/translate", json={"lang": "ja"}).json()["translations"]["ja"]["warnings"]
    assert any("인용" in x for x in w) and any("그림" in x for x in w)

    # 같은 개요를 다시 가져와도 번역 캐시 유지
    async def same(aid, client=None):
        return dict(alphaxiv.load(aid))

    monkeypatch.setattr(alphaxiv, "fetch", same)
    r = client.post("/api/papers/1706.03762/alphaxiv/fetch").json()
    assert set(r["translations"]) == {"ko", "ja"}
    # 개요가 없으면 409
    storage.create({**META, "arxiv_id": "1810.04805"})
    assert client.post("/api/papers/1810.04805/alphaxiv/translate", json={"lang": "ko"}).status_code == 409


def test_browser_translation_is_saved_checked_and_usable_everywhere(client):
    d = seed_overview()
    tr = d["markdown"].replace("Self attention lets", "셀프 어텐션은")
    r = client.post("/api/papers/1706.03762/alphaxiv/translation", json={"lang": "ko", "markdown": tr})
    assert r.status_code == 200
    t = r.json()["translations"]["ko"]
    assert t["engine"] == "browser" and t["model"] == "브라우저 내장 번역기" and t["warnings"] == [] and t["markdown"].startswith("셀프 어텐션은")
    # 저장된 번역은 새로고침(재조회) 후에도 유지되고, 브라우저 번역 페이지도 해당 언어로 제공
    assert client.get("/api/papers/1706.03762/alphaxiv").json()["translations"]["ko"]["markdown"] == t["markdown"]
    assert '<html lang="ko">' in client.get("/api/papers/1706.03762/alphaxiv/view?lang=ko").text
    # 인용이 사라진 번역은 경고
    bad = client.post("/api/papers/1706.03762/alphaxiv/translation", json={"lang": "ja", "markdown": d["markdown"].replace("[p.2]", "")}).json()
    assert any("인용" in w for w in bad["translations"]["ja"]["warnings"])
    # 검증
    assert client.post("/api/papers/1706.03762/alphaxiv/translation", json={"lang": "xx", "markdown": tr}).status_code == 400
    assert client.post("/api/papers/1706.03762/alphaxiv/translation", json={"lang": "ko", "markdown": "짧음"}).status_code == 422
    storage.create({**META, "arxiv_id": "1810.04805"})
    assert client.post("/api/papers/1810.04805/alphaxiv/translation", json={"lang": "ko", "markdown": tr}).status_code == 409
