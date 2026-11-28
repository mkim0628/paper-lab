import React, { useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { renderMd } from "./markdown.js";
import { translateMarkdown } from "./translateMd.js";

const LANGS = { en: "English (원문)", ko: "한국어", ja: "日本語", zh: "简体中文", "zh-TW": "繁體中文", es: "Español", fr: "Français", de: "Deutsch" };
const TR_CODE = { "zh-TW": "zh-Hant" };   // 브라우저 Translator API 의 언어 코드
const hasLocal = () => typeof self !== "undefined" && "Translator" in self;

/** alphaXiv 에 이미 생성되어 있는 'AI Overview' (LLM API 키 불필요) + 번역 언어 선택.
 *  번역 방법 (키 없이 가능한 것을 우선): ① 브라우저 내장 번역기(온디바이스) ② 새 탭에서 브라우저 번역(Edge/Chrome) ③ LLM(API 키 있을 때) */
export default function AlphaxivPanel({ id, auto, onAutoUsed, onCite, onAdopt }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [lang, setLang] = useState(() => { try { return localStorage.getItem("paperlab.lang") || "en"; } catch { return "en"; } });
  const [localAvail, setLocalAvail] = useState(null);   // 'available' | 'downloadable' | 'downloading' | 'unavailable' | null(미지원)
  const [prog, setProg] = useState("");
  const [llmReady, setLlmReady] = useState(false);
  const [showMethods, setShowMethods] = useState(false);   // 이미 번역본이 있어도 다른 방법으로 다시 번역하고 싶을 때
  const started = useRef(false);

  const load = () => api.alphaxiv(id).then(setD).catch((e) => setErr(e.message));
  const fetchNow = async () => {
    setBusy(true); setErr("");
    try { setD(await api.alphaxivFetch(id)); } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  useEffect(() => { load(); api.llm().then((r) => setLlmReady(!!r.active)).catch(() => {}); }, [id]);
  useEffect(() => {
    if (auto && d && !d.fetched && !started.current) { started.current = true; onAutoUsed?.(); fetchNow(); }
  }, [auto, d]);

  // 언어를 바꾸면 온디바이스 번역 상태를 초기화하고, 해당 언어의 브라우저 번역기 사용 가능 여부를 확인한다
  useEffect(() => {
    try { localStorage.setItem("paperlab.lang", lang); } catch {}
    setShowMethods(false); setErr("");
    setLocalAvail(null);
    if (lang === "en" || !hasLocal()) return;
    let alive = true;
    window.Translator.availability({ sourceLanguage: "en", targetLanguage: TR_CODE[lang] || lang })
      .then((a) => alive && setLocalAvail(a)).catch(() => alive && setLocalAvail("unavailable"));
    return () => { alive = false; };
  }, [lang]);

  // 브라우저 내장 번역: 화면의 글자만 바꾸면 리뷰로 가져갈 수 없으므로, 마크다운 단위로 번역해 서버에 저장한다.
  const runLocal = async () => {
    setErr(""); setBusy(true); setProg("준비 중…");
    try {
      const tr = await window.Translator.create({
        sourceLanguage: "en", targetLanguage: TR_CODE[lang] || lang,
        monitor(m) { m.addEventListener("downloadprogress", (e) => setProg(`번역 모델을 내려받는 중 ${Math.round(e.loaded * 100)}%`)); },
      });
      const md = await translateMarkdown(d.markdown, (t) => tr.translate(t), (i, n) => { if (i % 3 === 0 || i === n) setProg(`번역 중 ${i}/${n}`); });
      setD(await api.alphaxivSaveTranslation(id, lang, md));
      setShowMethods(false);
    } catch (e) { setErr(`브라우저 번역에 실패했습니다: ${e.message || e}`); }
    setProg(""); setBusy(false);
  };
  const runLlm = async () => {
    setBusy(true); setErr("");
    try { setD(await api.alphaxivTranslate(id, lang)); setShowMethods(false); } catch (e) { setErr(e.message); }
    setBusy(false);
  };

  if (!d) return <p className="pad muted">{err || "불러오는 중…"}</p>;
  const date = d.fetched_at ? d.fetched_at.replace("T", " ").slice(0, 16) + " UTC" : "";

  if (!d.fetched) {
    return (
      <div className="pad ax-intro">
        <h3>🅰 alphaXiv 개요 가져오기</h3>
        <p>LLM API 키 없이, <b>alphaXiv가 이미 만들어 둔 AI 개요</b>를 가져와 볼 수 있습니다. 논문 내용에 대한 근거 페이지(<code>[p.N]</code>)와 그림이 포함되어 있습니다.</p>
        <ul className="muted left">
          <li>alphaXiv에 개요가 이미 생성된 논문(주로 널리 읽힌 논문)에서만 동작합니다. 없으면 없다고 알려드립니다.</li>
          <li>버튼을 누를 때만 alphaXiv에 <b>요청 1건</b>을 보내고, 결과는 이 PC에만 저장합니다. 원문은 영어이며, 가져온 뒤 <b>언어를 골라 번역</b>할 수 있습니다.</li>
          <li>외부 AI가 생성한 요약이라 <b>검증되지 않았습니다</b>. 수치와 인용은 원문과 대조하세요.</li>
        </ul>
        <button className="primary" disabled={busy} onClick={fetchNow}>{busy ? "가져오는 중…" : "alphaXiv에서 개요 가져오기"}</button>
        {err && <p className="error">{err}</p>}
      </div>
    );
  }

  const trans = lang !== "en" ? d.translations?.[lang] : null;     // 저장된 번역 (브라우저 내장 번역기 또는 LLM)
  const shown = trans ? trans.markdown : d.markdown;
  const engineLabel = trans ? (trans.engine === "browser" ? "브라우저 번역기" : `LLM ${trans.model}`) : "";
  const needsMethod = d.available && lang !== "en" && (!trans || showMethods);
  const localOk = localAvail && localAvail !== "unavailable";

  return (
    <div className="ax-panel">
      <div className="ax-head">
        <div className="muted">출처: <a href={d.source_url} target="_blank" rel="noreferrer">alphaXiv</a> · {date} 에 가져옴</div>
        <div className="row">
          <button disabled={busy} onClick={fetchNow}>{busy && !prog ? "처리 중…" : "🔄 다시 가져오기"}</button>
          {d.available && <button className="primary" onClick={() => onAdopt(d, shown, trans ? `${LANGS[lang]}로 번역한 것(${engineLabel})을` : "")}
            title="리뷰 문서의 시작점으로 복사합니다 (출처와 미검증 표시가 함께 들어갑니다)">리뷰의 시작점으로 사용</button>}
        </div>
        {d.available && (
          <div className="row ax-lang">
            <label>🌐 언어 <select value={lang} onChange={(e) => setLang(e.target.value)}>{Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            {trans && <span className="badge">{LANGS[lang]} 번역 · {engineLabel}</span>}
            {trans && !showMethods && <button className="ghost" onClick={() => setShowMethods(true)} title="다른 방법으로 다시 번역합니다">🔁 다시 번역</button>}
          </div>
        )}
        {err && <p className="error">{err}</p>}
      </div>

      {needsMethod && (
        <div className="ax-methods">
          <div className="muted">원문은 영어입니다. <b>{LANGS[lang]}</b>로 번역하는 방법을 고르세요. 기계 번역이므로 오역이 있을 수 있습니다.</div>
          <div className="row">
            <button disabled={busy || !localOk} onClick={runLocal}
              title={!hasLocal() ? "이 브라우저는 내장 번역기(Translator API)를 지원하지 않습니다 (최신 Chrome 필요)" : localAvail === "unavailable" ? "이 언어쌍은 브라우저 번역기가 지원하지 않습니다" : ""}>
              🌐 브라우저 내장 번역 {localAvail === "downloadable" ? "(처음엔 모델 다운로드)" : ""}
            </button>
            <a className="btn" href={`/api/papers/${id}/alphaxiv/view`} target="_blank" rel="noreferrer" title="개요만 담은 영어 페이지를 새 탭으로 엽니다. 주소창의 번역 아이콘으로 번역하세요 (Edge/Chrome)">↗ 새 탭에서 브라우저 번역</a>
            <button disabled={busy || !llmReady} onClick={runLlm} title={llmReady ? "활성 LLM 프로필로 번역하고 저장합니다 (비용 발생)" : "설정 탭에서 API 키 프로필을 등록하면 사용할 수 있습니다"}>🤖 LLM으로 번역</button>
          </div>
          {!hasLocal() && <div className="muted small">내장 번역은 최신 Chrome 등 Translator API를 지원하는 브라우저에서만 켜집니다. 지금 브라우저에서는 <b>↗ 새 탭에서 브라우저 번역</b>(주소창 번역 아이콘)을 쓰세요.</div>}
          {prog && <div className="muted small">⏳ {prog}</div>}
        </div>
      )}

      {d.available ? (
        <>
          <div className="banner block">⚠️ alphaXiv의 <b>외부 AI가 생성한 개요</b>입니다. 이 앱이 검증한 내용이 아니며 오류가 있을 수 있습니다. <b>[p.N]</b>을 누르면 원문 해당 페이지로 이동합니다.
            {trans?.warnings?.length > 0 && <div className="error small">번역 경고: {trans.warnings.join(" / ")}</div>}</div>
          <div key={`${lang}-${trans ? trans.translated_at : "en"}`} className="md ax-doc" lang={trans ? lang : "en"}
            onClick={(e) => { const p = e.target.dataset?.page; if (p) { e.preventDefault(); onCite(+p); } }}
            dangerouslySetInnerHTML={{ __html: renderMd(shown, { id, figs: [] }) }} />
        </>
      ) : (
        <div className="pad">
          <p><b>이 논문의 alphaXiv 개요가 아직 없습니다.</b></p>
          <p className="muted">{d.reason} alphaXiv에서 직접 생성을 요청하실 수도 있고, 이 앱의 <b>🤖 AI 리뷰 작성</b>(LLM 키 필요)을 쓰실 수도 있습니다.</p>
          <a className="btn" href={d.source_url} target="_blank" rel="noreferrer">alphaXiv에서 열기</a>
        </div>
      )}
    </div>
  );
}
