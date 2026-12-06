// 사용: node verify.js [screenshot_dir]
// 헤드리스 Chromium 으로 index.html 을 열어 spec.json 의 불변식을 검사하고, 콘솔 에러를 수집한다.
const path = require("path");
const fs = require("fs");
const { chromium } = require("playwright");

const dir = __dirname;
const shotDir = process.argv[2];
const spec = JSON.parse(fs.readFileSync(path.join(dir, "spec.json"), "utf8"));

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1000, height: 900 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", e => errors.push("pageerror: " + e.message));
  await page.goto("file://" + path.join(dir, "index.html"));

  const results = await page.evaluate(() => {
    const S = window.__sim, out = {};
    const fresh = (over = {}) => { Object.assign(S.P, { K: 3, sigma0: 0.15, betaMin: 1e-4, betaMax: 0.02, sigmaMode: "beta", noiseOn: true, epsScale: 1 }, over); S.buildSchedule(); S.setSeed(7); };

    fresh();
    out.abar_T = S.abar[S.T];

    // 정방향 분산: E[x_t²] (좌표당) vs ᾱ·E[x_0²] + (1-ᾱ)
    {
      const n = 50000, { X } = S.sampleData(n), E = new Float64Array(2 * n), Xt = new Float64Array(2 * n);
      for (let i = 0; i < 2 * n; i++) E[i] = S.randn();
      let m0 = 0; for (let i = 0; i < 2 * n; i++) m0 += X[i] * X[i]; m0 /= 2 * n;
      out.fwd = [];
      for (const t of [10, 100, 300, 600, 1000]) {
        S.forwardAt(X, E, n, t, Xt);
        let m = 0; for (let i = 0; i < 2 * n; i++) m += Xt[i] * Xt[i]; m /= 2 * n;
        const pred = S.abar[t] * m0 + (1 - S.abar[t]);
        out.fwd.push({ t, emp: m, pred, rel: Math.abs(m - pred) / pred });
      }
    }

    // ε* 의 MSE
    {
      const n = 20000, { X } = S.sampleData(n), o = [0, 0]; out.eps = [];
      for (const t of [1, 20, 100, 300, 600, 1000]) {
        const s = Math.sqrt(S.abar[t]), q = Math.sqrt(1 - S.abar[t]); let mse = 0;
        for (let i = 0; i < n; i++) {
          const ex = S.randn(), ey = S.randn();
          S.epsStar(s * X[2 * i] + q * ex, s * X[2 * i + 1] + q * ey, t, o);
          mse += (o[0] - ex) ** 2 + (o[1] - ey) ** 2;
        }
        out.eps.push({ t, mse: mse / n });
      }
    }

    // 역방향 실험들
    const rev = (over) => { fresh(over); const X = S.runReverse(3000); return S.modeStats(X, 3000); };
    out.revNoise  = rev({});
    out.revNoZ    = rev({ noiseOn: false });
    out.revTilde  = rev({ sigmaMode: "tilde" });
    out.revG07 = rev({ epsScale: 0.7 });
    out.revG13 = rev({ epsScale: 1.3 });
    out.sigma0 = 0.15;
    return out;
  });

  const checks = [];
  const ck = (id, ok, detail) => checks.push({ id, ok, detail });
  ck("abar_T_small", results.abar_T < 1e-4, `ᾱ_T=${results.abar_T.toExponential(2)}`);
  ck("fwd_variance", results.fwd.every(r => r.rel < 0.03), results.fwd.map(r => `t=${r.t}:${(r.rel * 100).toFixed(2)}%`).join(" "));
  ck("eps_mse_lt_prior", results.eps.every(r => r.mse < 2), results.eps.map(r => `t=${r.t}:${r.mse.toFixed(3)}`).join(" "));
  ck("rev_recovers", results.revNoise.nearFrac >= 0.95, `near=${(results.revNoise.nearFrac * 100).toFixed(1)}% innerVar=${results.revNoise.innerVar.toFixed(4)} (σ0²=${(0.15 ** 2).toFixed(4)})`);
  ck("no_noise_collapse", results.revNoZ.innerVar < 0.5 * results.revNoise.innerVar, `z없음 innerVar=${results.revNoZ.innerVar.toFixed(5)} vs z있음 ${results.revNoise.innerVar.toFixed(5)}`);
  ck("epsScale_degrades", results.revG07.nearFrac < results.revNoise.nearFrac - 0.05, `γ=1:${(results.revNoise.nearFrac * 100).toFixed(1)}% γ=0.7:${(results.revG07.nearFrac * 100).toFixed(1)}% γ=1.3:${(results.revG13.nearFrac * 100).toFixed(1)}%`);
  ck("tilde_also_recovers(info)", results.revTilde.nearFrac >= 0.95, `near=${(results.revTilde.nearFrac * 100).toFixed(1)}%`);

  // UI 동작: 정방향 스크럽, 역방향 재생 → 스크린샷
  await page.evaluate(() => { window.__sim.P.epsScale = 1; });
  await page.fill("#t", "300");
  await page.dispatchEvent("#t", "input");
  if (shotDir) { fs.mkdirSync(shotDir, { recursive: true }); await page.screenshot({ path: path.join(shotDir, "fwd_t300.png") }); }
  await page.click("#bRev");
  await page.fill("#speed", "40");
  await page.dispatchEvent("#speed", "input");
  await page.click("#bPlay");
  await page.waitForFunction(() => +document.getElementById("t").value <= 500, null, { timeout: 20000 });
  if (shotDir) await page.screenshot({ path: path.join(shotDir, "rev_mid.png") });
  await page.waitForFunction(() => +document.getElementById("t").value <= 0 || document.getElementById("bPlay").textContent.startsWith("▶"), null, { timeout: 60000 });
  const finalNear = await page.evaluate(() => document.getElementById("stat").innerText);
  if (shotDir) await page.screenshot({ path: path.join(shotDir, "rev_end.png") });
  ck("ui_no_console_errors", errors.length === 0, errors.join(" | ") || "none");

  for (const c of checks) console.log((c.ok ? "PASS " : "FAIL ") + c.id.padEnd(26) + c.detail);
  console.log("\nUI final stat:\n" + finalNear);
  console.log("spec invariants declared:", spec.invariants.map(i => i.id).join(", "));
  await browser.close();
  process.exit(checks.every(c => c.ok) ? 0 : 1);
})();
