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
//          明朝・ゴシック（Noto）の JIS 第1水準の字は本に入れず、サイトの共通フォント（fonts/jis1-…vlw）を使う。
//          端末はアプリ同期で共通フォントを取ってくる

const JSZIP_URL = "https://unpkg.com/jszip@3.10.1/dist/jszip.min.js";
const PDFJS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/build/pdf.min.mjs";
const PDFJS_WORKER_URL = "https://unpkg.com/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";
// 埋め込まれていない日本語フォント（CID フォント）の字の対応表と、標準フォント
const PDFJS_CMAPS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/cmaps/";
const PDFJS_FONTS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/standard_fonts/";

// 明朝・ゴシックは、サイトに置いた Noto（太さ 400 にしたもの。tools/make_shared_fonts.py）を使う。
// 共通フォントも同じフォントから作っているので、本に入れる字と形がそろう
export const FAMILIES = {
  明朝: '"m5-noto-mincho"',
  ゴシック: '"m5-noto-gothic"',
};
const NOTO_IDS = { 明朝: "mincho", ゴシック: "gothic" };

let siteFonts = null;
/**
 * サイトの fonts/index.json を読み、Noto を使えるようにする（FontFace に足す）。
 * 戻り値: { chars: Set, shared(id, size, vertical) → 共通フォントのファイル名か null }
 */
export function loadSiteFonts() {
  siteFonts ||= (async () => {
    const r = await fetch(new URL("fonts/index.json", location.href));
    if (!r.ok) throw new Error(`fonts/index.json を読めません（${r.status}）`);
    const index = await r.json();
    for (const f of index.families) {
      const face = new FontFace(`m5-noto-${f.id}`, `url(${new URL("fonts/" + f.woff2, location.href)})`);
      document.fonts.add(face);
      await face.load();
    }
    const files = new Map(index.fonts.map((f) => [`${f.family}|${f.size}|${f.writing}`, f.file]));
    return {
      chars: new Set([...index.chars].map((c) => c.charCodeAt(0))),
      shared: (id, size, vertical) => files.get(`${id}|${size}|${vertical ? "vertical" : "horizontal"}`) || null,
    };
  })();
  siteFonts.catch(() => { siteFonts = null; }); // 次に呼んだときにもう一度試す
  return siteFonts;
}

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

export async function jszip() {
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

// ベースライン JPEG（グレーか YCbCr）なら { w, h }。それ以外は null（コマンド版の jpeg_info() と同じ）
function jpegInfo(b) {
  if (b[0] !== 0xff || b[1] !== 0xd8) return null;
  let i = 2;
  while (i + 4 <= b.length) {
    if (b[i] !== 0xff) return null;
    const m = b[i + 1];
    if (m === 0xff) { i += 1; continue; }
    if (m === 0xd8 || m === 0x01 || (m >= 0xd0 && m <= 0xd7)) { i += 2; continue; }
    if (m === 0xd9 || m === 0xda) return null; // 大きさの前に絵が始まった
    const n = (b[i + 2] << 8) | b[i + 3];
    if (m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc) {
      if ((m !== 0xc0 && m !== 0xc1) || i + 10 > b.length) return null; // プログレッシブなど（端末では描けない）
      const h = (b[i + 5] << 8) | b[i + 6];
      const w = (b[i + 7] << 8) | b[i + 8];
      return (b[i + 9] === 1 || b[i + 9] === 3) && w && h ? { w, h } : null;
    }
    i += 2 + n;
  }
  return null;
}

// 画面に収まる大きさの JPEG にする。大きくはしない。
// もとからベースライン JPEG で画面に収まるものは、作り直さずにそのまま入れる
// （どの道具・ブラウザで変換しても同じものになり、分けた本の更新で送り直さずに済む）
async function toJpeg(blob, maxW, maxH, quality = 0.85) {
  const raw = new Uint8Array(await blob.arrayBuffer());
  const info = jpegInfo(raw);
  if (info && info.w <= maxW && info.h <= maxH) return { data: raw, w: info.w, h: info.h };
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
      const raw = await zip.file(p).async("blob");
      let im;
      try {
        im = await toJpeg(raw, opt.maxW, opt.maxH);
      } catch (e) {
        log(`画像を変換できませんでした: ${p}（${e.message}）`);
        im = await canvasToJpeg(null, 8, 8);
      }
      im.src = raw.size; // 分けるときは元の大きさで数える（道具によらず同じ所で分かれる）
      images[imageIndex[p]] = im;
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
const glyphCache = new Map();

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
    // 分けて作ると同じ字を何度も描くので、作った字形を覚えておく
    const gk = `${family}|${size}|${vertical ? "v" : "h"}|${code}`;
    const known = glyphCache.get(gk);
    if (known) {
      glyphs.push(known);
      continue;
    }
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
    glyphCache.set(gk, g);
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

const MAGIC_INDEX = new Uint8Array([0x4d, 0x35, 0x42, 0x4f, 0x4f, 0x4b, 0x00, 0x07]); // 分けた本の目次（.m5b。フォントは .m5bf にまとめたもの）
const MAGIC_FONTS = new Uint8Array([0x4d, 0x35, 0x42, 0x4f, 0x4f, 0x4b, 0x00, 0x06]); // 分けた本のフォント（.m5bf）
const MAGIC_PART = new Uint8Array([0x4d, 0x35, 0x42, 0x4f, 0x4f, 0x4b, 0x00, 0x04]); // 分けた本の中身（.m5b1, .m5b2, …）
export const SPLIT_KB = 250; // 分けるときの 1 ファイルの目安
const IMAGE_RE = /\x01(\d+)\x02/g;

function blobOf(magic, meta, parts) {
  const head = enc.encode(JSON.stringify(meta));
  const len = new Uint8Array(4);
  new DataView(len.buffer).setUint32(0, head.length, true);
  return new Blob([magic, len, head, ...parts], { type: "application/octet-stream" });
}

function packer() {
  const parts = [];
  let off = 0;
  return {
    parts,
    add(data) {
      const at = off;
      parts.push(data);
      off += data.length;
      return at;
    },
  };
}

// 見出しに書くフォントの説明（中身の位置は除く）
function fontEntry(f) {
  const e = { name: f.name, size: f.size };
  if (f.base) e.base = f.base; // 共通フォント（この本のフォントは、それに無い字だけ）
  if (f.ruby) e.ruby = true; // ふりがな用（本文のフォントには選ばない）
  return e;
}

function pack(book, fonts) {
  const p = packer();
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
    meta.sections.push([p.add(b), b.length]);
  }
  for (const im of book.images) meta.images.push([p.add(im.data), im.data.length, im.w, im.h]);
  for (const f of fonts) meta.fonts.push({ ...fontEntry(f), off: p.add(f.data), len: f.data.length });
  return blobOf(fonts.some((f) => f.base) ? MAGIC2 : MAGIC, meta, p.parts);
}

/**
 * 章を、target バイトほどずつの組に分ける: [[始め, 終わり], …]。
 * 頭から順に章を足していき、target を超えたらそこで閉じる（章の途中では切らない）。
 * 前の章が変わらなければ、後ろに章が増えても前の区切りは変わらない。
 * 画像は元の大きさで数える（道具によらず同じ所で分かれる）。コマンド版の split_ranges() と同じ。
 */
function splitRanges(book, target) {
  const out = [];
  let start = 0;
  let acc = 0;
  let seen = new Set();
  book.sections.forEach((s, i) => {
    acc += enc.encode(s).length;
    for (const m of s.matchAll(IMAGE_RE)) {
      const g = Number(m[1]);
      if (!seen.has(g) && g < book.images.length) {
        seen.add(g);
        const im = book.images[g];
        acc += im.src || im.data.length;
      }
    }
    if (acc >= target) {
      out.push([start, i + 1]);
      start = i + 1;
      acc = 0;
      seen = new Set();
    }
  });
  if (start < book.sections.length) out.push([start, book.sections.length]);
  return out;
}

// 生の deflate（端末は 1 章ずつ戻す）
async function deflateRaw(bytes) {
  const s = new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(s).arrayBuffer());
}

// 分けた本の中身の 1 つ。画像の番号は、このファイルの中で数え直す。
// 章の本文は 1 章ずつ圧縮する（日本語の文章は 3 分の 1 ほどになる）
async function packPart(sections, images, fonts) {
  const p = packer();
  const local = new Map();
  const imgs = [];
  const meta = { z: 1, sections: [], images: [], fonts: [] };
  for (const s of sections) {
    const t = s.replace(IMAGE_RE, (m, n) => {
      const g = Number(n);
      if (!local.has(g)) {
        local.set(g, imgs.length);
        imgs.push(images[g]);
      }
      return "\x01" + local.get(g) + "\x02";
    });
    const b = await deflateRaw(enc.encode(t));
    meta.sections.push([p.add(b), b.length]);
  }
  for (const im of imgs) meta.images.push([p.add(im.data), im.data.length, im.w, im.h]);
  for (const f of fonts) meta.fonts.push([p.add(f.data), f.data.length]);
  return { blob: blobOf(MAGIC_PART, meta, p.parts), images: imgs.length };
}

// 分けた本のフォント（.m5bf）。フォントごとに生の deflate で圧縮する。並びは目次の "fonts" と同じ
async function packFonts(fonts) {
  const p = packer();
  const meta = { z: 1, fonts: [] };
  for (const f of fonts) {
    const z = await deflateRaw(f.data);
    // raw は戻した後の大きさ（端末は、その大きさのメモリを先に取ってから、ファイルから直に戻す）
    meta.fonts.push({ ...fontEntry(f), off: p.add(z), len: z.length, raw: f.data.length });
  }
  return blobOf(MAGIC_FONTS, meta, p.parts);
}

// ふりがな用のフォントの大きさ（本文の大きさの半分。小さすぎると読めないので 8 から）
function rubySizes(sizes, nchars) {
  return nchars ? [...new Set(sizes.map((s) => Math.max(8, Math.round(s / 2))))] : [];
}

/**
 * sections で使う字のフォントを作る。allRuby なら、ふりがなが無くても、ふりがな用のフォントを
 * （字の無いものでも）入れる（分けた本は、どのファイルにも同じ並びでフォントを入れるため）。
 * 戻り値の codes は、sections で使う字すべて。
 */
async function makeFonts(sections, opt, site, log, allRuby = false) {
  const rubyMode = opt.ruby || "font";
  const codes = charsOf(sections.map(dropRuby));
  const rcodes = rubyMode === "font" ? rubyChars(sections) : [];
  const vertical = opt.writing === "vertical";
  const fonts = [];
  for (const f of opt.fonts) {
    const id = FAMILIES[f.name] === f.family ? NOTO_IDS[f.name] : null; // 足したフォントファイルは共通フォントを使わない
    for (const size of opt.sizes) {
      const e = { name: f.name, size };
      const base = site && id && opt.shared ? site.shared(id, size, vertical) : null;
      let own = codes;
      if (base) {
        e.base = base; // 共通フォントにある字は入れない
        own = codes.filter((c) => !site.chars.has(c));
      }
      if (log) log(`フォント ${f.name} ${size}（${own.length} 字${base ? `。ほかは共通フォント ${base}` : ""}）`);
      await new Promise((r) => setTimeout(r)); // 画面の更新を挟む
      e.data = makeVlw(own, f.family, size, vertical);
      fonts.push(e);
    }
    // ふりがな用のフォント（本文の半分の大きさ。ふりがなに使う字だけ）
    for (const size of rubySizes(opt.sizes, allRuby && rubyMode === "font" ? 1 : rcodes.length)) {
      if (log) log(`ふりがな用のフォント ${f.name} ${size}（${rcodes.length} 字）`);
      await new Promise((r) => setTimeout(r));
      fonts.push({ name: f.name, size, ruby: true, data: makeVlw(rcodes, f.family, size, vertical) });
    }
  }
  return { fonts, codes };
}

/**
 * 本を変換する。
 * opt: { maxW, maxH, pdfImages, writing: "horizontal" | "vertical", fonts: [{ name, family }], sizes: [16, 24, …],
 *        ruby: "font"（ふりがなを出し、本文の半分の大きさのフォントも入れる。既定）
 *            | "builtin"（ふりがなを出す。フォントは入れず、端末の内蔵 12 ドットで描く。横書きだけ）
 *            | "off"（ふりがなを出さない）,
 *        shared: true なら、明朝・ゴシックの JIS 第1水準の字は本に入れず、サイトの共通フォントを使う,
 *        split: バイト数（0 以外なら、章をその大きさほどずつのファイルに分ける。連載中の小説向け） }
 * 戻り値: { files: [{ name, blob }], blob, name（files[0] のもの）, info, shared: [この本が使う共通フォントのファイル名] }
 * 分けたときは files が 目次（.m5b）・中身（.m5b1, .m5b2, …）・フォント（.m5bf）の順に並ぶ。1 つに収まるときは .m5b だけ。
 */
export async function convert(file, opt, log = () => {}) {
  const ext = (file.name.match(/\.([^.]+)$/)?.[1] || "").toLowerCase();
  let book;
  if (ext === "epub") book = await fromEpub(file, opt, log);
  else if (ext === "pdf") book = await fromPdf(file, opt, log);
  else book = await fromText(file);
  book.writing = opt.writing === "vertical" ? "vertical" : "horizontal";
  if ((opt.ruby || "font") === "off") book.sections = book.sections.map(dropRuby);
  if (opt.split && book.source === "txt") {
    // テキストは 1 章なので、改ページ（青空文庫の［＃改ページ］など）で章に分けてから分ける
    book.sections = book.sections.join("").split(/(?<=\x0c)/).filter((s) => s);
  }
  const site = opt.fonts.some((f) => NOTO_IDS[f.name] && FAMILIES[f.name] === f.family) ? await loadSiteFonts() : null;
  for (const f of opt.fonts) await document.fonts.load(`24px ${f.family}`, "あ漢A").catch(() => {});
  const stem = file.name.replace(/\.[^.]+$/, "");
  const info = {
    title: book.title,
    sections: book.sections.length,
    images: book.images.length,
    rubies: book.sections.reduce((n, s) => n + (s.match(RUBY_RE) || []).length, 0),
    parts: 0,
  };
  const ranges = opt.split ? splitRanges(book, opt.split) : [];
  let files;
  let entries;
  if (ranges.length < 2) {
    const { fonts, codes } = await makeFonts(book.sections, opt, site, log);
    files = [{ name: stem + ".m5b", blob: pack(book, fonts) }];
    entries = fonts.map(fontEntry);
    Object.assign(info, { chars: codes.length, fonts: fonts.length, fontBytes: fonts.reduce((n, f) => n + f.data.length, 0) });
  } else {
    // 分ける
    files = [];
    const parts = [];
    const chars = new Set();
    // フォントは本全体の字で作り、.m5bf に 1 つにまとめる（中身のファイルには入れない）。
    // 新しい字が増えなければ同じものになるので、送り直さずに済む
    const { fonts, codes } = await makeFonts(book.sections, opt, site, log, true);
    codes.forEach((c) => chars.add(c));
    entries = fonts.map(fontEntry);
    const fontBytes = fonts.reduce((n, f) => n + f.data.length, 0);
    const fblob = await packFonts(fonts);
    const fdata = new Uint8Array(await fblob.arrayBuffer());
    const fsha = [...new Uint8Array(await crypto.subtle.digest("SHA-256", fdata))].map((x) => x.toString(16).padStart(2, "0")).join("");
    log(`フォント: ${Math.round(fdata.length / 1024)} KB（.m5bf）`);
    for (const [k, [a, b]] of ranges.entries()) {
      const secs = book.sections.slice(a, b);
      const part = await packPart(secs, book.images, []);
      const data = new Uint8Array(await part.blob.arrayBuffer());
      const sha = [...new Uint8Array(await crypto.subtle.digest("SHA-256", data))].map((x) => x.toString(16).padStart(2, "0")).join("");
      files.push({ name: `${stem}.m5b${k + 1}`, blob: part.blob });
      parts.push([b - a, part.images, data.length, sha]);
      log(`${k + 1} / ${ranges.length}: 章 ${a + 1}〜${b}（${Math.round(data.length / 1024)} KB）`);
    }
    const meta = {
      title: book.title,
      rtl: !!book.rtl,
      source: book.source,
      writing: book.writing,
      ruby: book.sections.some((s) => s.includes("\x03")),
      fonts: entries,
      fontfile: [fdata.length, fsha],
      parts,
    };
    files.unshift({ name: stem + ".m5b", blob: blobOf(MAGIC_INDEX, meta, []) });
    files.push({ name: stem + ".m5bf", blob: fblob });
    Object.assign(info, { chars: chars.size, fonts: entries.length, fontBytes, parts: ranges.length });
  }
  return {
    files,
    blob: files[0].blob,
    name: files[0].name,
    shared: [...new Set(entries.filter((e) => e.base).map((e) => e.base))],
    info,
  };
}
