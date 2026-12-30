// m5-launcher: 画像・PDF を、手書きノート（Kindle Scribe）で書き込むためのページ画像にする
//
// 送信ページ（send.html）と、Kindle のファイルサーバーから開く編集ページ（inkedit.html）が使う。
//
// ページ画像は、グレーの JPEG で、大きさは手書きノートの紙の所（Scribe の 1860x2480 から上の帯を除いた 1860x2313）ちょうど。
// 元の絵は縦横比を保って収め、真ん中に置き、余りは白。Xournal++ の .xopp は敷く画像（background pixmap）を紙いっぱいに
// 伸ばすので、紙と同じ縦横比にしておくと、Kindle（bg_rect）と Xournal++ の見え方がそろう。
// 手書きノートは文書を /sd/notes/<文書>/ に、ページを 001.bg.jpg（下に敷く画像）と 001.ink（書き込み）で持つ。
//
// 受け取り箱で送るときは、ページをまとめて 1 つの tar（<文書>.inkdoc）にする（箱に入れられるファイルの数に限りがあるのと、
// 途中まで届いた文書を取り込まないため）。中身は doc.json（{"title", "pages"}）と 001.bg.jpg, 002.bg.jpg, …。
// 端末は取り込み先の inknote/ に届いた .inkdoc を、手書きノートを起動したときに /sd/notes/ へ展開する。

const PDFJS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/build/pdf.min.mjs";
const PDFJS_WORKER_URL = "https://unpkg.com/pdfjs-dist@4.10.38/build/pdf.worker.min.mjs";
const PDFJS_CMAPS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/cmaps/";
const PDFJS_FONTS_URL = "https://unpkg.com/pdfjs-dist@4.10.38/standard_fonts/";

export const PAGE_W = 1860;
export const PAGE_H = 2480 - (Math.floor((64 * 2480) / 960) + 2); // 上の帯（手書きノートの top）を除いた紙の高さ = 2313
const QUALITY = 0.85;

let pdfjs = null;
async function pdfjsLib() {
  if (!pdfjs) {
    pdfjs = await import(PDFJS_URL);
    pdfjs.GlobalWorkerOptions.workerSrc = PDFJS_WORKER_URL;
  }
  return pdfjs;
}

export const isPdf = (file) => /\.pdf$/i.test(file.name) || file.type === "application/pdf";
export const isImage = (file) => /^image\//.test(file.type) || /\.(jpe?g|png|gif|webp|bmp)$/i.test(file.name);

/** 文書の名前（ファイル名から拡張子を除き、フォルダ名に使えない字を _ に） */
export function docTitle(name) {
  return (name.replace(/\.[A-Za-z0-9]+$/, "").replace(/[\\/:*?"<>|\x00-\x1f]/g, "_").trim() || "文書").slice(0, 60);
}

/** 描いた絵（w x h）を、紙の大きさの白いキャンバスの真ん中に置く */
function onPaper(src) {
  if (src.width === PAGE_W && src.height === PAGE_H) return src;
  const c = document.createElement("canvas");
  c.width = PAGE_W;
  c.height = PAGE_H;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, PAGE_W, PAGE_H);
  ctx.drawImage(src, Math.floor((PAGE_W - src.width) / 2), Math.floor((PAGE_H - src.height) / 2));
  return c;
}

/** キャンバスをグレーの JPEG にする（紙の大きさにしてから） */
function toGrayJpeg(src) {
  const canvas = onPaper(src);
  const ctx = canvas.getContext("2d");
  const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const d = img.data;
  for (let i = 0; i < d.length; i += 4) {
    const v = (d[i] * 77 + d[i + 1] * 150 + d[i + 2] * 29) >> 8;
    d[i] = d[i + 1] = d[i + 2] = v;
  }
  ctx.putImageData(img, 0, 0);
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("JPEG にできませんでした"))), "image/jpeg", QUALITY));
}

function fit(w, h) {
  const s = Math.min(PAGE_W / w, PAGE_H / h);
  return [Math.max(1, Math.round(w * s)), Math.max(1, Math.round(h * s)), s];
}

/** 画像 1 枚 → ページ画像 1 枚 */
async function imagePage(file) {
  const bmp = await createImageBitmap(file);
  const [w, h] = fit(bmp.width, bmp.height);
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, w, h);
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(bmp, 0, 0, w, h);
  bmp.close();
  return toGrayJpeg(c);
}

/**
 * ファイル（PDF か画像）をページ画像（JPEG の Blob）の配列にする。
 * onProgress(済んだページ数, 全ページ数)
 */
export async function filePages(file, onProgress = () => {}) {
  if (isPdf(file)) {
    const lib = await pdfjsLib();
    const pdf = await lib.getDocument({
      data: new Uint8Array(await file.arrayBuffer()),
      cMapUrl: PDFJS_CMAPS_URL,
      cMapPacked: true,
      standardFontDataUrl: PDFJS_FONTS_URL,
    }).promise;
    const out = [];
    try {
      for (let i = 1; i <= pdf.numPages; i++) {
        onProgress(i - 1, pdf.numPages);
        const page = await pdf.getPage(i);
        const vp0 = page.getViewport({ scale: 1 });
        const [, , s] = fit(vp0.width, vp0.height);
        const vp = page.getViewport({ scale: s });
        const c = document.createElement("canvas");
        c.width = Math.round(vp.width);
        c.height = Math.round(vp.height);
        const ctx = c.getContext("2d");
        ctx.fillStyle = "#fff";
        ctx.fillRect(0, 0, c.width, c.height);
        await page.render({ canvasContext: ctx, viewport: vp }).promise;
        out.push(await toGrayJpeg(c));
        page.cleanup();
      }
    } finally {
      pdf.destroy();
    }
    onProgress(out.length, out.length);
    return out;
  }
  if (isImage(file)) {
    onProgress(0, 1);
    const b = await imagePage(file);
    onProgress(1, 1);
    return [b];
  }
  throw new Error("PDF か画像を選んでください");
}

export const pageName = (i) => String(i + 1).padStart(3, "0") + ".bg.jpg";

// ---------------------------------------------------------------- tar（ustar。名前は英数字だけなので 100 字に収まる）

function tarHeader(name, size) {
  const h = new Uint8Array(512);
  const enc = new TextEncoder();
  const put = (s, off, len) => h.set(enc.encode(s).slice(0, len), off);
  const oct = (n, len) => n.toString(8).padStart(len - 1, "0") + "\0";
  put(name, 0, 100);
  put(oct(0o644, 8), 100, 8);
  put(oct(0, 8), 108, 8);
  put(oct(0, 8), 116, 8);
  put(oct(size, 12), 124, 12);
  put(oct(Math.floor(Date.now() / 1000), 12), 136, 12);
  put("        ", 148, 8);
  h[156] = 0x30; // "0" ふつうのファイル
  put("ustar\0", 257, 6);
  put("00", 263, 2);
  let sum = 0;
  for (const b of h) sum += b;
  put(sum.toString(8).padStart(6, "0") + "\0 ", 148, 8);
  return h;
}

/** [{name, blob}] → tar の Blob */
export async function makeTar(entries) {
  const parts = [];
  for (const { name, blob } of entries) {
    parts.push(tarHeader(name, blob.size), blob);
    const pad = (512 - (blob.size % 512)) % 512;
    if (pad) parts.push(new Uint8Array(pad));
  }
  parts.push(new Uint8Array(1024));
  return new Blob(parts, { type: "application/x-tar" });
}

/** ファイル → 受け取り箱で送る文書（<文書>.inkdoc） */
export async function makeInkdoc(file, onProgress) {
  const pages = await filePages(file, onProgress);
  const title = docTitle(file.name);
  const entries = [{ name: "doc.json", blob: new Blob([JSON.stringify({ title, pages: pages.length })]) }];
  pages.forEach((blob, i) => entries.push({ name: pageName(i), blob }));
  return { title, pages: pages.length, blob: await makeTar(entries) };
}
