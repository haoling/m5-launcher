// m5-launcher: 手書きノート（apps/inknote）の文書を PC のブラウザで見る・書き込む
//
// Kindle のファイルサーバー（apps/fileserver）が /web/inkedit.html として出す。読み書きはファイルサーバーの API で。
//   文書は /notes/<文書>/。ページは NNN.ink（書き込み）、NNN.bg.jpg（下に敷く画像。あれば）、NNN.jpg（見る用の画像）
//
// NNN.ink の形（apps/inknote/main.py の Page と同じ）:
//   "INK1", int16 sw, sh（座標の基準にした Kindle のスプライトの大きさ）、そのあと線ごとに
//   int16 色と印（下の 1 ビットが色 0 黒・1 白、2 がロック、16 から上がグループの番号。読んだ値のまま書き戻す）, 点の数 n, (x, y, r4) * n（r4 は半径の 4 倍。どれも little endian）
//   n が 0 の記録は、次の線の見た目の番号（PC で付けた色など）。線と一緒に持って、そのまま書き戻す
//   座標は sw x sh の画面のドット。紙は上の帯（top = int(64 * sh / 960) + 2）より下
//
// 敷く画像の置き方も手書きノートと同じ（bgRect）: 紙の所に縦横比を保って収め、真ん中に置く。

import { filePages, docTitle, pageName } from "./inkpages.js";

const $ = (id) => document.getElementById(id);
const ON_DEVICE = location.pathname.startsWith("/web/");
const NOTES = "/notes";
const DEFAULT_DOC = "note";
const DEF_W = 1860, DEF_H = 2480; // Kindle Scribe
const WIDTHS = [1.2, 2.2, 4.0]; // 手書きノートの WIDTHS（mm の 1/10 くらい）
const ERASER_R = 12.0;

// ---------------------------------------------------------------- ファイルサーバー（1 つずつ順に頼む）

let chain = Promise.resolve();
function serial(fn) {
  const p = chain.then(fn, fn);
  chain = p.catch(() => {});
  return p;
}
const q = (o) => new URLSearchParams(o).toString();

async function apiList(path) {
  return serial(async () => {
    const r = await fetch("/api/list?" + q({ path }));
    if (r.status === 404) return [];
    if (!r.ok) throw new Error("一覧を読めません（HTTP " + r.status + "）");
    return (await r.json()).items;
  });
}
async function getFile(path) {
  return serial(async () => {
    const r = await fetch("/dl?" + q({ path, inline: 1 }));
    if (r.status === 404) return null;
    if (!r.ok) throw new Error(path + " を読めません（HTTP " + r.status + "）");
    return r.blob();
  });
}
async function putFile(path, blob) {
  return serial(async () => {
    const r = await fetch("/api/upload?" + q({ path, mkdirs: 1, quiet: 1 }), { method: "PUT", body: blob });
    if (!r.ok) throw new Error(path + " を書けません（HTTP " + r.status + "）");
  });
}
async function del(path) {
  return serial(async () => {
    const r = await fetch("/api/delete?" + q({ path }), { method: "POST" });
    if (!r.ok && r.status !== 404) throw new Error(path + " を消せません（HTTP " + r.status + "）");
  });
}

// ---------------------------------------------------------------- 書き込みの形

function parseInk(buf) {
  const u8 = new Uint8Array(buf);
  if (u8.length < 8 || String.fromCharCode(...u8.slice(0, 4)) !== "INK1") return null;
  const dv = new DataView(buf);
  const sw = dv.getInt16(4, true), sh = dv.getInt16(6, true);
  const strokes = [];
  let o = 8, look = 0;
  while (o + 4 <= u8.length) {
    const col = dv.getInt16(o, true), n = dv.getInt16(o + 2, true);
    o += 4;
    if (o + n * 6 > u8.length) break;
    if (n === 0) { look = col; continue; }
    const pts = new Int16Array(n * 3);
    for (let i = 0; i < n * 3; i++) pts[i] = dv.getInt16(o + i * 2, true);
    o += n * 6;
    strokes.push(look ? { col, pts, look } : { col, pts });
    look = 0;
  }
  return { sw, sh, strokes };
}

function inkBlob(page) {
  let n = 8;
  for (const s of page.strokes) n += 4 + s.pts.length * 2 + (s.look ? 4 : 0);
  const buf = new ArrayBuffer(n);
  const dv = new DataView(buf);
  new Uint8Array(buf).set([73, 78, 75, 49], 0); // INK1
  dv.setInt16(4, page.sw, true);
  dv.setInt16(6, page.sh, true);
  let o = 8;
  for (const s of page.strokes) {
    if (s.look) {
      dv.setInt16(o, s.look, true); // 続く 2 バイト（点の数）は 0 のまま
      o += 4;
    }
    dv.setInt16(o, s.col, true);
    dv.setInt16(o + 2, s.pts.length / 3, true);
    o += 4;
    for (let i = 0; i < s.pts.length; i++, o += 2) dv.setInt16(o, s.pts[i], true);
  }
  return new Blob([buf]);
}

const topOf = (sh) => Math.floor((64 * sh) / 960) + 2;
const dpmmOf = (sw) => (sw * (300 / 25.4)) / DEF_W; // Scribe の幅を基準に

// 手書きノートの bg_rect と同じ
function bgRect(sw, sh, ow, oh) {
  const top = topOf(sh);
  const aw = sw, ah = sh - top;
  const s = Math.min(aw / ow, ah / oh);
  const w = Math.max(1, Math.floor(ow * s + 0.5)), h = Math.max(1, Math.floor(oh * s + 0.5));
  return [Math.floor((aw - w) / 2), top + Math.floor((ah - h) / 2), w, h];
}

// ---------------------------------------------------------------- 状態

const st = {
  docs: [],
  doc: null,
  pages: [], // ページの番号
  cur: 0,
  page: null, // {num, sw, sh, strokes, bg: ImageBitmap|null}
  undo: [],
  tool: "pen",
  width: 0,
  paper: "lines",
  frame: [DEF_W, DEF_H],
};
const view = $("view");
const ctx = view.getContext("2d");

function status(text, err = false) {
  $("status").textContent = text;
  $("status").classList.toggle("err", err);
}

// ---------------------------------------------------------------- 描く

function paperLines(c, sw, sh, paper) {
  const top = topOf(sh);
  const dpmm = dpmmOf(sw);
  const step = Math.floor(dpmm * (paper === "grid" || paper === "dots" ? 5 : 8));
  if (paper === "plain" || step < 4) return;
  c.fillStyle = "#000";
  if (paper === "dots") {
    for (let y = top + step; y < sh; y += step)
      for (let x = step; x < sw; x += step) {
        c.beginPath();
        c.arc(x, y, 1.25, 0, Math.PI * 2);
        c.fill();
      }
    return;
  }
  for (let y = top + step; y < sh; y += step) for (let x = 0; x < sw; x += 4) c.fillRect(x, y, 1, 1);
  if (paper === "grid")
    for (let x = step; x < sw; x += step) for (let y = top - (top % 4); y < sh; y += 4) if (y >= top) c.fillRect(x, y, 1, 1);
}

// 文字・画像は、枠の 4 つの角を点に持つ白い線として入っている。ここには出せないので、描かず、消しもしない
const isItem = (s) => !!s.look && s.col & 1 && s.pts.length === 12;

function drawStroke(c, s) {
  if (isItem(s)) return;
  const p = s.pts;
  c.strokeStyle = c.fillStyle = s.col & 1 ? "#fff" : "#000"; // 下の 1 ビットが色。2 はロック、16 から上はグループ
  c.lineCap = "round";
  if (p.length === 3) {
    c.beginPath();
    c.arc(p[0], p[1], p[2] / 4, 0, Math.PI * 2);
    c.fill();
    return;
  }
  for (let i = 3; i < p.length; i += 3) {
    c.lineWidth = (p[i - 1] + p[i + 2]) / 4;
    c.beginPath();
    c.moveTo(p[i - 3], p[i - 2]);
    c.lineTo(p[i], p[i + 1]);
    c.stroke();
  }
}

/** ページ全体（紙の所）を c に描く。c の原点は紙の左上（y = top） */
function renderPage(c, page, paper) {
  const top = topOf(page.sh);
  c.save();
  c.fillStyle = "#fff";
  c.fillRect(0, 0, page.sw, page.sh - top);
  c.translate(0, -top);
  if (page.bg) {
    const [x, y, w, h] = bgRect(page.sw, page.sh, page.bg.width, page.bg.height);
    c.imageSmoothingQuality = "high";
    c.drawImage(page.bg, x, y, w, h);
  } else {
    paperLines(c, page.sw, page.sh, paper);
  }
  for (const s of page.strokes) drawStroke(c, s);
  c.restore();
}

function redraw() {
  const p = st.page;
  if (!p) {
    view.width = 1;
    view.height = 1;
    return;
  }
  const top = topOf(p.sh);
  if (view.width !== p.sw || view.height !== p.sh - top) {
    view.width = p.sw;
    view.height = p.sh - top;
  }
  renderPage(ctx, p, st.paper);
}

function renderLabel() {
  $("pageLabel").textContent = st.pages.length ? `${st.cur + 1} / ${st.pages.length}` : "- / -";
  $("prev").disabled = st.cur <= 0;
  $("next").disabled = st.cur >= st.pages.length - 1;
  $("undo").disabled = !st.undo.length;
}

// ---------------------------------------------------------------- 文書とページ

async function loadDocs(select) {
  const items = await apiList(NOTES);
  const docs = items.filter((e) => e.dir && !e.name.startsWith(".")).map((e) => e.name).sort();
  st.docs = [DEFAULT_DOC, ...docs.filter((d) => d !== DEFAULT_DOC)];
  const ul = $("docs");
  ul.innerHTML = "";
  for (const d of st.docs) {
    const li = document.createElement("li");
    li.textContent = d === DEFAULT_DOC ? "ノート" : d;
    li.dataset.doc = d;
    li.onclick = () => openDoc(d);
    ul.appendChild(li);
  }
  await openDoc(select && st.docs.includes(select) ? select : st.doc && st.docs.includes(st.doc) ? st.doc : st.docs[0]);
}

async function openDoc(doc) {
  await flushSave();
  st.doc = doc;
  for (const li of $("docs").children) li.classList.toggle("sel", li.dataset.doc === doc);
  status("読み込んでいます…");
  const items = await apiList(`${NOTES}/${doc}`);
  const nums = new Set();
  st.frame = [DEF_W, DEF_H];
  for (const e of items) {
    const m = /^(\d+(?:-\d+)*)\.(ink|bg\.jpg)$/.exec(e.name);
    if (m) nums.add(m[1]);
  }
  st.pages = [...nums].sort(byPage);
  if (!st.pages.length) st.pages = ["001"];
  // 座標の基準は、文書のどれかの .ink に合わせる（Kindle の画面の大きさ）
  const anyInk = items.find((e) => /^\d+(-\d+)*\.ink$/.test(e.name));
  if (anyInk) {
    const b = await getFile(`${NOTES}/${doc}/${anyInk.name}`);
    const ink = b && parseInk(await b.arrayBuffer());
    if (ink) st.frame = [ink.sw, ink.sh];
  }
  await openPage(0);
}

// ページの名前（001、間に足したページは 002-1）は、- で分けた数の並びとして比べる
function byPage(a, b) {
  const [p, q] = [a, b].map((s) => s.split("-").map(Number));
  for (let i = 0; i < Math.max(p.length, q.length); i++) if ((p[i] ?? -1) !== (q[i] ?? -1)) return (p[i] ?? -1) - (q[i] ?? -1);
  return 0;
}
const pagePath = (num, ext) => `${NOTES}/${st.doc}/${num}${ext}`;

async function openPage(i) {
  await flushSave();
  st.cur = i;
  st.undo = [];
  const num = st.pages[i];
  status("読み込んでいます…");
  const [inkB, bgB] = await Promise.all([getFile(pagePath(num, ".ink")), getFile(pagePath(num, ".bg.jpg"))]);
  const ink = inkB ? parseInk(await inkB.arrayBuffer()) : null;
  const page = { num, sw: st.frame[0], sh: st.frame[1], strokes: [], bg: null };
  if (ink) Object.assign(page, { sw: ink.sw, sh: ink.sh, strokes: ink.strokes });
  if (bgB) page.bg = await createImageBitmap(bgB);
  st.page = page;
  redraw();
  renderLabel();
  status(page.bg ? "画像に書き込めます" : "");
}

// ---------------------------------------------------------------- 保存（線を書くたびに .ink、少し間をおいて見る用の .jpg）

let jpgTimer = null;
let jpgPage = null; // 見る用の .jpg をまだ書いていないページ
let saving = Promise.resolve();

function saveInk() {
  const p = st.page;
  const path = pagePath(p.num, ".ink");
  const job = p.strokes.length ? putFile(path, inkBlob(p)) : del(path);
  saving = saving.then(() => job).then(
    () => status("保存しました"),
    (e) => status("保存できませんでした: " + e.message, true),
  );
  clearTimeout(jpgTimer);
  jpgPage = p;
  jpgTimer = setTimeout(() => {
    jpgTimer = null;
    saveJpg(p);
  }, 2000);
}

function pageCanvas(page) {
  const c = document.createElement("canvas");
  c.width = page.sw;
  c.height = page.sh - topOf(page.sh);
  renderPage(c.getContext("2d"), page, st.paper);
  return c;
}

async function saveJpg(page) {
  const path = `${NOTES}/${st.doc}/${page.num}.jpg`;
  if (!page.strokes.length) {
    await del(path).catch(() => {});
    return;
  }
  const blob = await new Promise((r) => pageCanvas(page).toBlob(r, "image/jpeg", 0.85));
  await putFile(path, blob).catch((e) => status("画像を保存できませんでした: " + e.message, true));
}

async function flushSave() {
  if (jpgTimer) {
    clearTimeout(jpgTimer);
    jpgTimer = null;
    await saveJpg(jpgPage);
  }
  await saving;
}

// ---------------------------------------------------------------- 書く

function toPage(ev) {
  const r = view.getBoundingClientRect();
  const p = st.page;
  const x = ((ev.clientX - r.left) / r.width) * view.width;
  const y = ((ev.clientY - r.top) / r.height) * view.height + topOf(p.sh);
  return [Math.round(x), Math.round(y)];
}

function radius4(pressure, eraser) {
  const dpmm = dpmmOf(st.page.sw);
  let r;
  if (eraser) r = (ERASER_R / 10) * dpmm;
  else {
    const base = (WIDTHS[st.width] / 10) * dpmm;
    r = pressure == null ? base : base * (0.45 + 0.75 * pressure);
  }
  return Math.max(2, Math.floor(r * 4));
}

let cur = null; // 書いている線 {pts: [], eraser, hits: Set}

function eraseAt(x, y, r4) {
  const rr = r4 / 4;
  const top = topOf(st.page.sh);
  st.page.strokes.forEach((s, i) => {
    if (cur.hits.has(i) || s.col & 2 || isItem(s)) return; // ロックした線は消さない
    const p = s.pts;
    for (let k = 0; k < p.length; k += 3) {
      const d = rr + p[k + 2] / 4;
      const dx = p[k] - x, dy = p[k + 1] - y;
      if (dx * dx + dy * dy <= d * d) {
        cur.hits.add(i);
        ctx.save();
        ctx.translate(0, -top);
        ctx.globalAlpha = 0.25;
        drawStroke(ctx, { col: 1, pts: p.map((v, j) => (j % 3 === 2 ? v + 8 : v)) });
        ctx.restore();
        break;
      }
    }
  });
}

function addPoint(ev) {
  const [x, y0] = toPage(ev);
  const top = topOf(st.page.sh);
  const y = Math.max(top, y0);
  const pressure = ev.pointerType === "pen" ? ev.pressure : null;
  const r4 = radius4(pressure, cur.eraser);
  if (cur.eraser) {
    eraseAt(x, y, r4);
    return;
  }
  const p = cur.pts;
  const n = p.length;
  if (n) {
    const dx = x - p[n - 3], dy = y - p[n - 2];
    if (dx * dx + dy * dy < 4) return;
  }
  p.push(x, y, r4);
  ctx.save();
  ctx.translate(0, -top);
  drawStroke(ctx, { col: 0, pts: n ? p.slice(n - 3) : p.slice() });
  ctx.restore();
}

view.addEventListener("pointerdown", (ev) => {
  if (!st.page || (ev.pointerType === "mouse" && ev.button !== 0 && ev.button !== 5)) return;
  view.setPointerCapture(ev.pointerId);
  // ペンのお尻（button 5）か、消しゴムの道具なら消す
  cur = { pts: [], eraser: st.tool === "eraser" || ev.button === 5 || (ev.buttons & 32) !== 0, hits: new Set() };
  addPoint(ev);
  ev.preventDefault();
});
view.addEventListener("pointermove", (ev) => {
  if (!cur) return;
  const evs = ev.getCoalescedEvents ? ev.getCoalescedEvents() : [ev];
  for (const e of evs.length ? evs : [ev]) addPoint(e);
});
function endStroke() {
  if (!cur) return;
  const c = cur;
  cur = null;
  if (c.eraser) {
    if (c.hits.size) {
      const idx = [...c.hits].sort((a, b) => a - b);
      const removed = idx.map((i) => [i, st.page.strokes[i]]);
      for (const i of [...idx].reverse()) st.page.strokes.splice(i, 1);
      st.undo.push({ kind: "del", removed });
      saveInk();
    }
    redraw();
  } else if (c.pts.length >= 3) {
    const s = { col: 0, pts: Int16Array.from(c.pts) };
    st.page.strokes.push(s);
    st.undo.push({ kind: "add", stroke: s });
    saveInk();
  }
  renderLabel();
}
view.addEventListener("pointerup", endStroke);
view.addEventListener("pointercancel", endStroke);

function undo() {
  const u = st.undo.pop();
  if (!u) return;
  const ss = st.page.strokes;
  if (u.kind === "add") {
    const i = ss.lastIndexOf(u.stroke);
    if (i >= 0) ss.splice(i, 1);
  } else {
    for (const [i, s] of u.removed) ss.splice(i, 0, s);
  }
  saveInk();
  redraw();
  renderLabel();
}

// ---------------------------------------------------------------- 画像・PDF から文書を作る

async function newDoc(file) {
  const msg = $("newMsg");
  let title = docTitle(file.name);
  let k = 2;
  while (st.docs.includes(title)) title = `${docTitle(file.name)} (${k++})`;
  try {
    msg.textContent = "ページを画像にしています…";
    const pages = await filePages(file, (a, b) => { msg.textContent = `ページを画像にしています… ${a} / ${b}`; });
    for (let i = 0; i < pages.length; i++) {
      msg.textContent = `Kindle に入れています… ${i + 1} / ${pages.length}`;
      await putFile(`${NOTES}/${title}/${pageName(i)}`, pages[i]);
    }
    msg.textContent = `「${title}」を作りました（${pages.length} ページ）`;
    await loadDocs(title);
  } catch (e) {
    msg.textContent = "作れませんでした: " + e.message;
  }
}

// ---------------------------------------------------------------- 書き出す

async function saveImage() {
  const c = pageCanvas(st.page);
  const blob = await new Promise((r) => c.toBlob(r, "image/png"));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${st.doc}-${st.page.num}.png`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

async function printAll() {
  await flushSave();
  const area = $("printArea");
  area.innerHTML = "";
  status("印刷の用意をしています…");
  const keep = st.cur;
  for (let i = 0; i < st.pages.length; i++) {
    const num = st.pages[i];
    const [inkB, bgB] = await Promise.all([getFile(pagePath(num, ".ink")), getFile(pagePath(num, ".bg.jpg"))]);
    const ink = inkB ? parseInk(await inkB.arrayBuffer()) : null;
    const page = { num, sw: st.frame[0], sh: st.frame[1], strokes: [], bg: null };
    if (ink) Object.assign(page, { sw: ink.sw, sh: ink.sh, strokes: ink.strokes });
    if (bgB) page.bg = await createImageBitmap(bgB);
    const img = document.createElement("img");
    img.src = pageCanvas(page).toDataURL("image/jpeg", 0.92);
    area.appendChild(img);
  }
  st.cur = keep;
  status("");
  await Promise.all([...area.querySelectorAll("img")].map((im) => im.decode().catch(() => {})));
  window.print();
}

// ---------------------------------------------------------------- 始める

function setTool(t) {
  st.tool = t;
  $("toolPen").classList.toggle("on", t === "pen");
  $("toolEraser").classList.toggle("on", t === "eraser");
}

async function start() {
  if (!ON_DEVICE) {
    $("offDevice").hidden = false;
    return;
  }
  $("editor").hidden = false;
  try {
    const b = await getFile("/config/inknote.json");
    if (b) {
      const conf = JSON.parse(await b.text());
      if (conf.paper) st.paper = conf.paper;
      if (Number.isInteger(conf.width)) st.width = conf.width % WIDTHS.length;
    }
  } catch {
    /* 設定が無くても使える */
  }
  $("width").value = String(st.width);
  const want = new URLSearchParams(location.search).get("doc");
  try {
    await loadDocs(want);
  } catch (e) {
    status(e.message, true);
  }
}

$("prev").onclick = () => st.cur > 0 && openPage(st.cur - 1);
$("next").onclick = () => st.cur < st.pages.length - 1 && openPage(st.cur + 1);
$("addPage").onclick = async () => {
  st.pages.push(String(parseInt(st.pages[st.pages.length - 1] || "0", 10) + 1).padStart(3, "0"));
  await openPage(st.pages.length - 1);
  status("白紙のページを足しました（書くと保存されます）");
};
$("toolPen").onclick = () => setTool("pen");
$("toolEraser").onclick = () => setTool("eraser");
$("width").onchange = () => { st.width = Number($("width").value); };
$("undo").onclick = undo;
$("saveImg").onclick = saveImage;
$("print").onclick = printAll;
$("newDoc").onclick = () => $("newFile").click();
$("newFile").onchange = (ev) => {
  const f = ev.target.files[0];
  ev.target.value = "";
  if (f) newDoc(f);
};
document.addEventListener("keydown", (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === "z") {
    ev.preventDefault();
    undo();
  } else if (ev.key === "ArrowLeft") $("prev").click();
  else if (ev.key === "ArrowRight") $("next").click();
});
window.addEventListener("beforeunload", () => { if (jpgTimer) saveJpg(jpgPage); });

start();
