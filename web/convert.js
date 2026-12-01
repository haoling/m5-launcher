// m5-launcher: リーダー用に本を変換する（.txt / .epub / .pdf → .m5b）
//
// 端末（ESP32 の MicroPython）で HTML や PDF を解析すると重いので、ブラウザで先に
// 「本文のテキスト」「JPEG にした画像」「本で使う字だけのフォント」に分けておく。
// 形式は apps/reader/m5book.py の説明を参照。
//
//   本文   UTF-8。\x01 画像番号 \x02 は画像のページ、\x0c は改ページ、
//          \x03 親文字 \x04 ふりがな \x05 はふりがな（ルビ）
//   画像   端末の画面に収まる大きさのベースライン JPEG（端末はプログレッシブ JPEG を描けない）
//   フォント VLW 形式（M5GFX の loadFont() で読める、8 ビットの濃淡つき）
//          JIS 第1水準の字は、本に入れずに共通フォント（fonts/jis1-…vlw）にまとめられる

const JSZIP_URL = "https://unpkg.com/jszip@3.10.1/dist/jszip.min.js";
const PDFJS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/build/pdf.min.mjs";
const PDFJS_WORKER_URL = "https://unpkg.com/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";
// 埋め込まれていない日本語フォント（CID フォント）の字の対応表と、標準フォント
const PDFJS_CMAPS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/cmaps/";
const PDFJS_FONTS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/standard_fonts/";

export const FAMILIES = {
  明朝: '"Hiragino Mincho ProN", "Yu Mincho", YuMincho, "BIZ UDPMincho", "Noto Serif JP", "Noto Serif CJK JP", "IPAexMincho", "IPAMincho", "MS PMincho", serif',
  ゴシック: '"Hiragino Sans", "Hiragino Kaku Gothic ProN", "Yu Gothic", YuGothic, "BIZ UDPGothic", Meiryo, "Noto Sans JP", "Noto Sans CJK JP", "IPAexGothic", "IPAGothic", sans-serif',
};

const MAGIC = new Uint8Array([0x4d, 0x35, 0x42, 0x4f, 0x4f, 0x4b, 0x00, 0x01]); // "M5BOOK" 00 01
const MAGIC2 = new Uint8Array([0x4d, 0x35, 0x42, 0x4f, 0x4f, 0x4b, 0x00, 0x02]); // 共通フォントを使う本
const enc = new TextEncoder();

// ---------------------------------------------------------------- 読み込み

function loadScript(url) {
  return new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = url;
    s.onload = resolve;
    s.onerror = () => reject(new Error(url + " を読み込めませんでした"));
    document.head.appendChild(s);
  });
}

async function jszip() {
  if (!window.JSZip) await loadScript(JSZIP_URL);
  return window.JSZip;
}

let pdfjs = null;
async function pdfjsLib() {
  if (!pdfjs) {
    pdfjs = await import(PDFJS_URL);
    pdfjs.GlobalWorkerOptions.workerSrc = PDFJS_WORKER_URL;
  }
  return pdfjs;
}

// ---------------------------------------------------------------- ふりがな

// 本文の中のふりがなの印: \x03 親文字 \x04 ふりがな \x05
const RUBY_RE = /\x03([^\x03-\x05]*)\x04([^\x03-\x05]*)\x05/g;
const ruby = (base, reading) => (base && reading ? "\x03" + base + "\x04" + reading + "\x05" : base);

// ふりがなを外して、親文字だけにする
function dropRuby(s) {
  return s.replace(RUBY_RE, "$1");
}

// ふりがなに使っている字
function rubyChars(sections) {
  const set = new Set();
  for (const s of sections) {
    for (const m of s.matchAll(RUBY_RE)) {
      for (const ch of m[2]) {
        const c = ch.codePointAt(0);
        if (c >= 0x20 && c <= 0xffff) set.add(c);
      }
    }
  }
  return [...set].sort((a, b) => a - b);
}

// ---------------------------------------------------------------- テキスト

function decodeText(buf) {
  const b = new Uint8Array(buf);
  if (b[0] === 0xef && b[1] === 0xbb && b[2] === 0xbf) return new TextDecoder("utf-8").decode(b.subarray(3));
  if (b[0] === 0xff && b[1] === 0xfe) return new TextDecoder("utf-16le").decode(b.subarray(2));
  if (b[0] === 0xfe && b[1] === 0xff) return new TextDecoder("utf-16be").decode(b.subarray(2));
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(b);
  } catch {
    return new TextDecoder("shift_jis").decode(b);
  }
}

// 端末で印として使う制御文字を本文から消す
function clean(s) {
  return s.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "");
}

// 青空文庫の書式を、読むのに邪魔にならない形にする。
// ルビ（｜親文字《ふりがな》、漢字《ふりがな》）はふりがなの印にし、注記［＃…］は外し、
// 改ページの注記は改ページ（\x0c）にする。小説投稿サイトの書き方の、半角 | で始まる
// ルビ（|親文字《ふりがな》）と、傍点の《《…》》（字だけ残す）も読む。
// 冒頭の「【テキスト中に現れる記号について】」の説明（----- の行で囲まれた所）も外す。
const RUBY_BAR_RE = /[｜|]([^｜|《》\n]{1,50})《([^《》\n]{1,60})》/g;
const RUBY_KANJI_RE = /([㐀-䶿一-鿿豈-﫿々〆〇ヶ]+)《([^《》\n]{1,60})》/g;
function aozora(s) {
  if (s.slice(0, 8192).includes("記号について")) {
    const a = s.indexOf("\n-----");
    const b = a >= 0 && a < 8192 ? s.indexOf("\n-----", a + 6) : -1;
    if (b >= 0 && b < a + 8192) {
      const e = s.indexOf("\n", b + 6);
      s = s.slice(0, a + 1) + (e >= 0 ? s.slice(e + 1) : "");
    }
  }
  return s
    .replace(/［＃(改ページ|改丁|改見開き|改段)］/g, "\x0c")
    .replace(/《《([^《》\n]{1,60})》》/g, "$1")
    .replace(RUBY_BAR_RE, (m, base, reading) => ruby(base, reading))
    .replace(RUBY_KANJI_RE, (m, base, reading) => ruby(base, reading))
    .replace(/《[^》\n]{0,60}》/g, "")
    .replace(/［＃[^］\n]{0,150}］/g, "")
    .replace(/｜/g, "");
}

// 行頭の空白をそろえ、空行は 1 行までにする
function tidy(s) {
  return s
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n[ \t]+/g, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

async function fromText(file) {
  let s = decodeText(await file.arrayBuffer()).replace(/\r\n?/g, "\n");
  // 改ページ（\x0c）だけは残して、ほかの制御文字を消す（ふりがなの印を付ける前に）
  s = clean(s.replace(/\x0c/g, "\uE000")).replace(/\uE000/g, "\x0c");
  if (/\.(txt|text)$/i.test(file.name)) s = aozora(s);
  return { title: file.name.replace(/\.[^.]+$/, ""), source: "txt", sections: [s], images: [] };
}

// ---------------------------------------------------------------- 画像

// 画面に収まる大きさの JPEG にする。大きくはしない。
async function toJpeg(blob, maxW, maxH, quality = 0.85) {
  let bmp;
  try {
    bmp = await createImageBitmap(blob);
  } catch {
    // SVG などは <img> を通す
    const url = URL.createObjectURL(blob);
    try {
      const img = new Image();
      img.src = url;
      await img.decode();
      bmp = img;
    } finally {
      URL.revokeObjectURL(url);
    }
  }
  const w0 = bmp.width || bmp.naturalWidth;
  const h0 = bmp.height || bmp.naturalHeight;
  const s = Math.min(1, maxW / w0, maxH / h0);
  return canvasToJpeg(bmp, Math.max(1, Math.round(w0 * s)), Math.max(1, Math.round(h0 * s)), quality);
}

async function canvasToJpeg(src, w, h, quality = 0.85) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff"; // 透明な所は白に
  ctx.fillRect(0, 0, w, h);
  if (src) ctx.drawImage(src, 0, 0, w, h);
  const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", quality));
  return { data: new Uint8Array(await blob.arrayBuffer()), w, h };
}

// ---------------------------------------------------------------- EPUB

const BLOCK = new Set(
  "p div br h1 h2 h3 h4 h5 h6 li tr blockquote section article dt dd hr pre figure figcaption table ul ol aside header footer nav".split(" "),
);
const SKIP = new Set(["head", "script", "style", "rt", "rp", "rtc", "title"]);

// <ruby>親文字<rt>ふりがな</rt>…</ruby> を、ふりがなの印にする
// （親文字とふりがなの組が続くもの、<rb> で囲んだものも読む）
function rubyOf(node) {
  const text = (t) => t.replace(/[\x00-\x1f]/g, " ").replace(/\s+/g, " ");
  let out = "";
  let base = "";
  for (const c of node.childNodes) {
    const name = c.nodeType === 1 ? (c.localName || "").toLowerCase() : "";
    if (name === "rp" || name === "rtc") continue;
    if (name === "rt") {
      out += ruby(base.trim(), text(c.textContent).trim());
      base = "";
    } else if (c.nodeType === 3) {
      base += text(c.nodeValue);
    } else if (c.nodeType === 1) {
      base += text(c.textContent);
    }
  }
  return out + base;
}

function joinPath(base, href) {
  href = href.split("#")[0];
  try {
    href = decodeURIComponent(href);
  } catch {
    /* そのまま */
  }
  const parts = base.split("/").slice(0, -1);
  for (const p of href.split("/")) {
    if (p === "..") parts.pop();
    else if (p && p !== ".") parts.push(p);
  }
  return parts.join("/");
}

function parseXml(text, html) {
  let doc = new DOMParser().parseFromString(text, html ? "application/xhtml+xml" : "application/xml");
  if (doc.getElementsByTagName("parsererror").length) doc = new DOMParser().parseFromString(text, "text/html");
  return doc;
}

async function fromEpub(file, opt, log) {
  const JSZip = await jszip();
  const zip = await JSZip.loadAsync(file);
  const read = (p) => zip.file(p)?.async("string");
  const container = parseXml(await read("META-INF/container.xml"));
  const opfPath = container.getElementsByTagName("rootfile")[0]?.getAttribute("full-path");
  if (!opfPath) throw new Error("EPUB の目録（OPF）が見つかりません");
  const opf = parseXml(await read(opfPath));
  const title = opf.getElementsByTagNameNS("*", "title")[0]?.textContent?.trim();
  const items = {};
  for (const it of opf.getElementsByTagNameNS("*", "item")) items[it.getAttribute("id")] = joinPath(opfPath, it.getAttribute("href") || "");
  const spine = opf.getElementsByTagNameNS("*", "spine")[0];
  const rtl = spine?.getAttribute("page-progression-direction") === "rtl";
  const refs = [...opf.getElementsByTagNameNS("*", "itemref")].map((r) => items[r.getAttribute("idref")]).filter((p) => p && zip.file(p));

  const images = [];
  const imageIndex = {};
  const sections = [];
  for (const [n, path] of refs.entries()) {
    log(`本文 ${n + 1} / ${refs.length}`);
    const doc = parseXml(await read(path), true);
    const out = [];
    const pending = []; // 画像（後でまとめて変換する）
    // 段落の区切りは改行 1 つ（直前が改行なら足さない）。<br> は必ず改行する
    const newline = (force) => {
      const last = out.length ? out[out.length - 1] : "\n";
      if (force || !/\n\s*$/.test(last)) out.push("\n");
    };
    const walk = (node, pre) => {
      if (node.nodeType === 3) {
        // 端末で印に使う制御文字は消しておく（改行・タブは残す）
        let t = node.nodeValue.replace(/[\x00-\x08\x0b-\x1f]/g, "");
        if (!pre) t = t.replace(/\s+/g, " ");
        out.push(t);
        return;
      }
      if (node.nodeType !== 1) return;
      const name = (node.localName || "").toLowerCase();
      if (SKIP.has(name)) return;
      if (name === "ruby") {
        out.push(rubyOf(node));
        return;
      }
      if (name === "img" || name === "image") {
        const src = node.getAttribute("src") || node.getAttribute("href") || node.getAttributeNS("http://www.w3.org/1999/xlink", "href");
        if (src) {
          const p = joinPath(path, src);
          if (zip.file(p)) {
            if (!(p in imageIndex)) {
              imageIndex[p] = images.length;
              images.push(null);
              pending.push(p);
            }
            newline();
            out.push("\x01" + imageIndex[p] + "\x02\n");
          }
        }
        return;
      }
      if (name === "br") {
        newline(true);
        return;
      }
      const block = BLOCK.has(name);
      if (block) newline();
      for (const c of node.childNodes) walk(c, pre || name === "pre");
      if (block) newline();
    };
    walk(doc.body || doc.documentElement, false);
    for (const p of pending) {
      try {
        images[imageIndex[p]] = await toJpeg(await zip.file(p).async("blob"), opt.maxW, opt.maxH);
      } catch (e) {
        log(`画像を変換できませんでした: ${p}（${e.message}）`);
        images[imageIndex[p]] = await canvasToJpeg(null, 8, 8);
      }
    }
    // 印（画像の \x01 \x02、ふりがなの \x03〜\x05）は残し、それ以外の制御文字を消す
    const text = tidy(out.join("").replace(/[\x00\x06-\x08\x0b\x0c\x0e-\x1f]/g, ""));
    sections.push(text + "\x0c");
  }
  if (!sections.length) throw new Error("EPUB に本文がありません");
  return { title: title || file.name.replace(/\.[^.]+$/, ""), rtl, source: "epub", sections, images };
}

// ---------------------------------------------------------------- PDF

const END_CHARS = /[。」』！？.!?:）]$/;

// PDF の行を段落にまとめる。短い行や「。」で終わる行で段落を切る
function joinLines(lines) {
  if (!lines.length) return "";
  const longest = Math.max(...lines.map((l) => l.length));
  let out = "";
  for (const l of lines) {
    out += l;
    if (l.length < longest * 0.8 || END_CHARS.test(l)) out += "\n";
    else if (/[\x21-\x7e]$/.test(l)) out += " ";
  }
  return out;
}

async function fromPdf(file, opt, log) {
  const lib = await pdfjsLib();
  const pdf = await lib.getDocument({
    data: new Uint8Array(await file.arrayBuffer()),
    cMapUrl: PDFJS_CMAPS_URL,
    cMapPacked: true,
    standardFontDataUrl: PDFJS_FONTS_URL,
  }).promise;
  let title = null;
  try {
    title = (await pdf.getMetadata()).info?.Title?.trim() || null;
    if (title && /^untitled$/i.test(title)) title = null;
  } catch {
    /* 無くてもよい */
  }
  const sections = [];
  const images = [];
  for (let i = 1; i <= pdf.numPages; i++) {
    log(`ページ ${i} / ${pdf.numPages}`);
    const page = await pdf.getPage(i);
    const tc = await page.getTextContent();
    const chars = tc.items.reduce((n, it) => n + (it.str ? it.str.trim().length : 0), 0);
    if (opt.pdfImages || chars < 30) {
      // 文字がほとんど無いページ（スキャン・マンガ・図）は、ページを画像にする
      const vp1 = page.getViewport({ scale: 1 });
      const scale = Math.min(opt.maxW / vp1.width, opt.maxH / vp1.height);
      const vp = page.getViewport({ scale });
      const c = document.createElement("canvas");
      c.width = Math.round(vp.width);
      c.height = Math.round(vp.height);
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, c.width, c.height);
      await page.render({ canvasContext: ctx, viewport: vp }).promise;
      images.push(await canvasToJpeg(c, c.width, c.height));
      sections.push("\x01" + (images.length - 1) + "\x02\x0c");
    } else {
      // 文字を行に組み直す。横書きは y、縦書きは x が変わったら次の行
      const lines = [];
      let cur = "";
      let last = null;
      for (const it of tc.items) {
        if (it.str === undefined) continue;
        const vertical = tc.styles[it.fontName]?.vertical;
        const pos = vertical ? it.transform[4] : it.transform[5];
        if (last !== null && Math.abs(pos - last) > 1 && cur) {
          lines.push(cur.trim());
          cur = "";
        }
        cur += it.str;
        last = pos;
        if (it.hasEOL) {
          lines.push(cur.trim());
          cur = "";
          last = null;
        }
      }
      if (cur.trim()) lines.push(cur.trim());
      sections.push(tidy(clean(joinLines(lines.filter((l) => l)))) + "\x0c");
    }
    page.cleanup();
  }
  return { title: title || file.name.replace(/\.[^.]+$/, ""), source: "pdf", sections, images };
}

// ---------------------------------------------------------------- フォント（VLW）

// 本で使っている字（基本多言語面のみ。VLW は 16 ビットの字コード）
function charsOf(sections) {
  const set = new Set();
  for (let c = 0x20; c < 0x7f; c++) set.add(c);
  for (const s of sections) {
    for (const ch of s) {
      const c = ch.codePointAt(0);
      if (c >= 0x20 && c <= 0xffff && !(c >= 0x7f && c < 0xa0)) set.add(c);
    }
  }
  return [...set].sort((a, b) => a - b);
}

// 共通フォントに入れる字: ASCII と、JIS X 0208 の 1〜47 区（記号・英数字・かな・ギリシャ・キリル・罫線・
// 第1水準の漢字）。Shift_JIS の 0x8140〜0x9872 を 1 字ずつ読んで決める（コマンド版の jis1_codes() と同じ手順）。
// 〜 などは読み方で字が変わるので、両方入れる。
let jis1 = null;
export function jis1Codes() {
  if (jis1) return jis1;
  const set = new Set();
  for (let c = 0x20; c < 0x7f; c++) set.add(c);
  const dec = new TextDecoder("shift_jis");
  for (let hi = 0x81; hi <= 0x98; hi++) {
    for (let lo = 0x40; lo <= 0xfc; lo++) {
      if (lo === 0x7f || ((hi << 8) | lo) > 0x9872) continue;
      const ch = dec.decode(new Uint8Array([hi, lo]));
      if (ch.length === 1 && ch !== "\ufffd") set.add(ch.charCodeAt(0));
    }
  }
  for (const ch of "〜～‖∥－−￢¬—―") set.add(ch.charCodeAt(0));
  jis1 = set;
  return set;
}

// 共通フォントのファイル名（中身のハッシュ入り。違う中身を取り違えないように）
async function sharedName(size, vertical, data) {
  const h = new Uint8Array(await crypto.subtle.digest("SHA-1", data));
  const hex = [...h.slice(0, 4)].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `jis1-${size}${vertical ? "v" : "h"}-${hex}.vlw`;
}

// 縦書きで横に寝かせて置く字（英数字・長音・ダッシュ・リーダー・かっこなど）。
// これ以外の字（漢字・かななど）は立てて置く。
const SIDEWAYS = new Set([..."ー―—‐－─…‥～〜「」『』（）【】［］〔〕｛｝〈〉《》＜＞＝→←⇒"]);
// 縦書きで字の枠の右上に寄せる字と、少し右上に寄せる字（小さい仮名）
const PUNCT = new Set([..."、。，．"]);
const SMALL = new Set([..."ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ"]);

// canvas に描いた字の、色の付いた範囲を切り出す
function scanGlyph(ctx, S) {
  const px = ctx.getImageData(0, 0, S, S).data;
  let x0 = S;
  let y0 = S;
  let x1 = -1;
  let y1 = -1;
  for (let y = 0; y < S; y++) {
    for (let x = 0; x < S; x++) {
      if (px[(y * S + x) * 4 + 3] > 8) {
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
    }
  }
  if (x1 < 0) return null;
  const w = Math.min(255, x1 - x0 + 1);
  const h = y1 - y0 + 1;
  const bits = new Uint8Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) bits[y * w + x] = px[((y0 + y) * S + x0 + x) * 4 + 3];
  }
  return { x0, y0, w, h, bits };
}

// 切り出した字を、左に 90 度回す（縦書き用。端末はキャンバスを右に 90 度回して描くので、
// 字は前もって左に回しておくと、画面では立って見える）
function rotateLeft(r) {
  const w = r.h; // 回した後の幅・高さ
  const h = r.w;
  const bits = new Uint8Array(w * h);
  for (let y = 0; y < r.h; y++) {
    for (let x = 0; x < r.w; x++) bits[(r.w - 1 - x) * w + y] = r.bits[y * r.w + x];
  }
  return { w, h, bits };
}

/**
 * canvas で字を描いて、VLW フォントを作る。
 *
 * 横書き（vertical = false）: ふつうのフォント。
 * 縦書き（vertical = true）: 端末がキャンバスを右に 90 度回して（setRotation(1)）、1 列を
 * 横書きの 1 行と同じように描くためのフォント。
 *   - 漢字・かななどは左に 90 度回して入れ、送り幅は字の大きさ（縦の送り）にする
 *     （、。は枠の右上に、小さい仮名は少し右上に寄せてから回す）
 *   - 英数字や SIDEWAYS の字は回さずに入れる（画面では横に寝て見える）
 *   - 字の上端（ascent）は字の大きさ、下端（descent）は 0。列の幅は字の大きさになる
 */
export function makeVlw(codes, family, size, vertical = false) {
  const S = size * 3;
  const c = document.createElement("canvas");
  c.width = S;
  c.height = S;
  const ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.font = `${size}px ${family}`;
  ctx.textBaseline = "alphabetic";
  ctx.fillStyle = "#000";
  const ox = size;
  const base = size * 2;
  const md = ctx.measureText("d");
  const mp = ctx.measureText("p");
  let ascent = Math.max(1, Math.round(md.actualBoundingBoxAscent));
  let descent = Math.max(0, Math.round(mp.actualBoundingBoxDescent));
  // 縦書き: 列の枠（高さ size）の中で、ベースラインを置く位置
  const bl = Math.round(size * 0.88);
  if (vertical) {
    ascent = size;
    descent = 0;
  }

  const glyphs = [];
  for (const code of codes) {
    const ch = String.fromCharCode(code);
    const width = ctx.measureText(ch).width;
    const blank = code === 0x20 || code === 0x3000;
    const upright = vertical && code >= 0x80 && !SIDEWAYS.has(ch);
    let adv = Math.round(width);
    if (vertical && code === 0x20) adv = Math.round(size / 2);
    else if (upright) adv = size; // 立てて置く字は、字の大きさだけ下へ送る
    const g = { code, w: 0, h: 0, adv: Math.min(255, Math.max(0, adv)), dx: 0, dy: 0, bits: new Uint8Array(0) };
    if (!blank) {
      ctx.clearRect(0, 0, S, S);
      if (upright) {
        // 字の枠（size × size）の左上を (ox, ox) にして、横の真ん中に描く
        let sx = (size - width) / 2;
        let sy = 0;
        if (PUNCT.has(ch)) {
          sx += size / 2;
          sy -= size / 2;
        } else if (SMALL.has(ch)) {
          sx += size / 8;
          sy -= size / 8;
        }
        ctx.fillText(ch, ox + sx, ox + bl + sy);
        const r = scanGlyph(ctx, S);
        if (r) {
          // 枠の中の位置 (X, Y) は、回すと (Y, size - 1 - X) になる
          const rot = rotateLeft(r);
          const xb = r.x0 - ox;
          const yb = r.y0 - ox;
          g.w = rot.w;
          g.h = rot.h;
          g.bits = rot.bits;
          g.dx = Math.max(-128, Math.min(127, yb));
          g.dy = ascent - (size - 1 - (xb + r.w - 1));
        }
      } else {
        const by = vertical ? ox + bl : base;
        ctx.fillText(ch, ox, by);
        const r = scanGlyph(ctx, S);
        if (r) {
          g.w = r.w;
          g.h = r.h;
          g.bits = r.bits;
          g.dx = Math.max(-128, Math.min(127, r.x0 - ox));
          g.dy = vertical ? ascent - (r.y0 - ox) : by - r.y0;
        }
      }
    }
    glyphs.push(g);
  }
  glyphs.sort((a, b) => a.code - b.code); // M5GFX は字コードの順に並んでいる前提で探す

  const head = 24 + glyphs.length * 28;
  const size2 = head + glyphs.reduce((n, g) => n + g.bits.length, 0);
  const out = new Uint8Array(size2);
  const dv = new DataView(out.buffer);
  dv.setInt32(0, glyphs.length);
  dv.setInt32(4, 11); // VLW の版
  dv.setInt32(8, size);
  dv.setInt32(12, 0);
  dv.setInt32(16, ascent);
  dv.setInt32(20, descent);
  let p = head;
  glyphs.forEach((g, i) => {
    const o = 24 + i * 28;
    dv.setInt32(o, g.code);
    dv.setInt32(o + 4, g.h);
    dv.setInt32(o + 8, g.w);
    dv.setInt32(o + 12, g.adv);
    dv.setInt32(o + 16, g.dy);
    dv.setInt32(o + 20, g.dx);
    dv.setInt32(o + 24, 0);
    out.set(g.bits, p);
    p += g.bits.length;
  });
  return out;
}

// ---------------------------------------------------------------- まとめる

function pack(book, fonts) {
  const parts = [];
  let off = 0;
  const add = (data) => {
    const at = off;
    parts.push(data);
    off += data.length;
    return at;
  };
  const meta = {
    title: book.title,
    rtl: !!book.rtl,
    source: book.source,
    writing: book.writing || "horizontal",
    ruby: book.sections.some((s) => s.includes("\x03")),
    sections: [],
    images: [],
    fonts: [],
  };
  for (const s of book.sections) {
    const b = enc.encode(s);
    meta.sections.push([add(b), b.length]);
  }
  for (const im of book.images) meta.images.push([add(im.data), im.data.length, im.w, im.h]);
  for (const f of fonts) {
    const e = { name: f.name, size: f.size, off: add(f.data), len: f.data.length };
    if (f.base) e.base = f.base; // 共通フォント（この本のフォントは、それに無い字だけ）
    if (f.ruby) e.ruby = true; // ふりがな用（本文のフォントには選ばない）
    meta.fonts.push(e);
  }
  const head = enc.encode(JSON.stringify(meta));
  const len = new Uint8Array(4);
  new DataView(len.buffer).setUint32(0, head.length, true);
  return new Blob([fonts.some((f) => f.base) ? MAGIC2 : MAGIC, len, head, ...parts], { type: "application/octet-stream" });
}

// ふりがな用のフォントの大きさ（本文の大きさの半分。小さすぎると読めないので 8 から）
function rubySizes(sizes, nchars) {
  return nchars ? [...new Set(sizes.map((s) => Math.max(8, Math.round(s / 2))))] : [];
}

/**
 * 本を変換する。
 * opt: { maxW, maxH, pdfImages, writing: "horizontal" | "vertical", fonts: [{ name, family }], sizes: [16, 24, …],
 *        ruby: "font"（ふりがなを出し、本文の半分の大きさのフォントも入れる。既定）
 *            | "builtin"（ふりがなを出す。フォントは入れず、端末の内蔵 12 ドットで描く。横書きだけ）
 *            | "off"（ふりがなを出さない）,
 *        shared: true なら JIS 第1水準の字は共通フォントにして、本には残りの字だけ入れる,
 *        sharedKnown(key): 前に作った共通フォントのファイル名（作り直さなくてよいもの）か null。
 *                          key は書体・大きさ・書き方で決まる }
 * 戻り値: { blob, name, info, shared: [{ key, name, data }]（この本で使う共通フォント。
 *          sharedKnown で分かったものは data が null） }
 */
export async function convert(file, opt, log = () => {}) {
  const ext = (file.name.match(/\.([^.]+)$/)?.[1] || "").toLowerCase();
  let book;
  if (ext === "epub") book = await fromEpub(file, opt, log);
  else if (ext === "pdf") book = await fromPdf(file, opt, log);
  else book = await fromText(file);
  book.writing = opt.writing === "vertical" ? "vertical" : "horizontal";
  const rubyMode = opt.ruby || "font";
  if (rubyMode === "off") book.sections = book.sections.map(dropRuby);

  const codes = charsOf(book.sections.map(dropRuby));
  const rcodes = rubyMode === "font" ? rubyChars(book.sections) : [];
  const vertical = book.writing === "vertical";
  const fonts = [];
  const shared = new Map(); // ファイル名 → { key, name, data }
  const base = opt.shared ? jis1Codes() : null;
  const own = base ? codes.filter((c) => !base.has(c)) : codes;
  for (const f of opt.fonts) {
    await document.fonts.load(`24px ${f.family}`, "あ漢A").catch(() => {});
    for (const size of opt.sizes) {
      const e = { name: f.name, size };
      if (base) {
        const key = `${f.family}|${size}|${vertical ? "v" : "h"}`;
        let name = opt.sharedKnown?.(key) || null;
        let data = null;
        if (!name) {
          log(`共通フォント ${f.name} ${size}（${base.size} 字）`);
          await new Promise((r) => setTimeout(r));
          data = makeVlw([...base].sort((a, b) => a - b), f.family, size, vertical);
          name = await sharedName(size, vertical, data);
        }
        e.base = name;
        if (!shared.has(name)) shared.set(name, { key, name, data });
      }
      log(`フォント ${f.name} ${size}（${own.length} 字）`);
      await new Promise((r) => setTimeout(r)); // 画面の更新を挟む
      e.data = makeVlw(own, f.family, size, vertical);
      fonts.push(e);
    }
    // ふりがな用のフォント（本文の半分の大きさ。ふりがなに使う字だけ）
    for (const size of rubySizes(opt.sizes, rcodes.length)) {
      log(`ふりがな用のフォント ${f.name} ${size}（${rcodes.length} 字）`);
      await new Promise((r) => setTimeout(r));
      fonts.push({ name: f.name, size, ruby: true, data: makeVlw(rcodes, f.family, size, vertical) });
    }
  }
  const blob = pack(book, fonts);
  const fontBytes = fonts.reduce((n, f) => n + f.data.length, 0);
  return {
    blob,
    name: file.name.replace(/\.[^.]+$/, "") + ".m5b",
    shared: [...shared.values()],
    info: {
      title: book.title,
      sections: book.sections.length,
      images: book.images.length,
      chars: codes.length,
      rubies: book.sections.reduce((n, s) => n + (s.match(RUBY_RE) || []).length, 0),
      fonts: fonts.length,
      fontBytes,
    },
  };
}
