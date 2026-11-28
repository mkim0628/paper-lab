/**
 * 마크다운을 구조는 그대로 두고 '글자만' 번역한다 (브라우저 내장 번역기 등 `translate(text) → Promise<string>` 에 사용).
 * 보호하는 것: 제목/목록 접두어(## , - , 1. ), 근거 인용 [p.N], 이미지 줄, 코드(`..`), 굵게/기울임 표시(** , *), 링크 주소 (링크의 글자는 번역).
 */
const TOKEN = /(\[([^\]]+)\]\((https?:\/\/[^)\s]+)\))|(\[p\.\d+\])|(`[^`]*`)|(\*\*)|((?<![\w*])\*(?=\S)|(?<=\S)\*(?![\w*]))/g;
const PREFIX = /^(\s*(?:#{1,6}\s+|[-*]\s+|\d+\.\s+))/;

/** 앞뒤 공백은 유지하고 가운데 글자만 번역 */
async function tx(text, translate) {
  const m = text.match(/^(\s*)([\s\S]*?)(\s*)$/);
  if (!m[2]) return text;
  return m[1] + (await translate(m[2])).trim() + m[3];
}

export async function translateLine(line, translate) {
  if (!line.trim() || /^\s*!\[/.test(line)) return line;           // 빈 줄, 이미지 줄
  const pre = (line.match(PREFIX) || ["", ""])[1];
  const body = line.slice(pre.length);
  let out = pre, last = 0;
  for (const m of body.matchAll(TOKEN)) {
    out += await tx(body.slice(last, m.index), translate);
    if (m[1]) out += `[${await tx(m[2], translate)}](${m[3]})`;       // 링크: 글자만 번역, 주소는 그대로
    else out += m[0];                                                 // 인용/코드/강조 표시는 그대로
    last = m.index + m[0].length;
  }
  return out + (await tx(body.slice(last), translate));
}

export async function translateMarkdown(md, translate, onProgress) {
  const lines = md.split("\n");
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    out.push(await translateLine(lines[i], translate));
    onProgress?.(i + 1, lines.length);
  }
  return out.join("\n");
}
