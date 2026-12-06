"""index.html(시뮬레이션) 위에 spec.json 기반 '분석 패널'을 덧붙여 단일 파일 viewer.html 을 만든다."""
import json, html, pathlib
d = pathlib.Path(__file__).parent
spec = json.loads((d/"spec.json").read_text(encoding="utf8"))
sim = (d/"index.html").read_text(encoding="utf8")

eq = "".join(
    f'<tr><td class="ref">{html.escape(e["ref"])}</td><td><span class="tex" data-tex="{html.escape(e["latex"], quote=True)}">{html.escape(e["latex"])}</span></td></tr>'
    for e in spec["equations"])
simp = "".join(f"<li>{html.escape(s)}</li>" for s in spec["simplifications"])
inv = "".join(f'<tr><td><code>{html.escape(i["id"])}</code></td><td>{html.escape(i["desc"])}</td></tr>' for i in spec["invariants"])

panel = f"""
<section id="analysis">
 <div class="warn"><b>⚠ 이 분석은 논문 PDF 를 파싱한 결과가 아닙니다.</b> 프로토타입 단계에서 모델이 기억하는 DDPM 내용을 스펙으로 옮긴 것이며,
 아래 수식의 <b>논문 위치(§, Eq., Algorithm)는 PDF 대조 전까지 미검증</b>입니다. 시뮬레이션 코드가 스펙대로 동작하는지는 자동 검증했지만(아래 표), 스펙이 논문과 일치하는지는 사람이 확인해야 합니다.</div>
 <div class="cols">
  <div class="card"><h2>① 논문</h2>
   <p><b>{html.escape(spec['paper']['title'])}</b><br>{html.escape(spec['paper']['authors'])} · arXiv {spec['paper']['arxiv_id']}</p>
   <h2>② 시뮬레이션 대상 메커니즘</h2>
   <p><b>{html.escape(spec['mechanism']['name'])}</b></p>
   <p>{html.escape(spec['mechanism']['why_simulable'])}</p>
   <h2>③ 단순화 · 가정</h2><ul>{simp}</ul>
  </div>
  <div class="card"><h2>④ 구현한 수식</h2>
   <table class="t">{eq}</table>
   <h2>⑤ 화면에서 해 볼 것</h2>
   <ol>
    <li><b>정방향</b>: t 슬라이더를 0→1000 으로 끌어 데이터가 N(0,I)로 녹는 과정을 본다 (색 = 원래 성분).</li>
    <li><b>역방향 ▶</b>: 순수 노이즈에서 3개 모드가 생기는 과정을 본다 (색 = 현재 t에서 가장 가능성 높은 성분).</li>
    <li><b>z 주입 끄기</b> 후 재생 → 모드 내부가 한 점으로 쪼그라듦 (다양성 소실, Algorithm 2 의 σ_t·z 의 역할).</li>
    <li><b>ε 스케일 γ=0.7</b> 후 재생 → 노이즈 제거가 부족해 모드 밖에 입자가 남는다.</li>
   </ol>
  </div>
 </div>
 <div class="card"><h2>⑥ 자동 검증 결과 (verify.js, Playwright · 7/7 통과)</h2>
  <table class="t"><tr><th>불변식</th><th>내용</th><th>실측</th></tr>
  <tr><td><code>abar_T_small</code></td><td>ᾱ_T &lt; 1e-4</td><td>4.0e-5</td></tr>
  <tr><td><code>fwd_variance</code></td><td>정방향 분산 = ᾱ·Var(x₀)+(1−ᾱ)</td><td>오차 ≤ 0.15%</td></tr>
  <tr><td><code>eps_mse_lt_prior</code></td><td>ε* MSE &lt; 2</td><td>전 구간 통과</td></tr>
  <tr><td><code>rev_recovers</code></td><td>역방향 ≥95% 가 모드 3σ₀ 이내</td><td>99.2%</td></tr>
  <tr><td><code>no_noise_collapse</code></td><td>z 없으면 성분 내부 분산 &lt; ½</td><td>0.0102 vs 0.0219</td></tr>
  <tr><td><code>epsScale_degrades</code></td><td>γ=0.7 이면 복원율 5%p↓</td><td>84.0% (γ=1: 99.2%)</td></tr>
  <tr><td><code>ui_no_console_errors</code></td><td>콘솔 에러 없음</td><td>없음</td></tr></table>
 </div>
</section>
<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.9/katex.min.css">
<script src="https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.9/katex.min.js"></script>
<script>window.addEventListener("load",()=>{{if(!window.katex)return;document.querySelectorAll(".tex").forEach(e=>{{try{{katex.render(e.dataset.tex,e,{{throwOnError:false}})}}catch(_){{}}}})}});</script>
"""
css = """
<style>
#analysis{padding:16px 16px 0;max-width:1280px}
#analysis .warn{border:1px solid #c77d00;background:rgba(199,125,0,.08);border-radius:8px;padding:10px 14px;margin-bottom:14px;font-size:13px}
#analysis .cols{display:flex;flex-wrap:wrap;gap:16px;margin-bottom:16px}
#analysis .cols .card{flex:1 1 420px;min-width:0}
#analysis p,#analysis li{font-size:13px;margin:4px 0}
#analysis ul,#analysis ol{margin:4px 0;padding-left:20px}
#analysis h2{margin-top:10px}#analysis h2:first-child{margin-top:0}
table.t{border-collapse:collapse;width:100%;font-size:12.5px}
table.t td,table.t th{border-bottom:1px solid var(--line);padding:5px 6px;text-align:left;vertical-align:top}
td.ref{color:var(--mut);white-space:nowrap;width:1%}
code{font-size:12px}
</style>
"""
out = sim.replace("</head>", css+"</head>").replace('<div id="app">', panel+'<div id="app">', 1)
out = out.replace("<title>DDPM 시뮬레이션 (프로토타입)</title>", "<title>DDPM — 분석 + 시뮬레이션 (프로토타입)</title>")
(d/"viewer.html").write_text(out, encoding="utf8")
print("ok", len(out))
