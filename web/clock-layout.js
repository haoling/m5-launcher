// 時計の配置（clock_layouts.json）を作るページ。
//
// ファイルの形と読み方は apps/clock/clock_layouts.py（normalize）、描き方は apps/clock/clock_face.py に合わせる。
// 見本の絵は端末の字体ではなくブラウザの字体で描くので、字の幅は少し違う。

const $ = (id) => document.getElementById(id);
const STORE = "m5-clock-layout-editor";
// 端末のファイルサーバー（apps/fileserver）が /web/ から出しているときは、端末のファイルを読み書きする
const ON_DEVICE = location.pathname.startsWith("/web/");
const DEV_PATH = new URLSearchParams(location.search).get("path") || "/config/clock_layouts.json";
let devSaved = null; // 端末に保存した（読んだ）ときの中身

// ---------------------------------------------------------------- 状態

const st = {
  screen: [540, 960], // 縦向きの (幅, 高さ)
  layouts: [], // ファイルの配置（ファイルの形の dict そのまま。知らないキーも残す）
  cur: -1,
  sel: null, // 選んでいる部品の名前
};
let bg = null; // 背景の ImageBitmap
let builtinCache = null;

function save() {
  if (ON_DEVICE) return; // 端末のファイルを直しているときは、ブラウザには残さない
  try {
    localStorage.setItem(STORE, JSON.stringify({ screen: st.screen, layouts: st.layouts, cur: st.cur }));
  } catch (e) {
    /* 容量など。残せなくても使える */
  }
}

function restore() {
  try {
    const s = JSON.parse(localStorage.getItem(STORE) || "null");
    if (s && Array.isArray(s.layouts)) {
      st.layouts = s.layouts.filter((d) => d && typeof d === "object");
      st.cur = Math.min(s.cur ?? 0, st.layouts.length - 1);
      if (Array.isArray(s.screen) && s.screen.length === 2) st.screen = s.screen.map((v) => +v || 540);
    }
  } catch (e) {
    /* 壊れていたら空から */
  }
}

const curLay = () => st.layouts[st.cur] || null;
const kindOf = (d) => (["analog", "digital", "words"].includes(d.kind ?? "analog") ? d.kind ?? "analog" : null);
const screenOf = (land) => (land ? [st.screen[1], st.screen[0]] : st.screen.slice());

// ---------------------------------------------------------------- 読む（clock_layouts.normalize と同じ決まり）

const COLORS = { black: "#000000", white: "#ffffff", gray: "#888888", grey: "#888888", lightgray: "#cccccc", darkgray: "#555555" };
const ALIGNS = { left: "l", center: "c", right: "r", l: "l", c: "c", r: "r" };

class LayoutError extends Error {}

class Part {
  constructor(raw, key, required = true) {
    this.key = key;
    let v = raw[key];
    if (v == null) {
      if (required) throw new LayoutError(`「${key}」がありません`);
      v = {};
    }
    if (typeof v !== "object" || Array.isArray(v)) throw new LayoutError(`「${key}」が {...} ではありません`);
    this.d = v;
  }
  bad(k, what) {
    return new LayoutError(`${this.key} の ${k} が${what}`);
  }
  num(k, def, lo = -2000, hi = 4000) {
    const v = this.d[k];
    if (v == null) {
      if (def === undefined) throw this.bad(k, "ありません");
      return def;
    }
    if (typeof v !== "number" || !isFinite(v)) throw this.bad(k, "数ではありません");
    if (v < lo || v > hi) throw this.bad(k, ` ${lo}〜${hi} の外です`);
    return Math.trunc(v);
  }
  color(k, def) {
    const v = this.d[k];
    if (v == null) return def;
    if (typeof v === "string") {
      const s = v.trim().toLowerCase();
      if (COLORS[s]) return COLORS[s];
      if (/^#[0-9a-f]{6}$/.test(s)) return s;
    }
    throw this.bad(k, "色（\"#RRGGBB\" か black / white / gray）ではありません");
  }
  align(k = "align", def = "c") {
    const v = this.d[k];
    if (v == null) return def;
    if (!(v in ALIGNS)) throw this.bad(k, " left / center / right ではありません");
    return ALIGNS[v];
  }
  choice(k, options, def) {
    const v = this.d[k];
    if (v == null) {
      if (def === undefined) throw this.bad(k, "ありません");
      return def;
    }
    if (!options.includes(v)) throw this.bad(k, ` ${options.join(" / ")} のどれでもありません`);
    return v;
  }
  flag(k, def = false) {
    const v = this.d[k] ?? def;
    if (typeof v !== "boolean") throw this.bad(k, " true か false ではありません");
    return v;
  }
}

/** ファイルの配置を描くときの形にする。壊れていたら LayoutError。 */
function normalize(raw) {
  const kind = kindOf(raw);
  if (!kind) throw new LayoutError("kind が analog / digital / words ではありません");
  const land = raw.land ?? false;
  if (typeof land !== "boolean") throw new LayoutError("land が true か false ではありません");
  const [W, H] = screenOf(land);
  const lay = { kind, land, band: null };
  let p;
  if (raw.band != null) {
    p = new Part(raw, "band");
    lay.band = { x: p.num("x"), y: p.num("y"), w: p.num("w", undefined, 1), h: p.num("h", undefined, 1),
      color: p.color("color", "#ffffff"), line: p.color("line", "#000000") };
  }
  if (kind === "analog") {
    p = new Part(raw, "dial");
    const nums = p.choice("numerals", ["all", "quarter", "none"], "all");
    lay.dial = { x: p.num("x"), y: p.num("y"), r: p.num("r", undefined, 20, 1000), numerals: nums === "none" ? null : nums,
      color: p.color("color", "#000000"), fan: p.color("fan", "#aaaaaa") };
  } else if (kind === "digital") {
    p = new Part(raw, "hour");
    lay.hour = { x: p.num("x"), y: p.num("y"), h: p.num("h", undefined, 20, 1000), align: p.align(), color: p.color("color", "#000000") };
    p = new Part(raw, "ruler");
    lay.ruler = { x: p.num("x"), y: p.num("y"), w: p.num("w", undefined, 60), h: p.num("h", undefined, 8),
      color: p.color("color", "#000000"), fill: p.color("fill", "#aaaaaa") };
  } else {
    p = new Part(raw, "words");
    lay.words = { x: p.num("x"), y: p.num("y"), w: p.num("w", undefined, 40), h: p.num("h", undefined, 24),
      align: p.align(), size: p.num("size", 72, 24, 400), color: p.color("color", "#000000"), lines: p.choice("lines", [1, 2], 2) };
  }
  p = new Part(raw, "date", false);
  const style = p.choice("style", ["2lines", "1line", "window", "none"], Object.keys(p.d).length ? undefined : "none");
  if (style === "window" && kind !== "analog") throw new LayoutError("date の style \"window\" はアナログの配置でだけ使えます");
  const date = { style, color: p.color("color", "#000000") };
  if (style === "2lines" || style === "1line") {
    date.x = p.num("x");
    date.y = p.num("y");
    date.align = p.align();
    date.size = p.num("size", style === "2lines" ? 72 : 24, 9, 400);
  }
  lay.date = date;

  p = new Part(raw, "weather", false);
  const wx = { size: p.num("size", 24, 24, 400), color: p.color("color", "#000000") };
  if ("x" in p.d || "y" in p.d) {
    wx.at = "xy";
    wx.x = p.num("x");
    wx.y = p.num("y");
    wx.align = p.align();
    wx.lines = p.choice("lines", [1, 2], 1);
  } else {
    const at = p.choice("at", ["below", "above", "notes", "none"], "notes");
    if ((at === "below" || at === "above") && style !== "2lines" && style !== "1line")
      throw new LayoutError(`weather の at "${at}" は、日付を出す配置（style が 2lines か 1line）でだけ使えます`);
    wx.at = at;
  }
  lay.weather = wx;

  p = new Part(raw, "battery", false);
  const size = p.num("size", 24, 24, 400);
  lay.battery = { x: p.num("x", W - 20), bottom: p.num("bottom", H - 16), align: p.align("align", "r"), size,
    max_size: Math.max(size, p.num("max_size", 72, 24, 400)), short: p.flag("short"), color: p.color("color", "#000000") };
  return lay;
}

/** 配置 i の問題の [[種類, 文]]。種類は "err"（端末で読めない）か "warn"。 */
function problems(i) {
  const raw = st.layouts[i];
  const out = [];
  const id = raw.id;
  if (typeof id !== "string" || !id) out.push(["err", "id がありません（設定に残る名前です）"]);
  else {
    if (!/^[A-Za-z0-9_\-]+$/.test(id)) out.push(["warn", "id は英数字（と _ -）にしてください"]);
    if (st.layouts.some((d, j) => j !== i && d.id === id)) out.push(["err", `id「${id}」が重なっています（後のものは出ません）`]);
  }
  let lay;
  try {
    lay = normalize(raw);
  } catch (e) {
    if (!(e instanceof LayoutError)) throw e;
    out.push(["err", e.message]);
    return out;
  }
  const [W, H] = screenOf(lay.land);
  const f = frameFor(lay);
  for (const b of f.boxes) {
    const [x, y, w, h] = b.box;
    if (x < 0 || y < 0 || x + w > W || y + h > H) out.push(["warn", `${PART_NAMES[b.name] || b.name}が画面からはみ出しています`]);
  }
  return out;
}

// ---------------------------------------------------------------- 新しい配置

function newLayout(kind, land) {
  const [W, H] = screenOf(land);
  const c = (v) => Math.round(v);
  const base = { id: uniqueId(kind === "analog" ? "my" : kind === "digital" ? "d_my" : "w_my"), kind,
    name: land ? "横向き・自分の配置" : "自分の配置" };
  if (land) base.land = true;
  const s = Math.min(W, H);
  if (kind === "analog") {
    base.dial = land ? { x: c(W * 0.3), y: c(H / 2), r: c(s * 0.44), numerals: "all", color: "#000000", fan: "#AAAAAA" }
      : { x: c(W / 2), y: c(H * 0.4), r: c(s * 0.44), numerals: "all", color: "#000000", fan: "#AAAAAA" };
  } else if (kind === "digital") {
    base.hour = land ? { x: 60, y: 60, h: 280, align: "left", color: "#000000" }
      : { x: c(W / 2), y: c(H * 0.12), h: 280, align: "center", color: "#000000" };
    base.ruler = land ? { x: 60, y: c(H * 0.72), w: c(W - 120), h: 50, color: "#000000", fill: "#AAAAAA" }
      : { x: 40, y: c(H * 0.47), w: c(W - 80), h: 56, color: "#000000", fill: "#AAAAAA" };
  } else {
    base.words = land ? { x: 40, y: c(H * 0.2), w: c(W * 0.58), h: c(H * 0.52), align: "left", size: 72, color: "#000000" }
      : { x: 20, y: c(H * 0.18), w: c(W - 40), h: c(H / 3), align: "center", size: 72, color: "#000000" };
  }
  base.date = land ? { style: "2lines", x: c(W * 0.78), y: c(H * 0.28), align: "center", size: 72, color: "#000000" }
    : { style: "2lines", x: c(W / 2), y: c(H * 0.66), align: "center", size: 72, color: "#000000" };
  base.weather = { at: "below", size: 24, color: "#000000" };
  base.battery = { x: W - 20, bottom: H - 16, align: "right", size: 24, max_size: 72, short: false, color: "#000000" };
  return base;
}

function uniqueId(stem) {
  const used = new Set(st.layouts.map((d) => d.id));
  if (!used.has(stem)) return stem;
  for (let n = 2; ; n++) if (!used.has(`${stem}${n}`)) return `${stem}${n}`;
}

/** 部品を足すときの既定。 */
function defaultPart(key, raw) {
  const [W, H] = screenOf(!!raw.land);
  switch (key) {
    case "band": return raw.land ? { x: 0, y: H - 180, w: W, h: 180, color: "#FFFFFF", line: "#000000" }
      : { x: 0, y: H - 260, w: W, h: 260, color: "#FFFFFF", line: "#000000" };
    case "dial": return { x: Math.round(W / 2), y: Math.round(H / 2), r: Math.round(Math.min(W, H) * 0.4), numerals: "all", color: "#000000", fan: "#AAAAAA" };
    case "hour": return { x: Math.round(W / 2), y: 60, h: 240, align: "center", color: "#000000" };
    case "ruler": return { x: 40, y: Math.round(H / 2), w: W - 80, h: 50, color: "#000000", fill: "#AAAAAA" };
    case "words": return { x: 20, y: Math.round(H * 0.2), w: W - 40, h: Math.round(H / 3), align: "center", size: 72, color: "#000000" };
  }
  return {};
}

// ---------------------------------------------------------------- 内蔵の配置（Pages を組むときに clock_layouts.py から書き出したもの）

async function loadBuiltin() {
  if (!builtinCache) {
    const r = await fetch("clock-layouts-builtin.json");
    if (!r.ok) throw new Error(`内蔵の配置が取れません（${r.status}）`);
    builtinCache = await r.json();
  }
  const key = st.screen.join("x");
  if (builtinCache[key]) return { layouts: structuredClone(builtinCache[key]), note: "" };
  // 指定した大きさ: 540x960 のものを画面の比で伸ばす（円の半径と字の大きさはそのまま）
  const src = structuredClone(builtinCache["540x960"]);
  for (const d of src) {
    const [W, H] = screenOf(!!d.land);
    const [w0, h0] = d.land ? [960, 540] : [540, 960];
    const kx = W / w0, ky = H / h0;
    for (const [k, v] of Object.entries(d)) {
      if (!v || typeof v !== "object") continue;
      for (const f of ["x", "w"]) if (typeof v[f] === "number") v[f] = Math.round(v[f] * kx);
      for (const f of ["y", "h", "bottom"]) if (typeof v[f] === "number" && !(k === "hour" && f === "h")) v[f] = Math.round(v[f] * ky);
    }
  }
  return { layouts: src, note: "540×960 の内蔵の配置を画面の比で伸ばしました。位置を確かめてください。" };
}

// ---------------------------------------------------------------- 書き出す（clock_layouts._dumps_one と同じ書き方）

const PART_ORDER = ["band", "dial", "hour", "ruler", "words", "date", "weather", "battery"];

function dumpOne(d) {
  const head = [];
  const parts = [];
  const others = [];
  for (const [k, v] of Object.entries(d)) {
    if (v && typeof v === "object" && !Array.isArray(v)) (PART_ORDER.includes(k) ? parts : others).push([k, v]);
    else head.push(`${JSON.stringify(k)}: ${JSON.stringify(v)}`);
  }
  parts.sort((a, b) => PART_ORDER.indexOf(a[0]) - PART_ORDER.indexOf(b[0]));
  const rows = [...parts, ...others].map(([k, v]) =>
    `      ${JSON.stringify(k)}: {${Object.entries(v).map(([a, b]) => `${JSON.stringify(a)}: ${JSON.stringify(b)}`).join(", ")}}`);
  return "    {" + head.join(", ") + (rows.length ? ",\n" + rows.join(",\n") + "\n    }" : "}");
}

const dumps = () => '{"layouts": [\n' + st.layouts.map(dumpOne).join(",\n") + "\n]}\n";

// ---------------------------------------------------------------- 見本の絵（clock_face.py の描き方をなぞる）

const view = $("view");
const ctx = view.getContext("2d");
const PART_NAMES = { band: "帯", dial: "文字盤", hour: "時の数字", ruler: "分の目盛り", words: "言葉の欄", date: "日付", weather: "天気", battery: "電池の行" };
const WEEK = "日月火水木金土";
const DEJAVU = [9, 12, 18, 24, 40, 56, 72];
const SANS = '"Noto Sans JP", "Hiragino Sans", "Yu Gothic", sans-serif';
const NUMF = '"DejaVu Sans", Verdana, "Noto Sans", sans-serif';
const WEATHER_GAP = 20;
const sc = (size) => Math.max(1, Math.floor((size + 12) / 24));

function sample() {
  const [hh, mm] = ($("sTime").value || "10:10").split(":").map((v) => +v || 0);
  const width = +$("sWidth").value;
  const now = new Date();
  return { hour: hh, minute: Math.floor(mm / width) * width, width, month: now.getMonth() + 1, day: now.getDate(), wd: WEEK[now.getDay()] };
}

function hourWords(h) {
  h = ((h % 24) + 24) % 24;
  return h < 12 ? `午前${h}時` : `午後${h - 12}時`;
}

/** clock_words.phrase と同じ言い回し。 */
function phrase(hour, minute, width) {
  if (width <= 1) return [hourWords(hour), minute ? `${minute}分` : "ちょうど"];
  if (minute === 0) return [hourWords(hour) + "を", "すぎたところ"];
  if (minute === 30) return [hourWords(hour), "半すぎ"];
  if (minute >= 50) {
    if (minute + width >= 60) return ["もうすぐ", hourWords(hour + 1)];
    return [hourWords(hour + 1) + "まで", `あと${60 - minute}分`];
  }
  return [hourWords(hour), `${minute}分すぎ`];
}

// 字の並び（runs）: [文字, "ja" | "num", 高さ] の並び
function runSize([text, font, px]) {
  ctx.font = `${px}px ${font === "num" ? NUMF : SANS}`;
  return [Math.ceil(ctx.measureText(text).width), px];
}

function measure(runs) {
  let w = 0, h = 0;
  for (const r of runs) {
    const [tw, th] = runSize(r);
    w += tw;
    h = Math.max(h, th);
  }
  return [w, h];
}

/** runs を 1 行に。y は行の上端、高さの違う字は真ん中にそろえる。 */
function text(runs, x, y, align, color, look) {
  const sizes = runs.map(runSize);
  const w = sizes.reduce((a, s) => a + s[0], 0);
  const h = Math.max(...sizes.map((s) => s[1]));
  const left = align === "l" ? x : align === "r" ? x - w : x - w / 2;
  ctx.textBaseline = "middle";
  let cx = left;
  runs.forEach((r, i) => {
    ctx.font = `${r[2]}px ${r[1] === "num" ? NUMF : SANS}`;
    if (look.halo) {
      ctx.lineJoin = "round";
      ctx.lineWidth = 5;
      ctx.strokeStyle = haloColor(color);
      ctx.strokeText(r[0], cx, y + h / 2);
    }
    ctx.fillStyle = color;
    ctx.fillText(r[0], cx, y + h / 2);
    cx += sizes[i][0];
  });
  return [left, y, w, h];
}

function haloColor(c) {
  const v = parseInt(c.slice(1), 16);
  const lum = ((v >> 16) & 255) * 0.3 + ((v >> 8) & 255) * 0.59 + (v & 255) * 0.11;
  return lum < 128 ? "#ffffff" : "#000000";
}

function roundRect(x, y, w, h, r, color, stroke) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  if (stroke) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.stroke();
  } else {
    ctx.fillStyle = color;
    ctx.fill();
  }
}

const plate = (x, y, w, h, pad = 14) => roundRect(x - pad, y - pad, w + pad * 2, h + pad * 2, 16, "#ffffff");

function dateRuns(d, t) {
  if (d.style === "2lines") {
    const num = Math.max(...DEJAVU.filter((s) => s <= d.size), DEJAVU[0]);
    const ks = d.size >= 48 ? 2 : 1;
    return [[[String(t.month), "num", num], ["月", "ja", 24 * ks], [String(t.day), "num", num], ["日", "ja", 24 * ks]],
      [[`${t.wd}曜日`, "ja", 24 * ks]]];
  }
  return [[[`${t.month}/${t.day}（${t.wd}）`, "ja", 24 * sc(d.size)]]];
}

function dateSize(d, t) {
  const dims = dateRuns(d, t).map(measure);
  return [Math.max(...dims.map((v) => v[0])), dims.reduce((a, v) => a + v[1], 0) + 10 * (dims.length - 1)];
}

function hourGeom(d) {
  const { x, y, h, align } = d;
  const dw = Math.floor(h * 52 / 100);
  const t = Math.max(6, Math.floor(h * 12 / 100));
  const gap = Math.floor(h * 14 / 100);
  const ls = Math.max(1, Math.min(3, Math.floor((h + 60) / 80)));
  const bw = dw * 2 + gap + 12 + 24 * ls;
  const left = align === "l" ? x : align === "r" ? x - bw : x - Math.floor(bw / 2);
  return { box: [left - 14, y - 14, bw + 28, h + 28], left, dw, t, gap, ls };
}

const SEG = ["abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg"];

function digit(x, y, w, h, t, n, color) {
  const g = Math.max(2, Math.floor(t / 5));
  const xl = x + t / 2, xr = x + w - t / 2, yt = y + t / 2, ym = y + h / 2, yb = y + h - t / 2;
  ctx.strokeStyle = color;
  ctx.lineWidth = t;
  ctx.lineCap = "butt";
  const seg = (x0, y0, x1, y1) => {
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();
  };
  const on = SEG[n];
  if (on.includes("a")) seg(xl + g, yt, xr - g, yt);
  if (on.includes("g")) seg(xl + g, ym, xr - g, ym);
  if (on.includes("d")) seg(xl + g, yb, xr - g, yb);
  if (on.includes("f")) seg(xl, yt + g, xl, ym - g);
  if (on.includes("b")) seg(xr, yt + g, xr, ym - g);
  if (on.includes("e")) seg(xl, ym + g, xl, yb - g);
  if (on.includes("c")) seg(xr, ym + g, xr, yb - g);
}

const rad = (deg) => (deg - 90) * Math.PI / 180;
const pt = (cx, cy, deg, r) => [cx + r * Math.cos(rad(deg)), cy + r * Math.sin(rad(deg))];

function drawDial(d, t, look) {
  const { x: cx, y: cy, r, color } = d;
  const lw = Math.max(3, Math.floor(r / 60));
  ctx.lineCap = "butt";
  if (look.halo) {
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = lw + 6;
    ctx.beginPath();
    ctx.arc(cx, cy, r - lw / 2, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.strokeStyle = color;
  ctx.lineWidth = lw;
  ctx.beginPath();
  ctx.arc(cx, cy, r - lw / 2, 0, Math.PI * 2);
  ctx.stroke();
  for (let i = 0; i < 60; i++) {
    let r0, w;
    if (i % 15 === 0) [r0, w] = [0.86, Math.max(4, Math.floor(r / 32))];
    else if (i % 5 === 0) [r0, w] = [0.88, Math.max(3, Math.floor(r / 48))];
    else if (r < 140) continue;
    else [r0, w] = [0.93, 2];
    ctx.lineWidth = w;
    ctx.beginPath();
    ctx.moveTo(...pt(cx, cy, i * 6, r * r0));
    ctx.lineTo(...pt(cx, cy, i * 6, r * 0.965));
    ctx.stroke();
  }
  if (d.numerals) {
    const big = r >= 200;
    const px = big ? 40 : 24;
    const rr = r * (big ? 0.73 : 0.68);
    for (const h of d.numerals === "all" ? [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] : [12, 3, 6, 9]) {
      const [x, y] = pt(cx, cy, h * 30, rr);
      text([[String(h), "num", px]], x, y - px / 2, "c", color, look);
    }
  }
  // 分の帯（今の範囲）
  const a0 = t.minute * 6, a1 = (t.minute + t.width) * 6;
  const rIn = r * 0.6, rOut = r * 0.85;
  ctx.beginPath();
  ctx.arc(cx, cy, (rIn + rOut) / 2, rad(a0), rad(a1));
  ctx.lineWidth = rOut - rIn + lw * 2;
  ctx.strokeStyle = color;
  ctx.stroke();
  ctx.lineWidth = rOut - rIn;
  ctx.strokeStyle = d.fan;
  ctx.stroke();
  ctx.lineWidth = lw;
  ctx.strokeStyle = color;
  for (const a of [a0, a1]) {
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(...pt(cx, cy, a, rIn));
    ctx.stroke();
  }
  // 時針
  const deg = ((t.hour % 12) + t.minute / 60) * 30;
  const half = r * 0.055;
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(...pt(cx, cy, deg + 180, r * 0.12));
  ctx.lineTo(...pt(cx, cy, deg - 90, half));
  ctx.lineTo(...pt(cx, cy, deg, r * 0.5));
  ctx.lineTo(...pt(cx, cy, deg + 90, half));
  ctx.fill();
  ctx.beginPath();
  ctx.arc(cx, cy, Math.max(6, r / 18), 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#ffffff";
  ctx.beginPath();
  ctx.arc(cx, cy, Math.max(2, r / 60), 0, Math.PI * 2);
  ctx.fill();
}

function weatherLines(scale) {
  return [[["☀︎", "ja", 24 * scale], [" 17/8°C ☂20% 💧60%", "ja", 24 * scale]]];
}

/** 配置を描いたときの部品の四角（つかむ・はみ出しを調べる）。描かずに求める。 */
function frameFor(lay) {
  const t = sample();
  const boxes = [];
  const [W, H] = screenOf(lay.land);
  if (lay.band) boxes.push({ name: "band", box: [lay.band.x, lay.band.y, lay.band.w, lay.band.h], resize: true });
  if (lay.kind === "analog") {
    const { x, y, r } = lay.dial;
    boxes.push({ name: "dial", box: [x - r, y - r, r * 2, r * 2], resize: true });
  } else if (lay.kind === "digital") {
    boxes.push({ name: "hour", box: hourGeom(lay.hour).box, resize: true });
    const d = lay.ruler;
    boxes.push({ name: "ruler", box: [d.x - 22, d.y - 14, d.w + 44, d.h + 58], resize: true });
  } else {
    const d = lay.words;
    boxes.push({ name: "words", box: [d.x, d.y, d.w, d.h], resize: true });
  }
  const d = lay.date;
  let dateBox = null;
  if (d.style === "2lines" || d.style === "1line") {
    const [bw, bh] = dateSize(d, t);
    dateBox = [d.align === "l" ? d.x : d.align === "r" ? d.x - bw : d.x - bw / 2, d.y, bw, bh];
    boxes.push({ name: "date", box: dateBox });
  }
  // 電池の行と、電池の上の天気（notes）
  const notes = [];
  const bat = $("sBat").value;
  const wxOn = $("sWx").checked && lay.weather.at !== "none";
  if (wxOn && lay.weather.at === "notes") notes.push(["wx", sc(lay.weather.size)]);
  if (bat !== "none") {
    const b = lay.battery;
    const base = sc(b.size);
    const pct = +bat;
    let s = base;
    let txt = `電池 ${pct}%`;
    // 見本の 30%・10% は「減ると大きく」（clock_face.battery_note）
    const g = Math.max(base, Math.min(pct >= 50 ? 1 : pct >= 20 ? 2 : 3, sc(b.max_size)));
    if (pct < 50 && g > base) s = g;
    else if (pct <= 15 && !b.short) txt += "（充電してください）";
    notes.push([txt, s]);
  }
  const noteRows = [];
  {
    const b = lay.battery;
    let bottom = b.bottom;
    for (let i = notes.length - 1; i >= 0; i--) {
      const [txt, s] = notes[i];
      const runs = txt === "wx" ? weatherLines(s)[0] : [[txt, "ja", 24 * s]];
      const [w, h] = measure(runs);
      const left = b.align === "l" ? b.x : b.align === "r" ? b.x - w : b.x - w / 2;
      noteRows.unshift({ runs, left, y: bottom - h, w, h, wx: txt === "wx" });
      bottom -= h + 8;
    }
    const bat = noteRows.filter((r) => !r.wx);
    if (bat.length) {
      const l = Math.min(...bat.map((r) => r.left)), tp = bat[0].y;
      boxes.push({ name: "battery", box: [l, tp, Math.max(...bat.map((r) => r.left + r.w)) - l, b.bottom - tp] });
    }
  }
  // 日付のそばの天気
  const wxRows = [];
  if (wxOn && lay.weather.at !== "notes") {
    const wx = lay.weather;
    const s = sc(wx.size);
    let runsList = weatherLines(s);
    if (wx.at === "xy" && wx.lines === 2) runsList = [[runsList[0][0]], [runsList[0][1]]];
    const dims = runsList.map(measure);
    const total = dims.reduce((a, v) => a + v[1], 0) + 6 * (dims.length - 1);
    let x, y, align;
    if (wx.at === "xy") [x, y, align] = [wx.x, wx.y, wx.align];
    else if (dateBox) {
      [x, y, align] = [d.x, d.y, d.align];
      y = wx.at === "below" ? y + dateBox[3] + WEATHER_GAP : y - WEATHER_GAP - total;
    }
    if (x !== undefined) {
      runsList.forEach((runs, i) => {
        const [w, h] = dims[i];
        wxRows.push({ runs, left: align === "l" ? x : align === "r" ? x - w : x - w / 2, y, w, h, x, align });
        y += h + 6;
      });
      const l = Math.min(...wxRows.map((r) => r.left));
      boxes.push({ name: "weather", box: [l, wxRows[0].y, Math.max(...wxRows.map((r) => r.left + r.w)) - l,
        wxRows.at(-1).y + wxRows.at(-1).h - wxRows[0].y], fixed: wx.at !== "xy" });
    }
  }
  return { t, boxes, noteRows, wxRows, dateBox, W, H };
}

function render() {
  const raw = curLay();
  const land = !!raw?.land;
  const [W, H] = screenOf(land);
  if (view.width !== W || view.height !== H) {
    view.width = W;
    view.height = H;
  }
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, W, H);
  if (bg) {
    ctx.save();
    ctx.filter = "grayscale(1)";
    if (document.querySelector("input[name=bgfit]:checked").value === "cover") {
      const s = Math.max(W / bg.width, H / bg.height);
      ctx.drawImage(bg, (W - bg.width * s) / 2, (H - bg.height * s) / 2, bg.width * s, bg.height * s);
    } else ctx.drawImage(bg, 0, 0);
    ctx.restore();
  }
  view.frame = null;
  if (!raw) return;
  let lay;
  try {
    lay = normalize(raw);
  } catch (e) {
    ctx.fillStyle = "#c43c32";
    ctx.font = `24px ${SANS}`;
    ctx.textBaseline = "top";
    ctx.fillText("この配置は読めません（右の赤い字）", 20, 20);
    return;
  }
  const look = { plate: !!bg && $("sPlate").value === "plate", halo: !!bg && $("sPlate").value === "halo" };
  const f = frameFor(lay);
  const t = f.t;
  const partPlate = (box) => {
    if (look.plate && !lay.band) roundRect(box[0] + 2, box[1] + 2, box[2] - 4, box[3] - 4, 16, "#ffffff");
  };
  // 帯
  if (lay.band) {
    const b = lay.band;
    ctx.fillStyle = b.color;
    ctx.fillRect(b.x, b.y, b.w, b.h);
    ctx.strokeStyle = b.line;
    ctx.lineWidth = 2;
    ctx.strokeRect(b.x + 1, b.y + 1, b.w - 2, b.h - 2);
  }
  // 時計の部品
  if (lay.kind === "analog") {
    const d = lay.dial;
    if (look.plate && !lay.band) {
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(d.x, d.y, d.r + 4, 0, Math.PI * 2);
      ctx.fill();
    }
    drawDial(d, t, look);
    if (lay.date.style === "window") {
      const runs = [[`${t.month}/${t.day}（${t.wd}）`, "ja", 24]];
      const [w, h] = measure(runs);
      const y = Math.floor(d.y + d.r * 0.4);
      roundRect(d.x - w / 2 - 12, y - 8, w + 24, h + 16, 8, "#ffffff");
      roundRect(d.x - w / 2 - 12, y - 8, w + 24, h + 16, 8, d.color, true);
      text(runs, d.x, y, "c", d.color, {});
    }
  } else if (lay.kind === "digital") {
    const d = lay.hour;
    const g = hourGeom(d);
    partPlate(g.box);
    const digits = t.hour >= 10 ? [Math.floor(t.hour / 10), t.hour % 10] : [null, t.hour];
    digits.forEach((n, i) => {
      if (n === null) return;
      if (look.halo) digit(g.left + i * (g.dw + g.gap), d.y, g.dw, d.h, g.t + 6, n, haloColor(d.color));
      digit(g.left + i * (g.dw + g.gap), d.y, g.dw, d.h, g.t, n, d.color);
    });
    text([["時", "ja", 24 * g.ls]], g.left + g.dw * 2 + g.gap + 12, d.y + d.h - 24 * g.ls, "l", d.color, look);
    const r = lay.ruler;
    partPlate([r.x - 22, r.y - 14, r.w + 44, r.h + 58]);
    if (look.halo) {
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(r.x - 4, r.y - 4, r.w + 8, r.h + 8);
    }
    const x0 = r.x + r.w * t.minute / 60, x1 = r.x + r.w * (t.minute + t.width) / 60;
    ctx.fillStyle = r.color;
    ctx.fillRect(x0 - 2, r.y, x1 - x0 + 4, r.h);
    ctx.fillStyle = r.fill;
    ctx.fillRect(x0 + 1, r.y + 3, x1 - x0 - 2, r.h - 6);
    ctx.fillStyle = r.color;
    for (let k = 0; k <= 60; k += 5) {
      const tx = r.x + r.w * k / 60;
      if (k % 15 === 0) ctx.fillRect(tx - 2, r.y, 4, r.h);
      else {
        const th = r.h * 0.45;
        ctx.fillRect(tx - 1, r.y + r.h - th, 2, th);
      }
    }
    ctx.fillRect(r.x, r.y + r.h - 3, r.w, 3);
    for (const k of [0, 15, 30, 45, 60]) text([[String(k), "num", 24]], r.x + r.w * k / 60, r.y + r.h + 10, "c", r.color, look);
  } else {
    const d = lay.words;
    if (look.plate && !lay.band) roundRect(d.x + 2, d.y + 2, d.w - 4, d.h - 4, 16, "#ffffff");
    let lines = phrase(t.hour, t.minute, t.width);
    if (d.lines === 1) lines = [lines.join("")];
    let size = d.size;
    for (; size > 12; size -= 2) {
      ctx.font = `${size}px ${SANS}`;
      const tw = Math.max(...lines.map((l) => ctx.measureText(l).width));
      const lh = size * 1.2, gap = size / 3;
      if (tw <= d.w - 24 && lh * lines.length + gap * (lines.length - 1) <= d.h - 16) break;
    }
    const lh = size * 1.2, gap = size / 3;
    let ty = d.y + (d.h - (lh * lines.length + gap * (lines.length - 1))) / 2;
    ctx.font = `${size}px ${SANS}`;
    ctx.textBaseline = "middle";
    for (const ln of lines) {
      const tw = ctx.measureText(ln).width;
      const tx = d.align === "l" ? d.x + 12 : d.align === "r" ? d.x + d.w - 12 - tw : d.x + (d.w - tw) / 2;
      if (look.halo) {
        ctx.lineJoin = "round";
        ctx.lineWidth = Math.max(4, size / 12);
        ctx.strokeStyle = haloColor(d.color);
        ctx.strokeText(ln, tx, ty + lh / 2);
      }
      ctx.fillStyle = d.color;
      ctx.fillText(ln, tx, ty + lh / 2);
      ty += lh + gap;
    }
  }
  // 日付
  if (f.dateBox) {
    const d = lay.date;
    if (look.plate && !lay.band) plate(...f.dateBox);
    let y = d.y;
    for (const runs of dateRuns(d, t)) {
      const [, h] = measure(runs);
      text(runs, d.x, y, d.align, d.color, look);
      y += h + 10;
    }
  }
  // 天気（日付のそば）
  if (f.wxRows.length) {
    const b = lay.band;
    const inside = b && f.wxRows.every((r) => b.x <= r.left && r.left + r.w <= b.x + b.w && b.y <= r.y && r.y + r.h <= b.y + b.h);
    if (look.plate && !inside) {
      const box = f.boxes.find((x) => x.name === "weather").box;
      plate(...box);
    }
    for (const r of f.wxRows) text(r.runs, r.x, r.y, r.align, lay.weather.color, look);
  }
  // 電池の行（と電池の上の天気）
  for (const r of f.noteRows) {
    if (look.plate) plate(r.left, r.y, r.w, r.h, 6);
    text(r.runs, r.left, r.y, "l", r.wx ? lay.weather.color : lay.battery.color, look);
  }
  view.frame = f;
  // 選んでいる部品の枠
  const sel = f.boxes.find((b) => b.name === st.sel);
  if (sel) {
    const [x, y, w, h] = sel.box;
    ctx.save();
    ctx.setLineDash([8, 6]);
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#3563e9";
    ctx.strokeRect(x, y, w, h);
    ctx.restore();
    if (sel.resize) {
      const [hx, hy] = handleOf(sel, lay);
      ctx.fillStyle = "#3563e9";
      ctx.fillRect(hx - 9, hy - 9, 18, 18);
    }
  }
}

/** 大きさを変えるつまみの場所。 */
function handleOf(b, lay) {
  if (b.name === "dial") return [lay.dial.x + lay.dial.r * 0.7071, lay.dial.y + lay.dial.r * 0.7071];
  if (b.name === "ruler") return [lay.ruler.x + lay.ruler.w, lay.ruler.y + lay.ruler.h];
  const [x, y, w, h] = b.box;
  return [x + w, y + h];
}

// ---------------------------------------------------------------- ドラッグ

// 部品ごとの「動かす」キー（x, y の組）
const ANCHOR = { band: ["x", "y"], dial: ["x", "y"], hour: ["x", "y"], ruler: ["x", "y"], words: ["x", "y"], date: ["x", "y"], weather: ["x", "y"], battery: ["x", "bottom"] };
let drag = null;

function canvasPoint(e) {
  const r = view.getBoundingClientRect();
  return [(e.clientX - r.left) * view.width / r.width, (e.clientY - r.top) * view.height / r.height];
}

function hit(px, py) {
  const f = view.frame;
  const raw = curLay();
  if (!f || !raw) return null;
  const lay = normalize(raw);
  const sel = f.boxes.find((b) => b.name === st.sel);
  const tol = 14 * view.width / view.getBoundingClientRect().width;
  if (sel?.resize) {
    const [hx, hy] = handleOf(sel, lay);
    if (Math.abs(px - hx) <= tol && Math.abs(py - hy) <= tol) return { name: sel.name, resize: true };
  }
  // 小さいもの（後に足したもの）を先に
  for (const b of [...f.boxes].reverse()) {
    const [x, y, w, h] = b.box;
    if (px >= x - 4 && px <= x + w + 4 && py >= y - 4 && py <= y + h + 4) return { name: b.name, resize: false };
  }
  return null;
}

view.addEventListener("pointerdown", (e) => {
  const [px, py] = canvasPoint(e);
  const h = hit(px, py);
  if (!h) {
    if (st.sel) {
      st.sel = null;
      buildParts();
      render();
    }
    return;
  }
  const raw = curLay();
  if (st.sel !== h.name) {
    st.sel = h.name;
    buildParts();
  }
  const part = raw[h.name];
  if (h.name === "weather" && !("x" in part || "y" in part)) {
    render();
    flashNote("天気は日付のそば（下・上）か電池の上に出す決まりです。動かすには「天気」の「場所」を「位置を決める」にします。");
    return;
  }
  view.setPointerCapture(e.pointerId);
  drag = { name: h.name, resize: h.resize, px, py, start: structuredClone(part) };
  render();
  view.focus({ preventScroll: true });
});

view.addEventListener("pointermove", (e) => {
  const [px, py] = canvasPoint(e);
  $("pos").textContent = `（${Math.round(px)}, ${Math.round(py)}）`;
  if (!drag) {
    const h = hit(px, py);
    view.className = h ? (h.resize ? "resize" : "move") : "";
    return;
  }
  const raw = curLay();
  const p = raw[drag.name];
  const dx = Math.round(px - drag.px), dy = Math.round(py - drag.py);
  const s = drag.start;
  if (drag.resize) {
    if (drag.name === "dial") p.r = Math.max(20, Math.round(Math.hypot(px - s.x, py - s.y)));
    else if (drag.name === "hour") p.h = Math.max(20, s.h + dy);
    else {
      p.w = Math.max(drag.name === "ruler" ? 60 : drag.name === "words" ? 40 : 1, s.w + dx);
      p.h = Math.max(drag.name === "ruler" ? 8 : drag.name === "words" ? 24 : 1, s.h + dy);
    }
  } else {
    const [kx, ky] = ANCHOR[drag.name];
    p[kx] = s[kx] + dx;
    p[ky] = s[ky] + dy;
  }
  changed(false);
});

const endDrag = () => {
  if (drag) {
    drag = null;
    changed(true);
  }
};
view.addEventListener("pointerup", endDrag);
view.addEventListener("pointercancel", endDrag);

view.addEventListener("keydown", (e) => {
  const raw = curLay();
  if (!raw || !st.sel || !raw[st.sel]) return;
  const step = e.shiftKey ? 10 : 1;
  const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
  if (!d) return;
  e.preventDefault();
  if (st.sel === "weather" && !("x" in raw.weather || "y" in raw.weather)) return;
  const [kx, ky] = ANCHOR[st.sel];
  const p = raw[st.sel];
  if (typeof p[kx] !== "number" || typeof p[ky] !== "number") return;
  p[kx] += d[0];
  p[ky] += d[1];
  changed(true);
});

let noteTimer = 0;
function flashNote(msg) {
  const el = $("pos");
  el.textContent = msg;
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => (el.textContent = ""), 6000);
}

// ---------------------------------------------------------------- 部品の入力欄

const ALIGN_OPTS = [["left", "左"], ["center", "真ん中"], ["right", "右"]];
// [キー, 名前, 種類, 選択肢など]
const FIELDS = {
  band: [["x", "x", "num"], ["y", "y", "num"], ["w", "幅", "num"], ["h", "高さ", "num"], ["color", "色", "color", "#FFFFFF"], ["line", "縁の線", "color", "#000000"]],
  dial: [["x", "中心 x", "num"], ["y", "中心 y", "num"], ["r", "半径", "num"],
    ["numerals", "数字", "sel", [["all", "すべて"], ["quarter", "12・3・6・9"], ["none", "出さない"]]],
    ["color", "線と針", "color", "#000000"], ["fan", "分の帯", "color", "#AAAAAA"]],
  hour: [["x", "x", "num"], ["y", "上の端", "num"], ["h", "高さ", "num"], ["align", "寄せ", "sel", ALIGN_OPTS], ["color", "色", "color", "#000000"]],
  ruler: [["x", "x", "num"], ["y", "y", "num"], ["w", "幅", "num"], ["h", "高さ", "num"], ["color", "色", "color", "#000000"], ["fill", "今の範囲", "color", "#AAAAAA"]],
  words: [["x", "x", "num"], ["y", "y", "num"], ["w", "幅", "num"], ["h", "高さ", "num"], ["align", "寄せ", "sel", ALIGN_OPTS],
    ["size", "字の高さ（上限）", "num"], ["lines", "行", "sel", [[2, "2 行"], [1, "1 行につなげる"]]], ["color", "色", "color", "#000000"]],
  date: [["style", "書き方", "sel", [["2lines", "2 行（数字を大きく）"], ["1line", "1 行"], ["window", "文字盤の小窓"], ["none", "出さない"]]],
    ["x", "x", "num"], ["y", "上の端", "num"], ["align", "寄せ", "sel", ALIGN_OPTS], ["size", "字の高さ", "sel", null], ["color", "色", "color", "#000000"]],
  weather: [["at", "場所", "sel", [["below", "日付の下"], ["above", "日付の上"], ["notes", "電池の行の上"], ["xy", "位置を決める"], ["none", "出さない"]]],
    ["x", "x", "num"], ["y", "上の端", "num"], ["align", "寄せ", "sel", ALIGN_OPTS], ["lines", "行", "sel", [[1, "1 行"], [2, "記号と数字で 2 行"]]],
    ["size", "字の高さ", "sel", [[24, "24"], [48, "48"], [72, "72"]]], ["color", "色", "color", "#000000"]],
  battery: [["x", "x", "num"], ["bottom", "下の端", "num"], ["align", "寄せ", "sel", ALIGN_OPTS], ["size", "字の高さ", "sel", [[24, "24"], [48, "48"], [72, "72"]]],
    ["max_size", "減ると大きく（上限）", "sel", [[24, "24（大きくしない）"], [48, "48"], [72, "72"]]], ["short", "「充電してください」を付けない", "check"],
    ["color", "色", "color", "#000000"]],
};

function partsFor(raw) {
  const k = kindOf(raw) || "analog";
  return [...(k === "analog" ? ["dial"] : k === "digital" ? ["hour", "ruler"] : ["words"]), "date", "weather", "battery", "band"];
}

function visibleFields(key, part, raw) {
  let list = FIELDS[key];
  if (key === "date") {
    const s = part.style ?? "none";
    if (s !== "2lines" && s !== "1line") list = list.filter((f) => ["style", "color"].includes(f[0]));
    if (kindOf(raw) !== "analog") list = list.map((f) => (f[0] === "style" ? [f[0], f[1], f[2], f[3].filter((o) => o[0] !== "window")] : f));
  }
  if (key === "weather") {
    const xy = "x" in part || "y" in part;
    if (!xy) list = list.filter((f) => !["x", "y", "align", "lines"].includes(f[0]));
  }
  return list;
}

function dateSizeOpts(part) {
  return part.style === "2lines" ? [24, 40, 56, 72].map((v) => [v, String(v)]) : [24, 48, 72].map((v) => [v, String(v)]);
}

function fieldValue(key, part, f) {
  if (key === "weather" && f[0] === "at") return "x" in part || "y" in part ? "xy" : part.at ?? "notes";
  if (key === "date" && f[0] === "style") return part.style ?? "none";
  return part[f[0]];
}

function buildParts() {
  const box = $("parts");
  box.textContent = "";
  const raw = curLay();
  if (!raw) return;
  for (const key of partsFor(raw)) {
    const det = document.createElement("details");
    det.dataset.part = key;
    if (key === st.sel) det.open = true, det.classList.add("sel");
    const sum = document.createElement("summary");
    sum.textContent = PART_NAMES[key];
    det.append(sum);
    const body = document.createElement("div");
    body.className = "body";
    if (key === "band") {
      const lab = document.createElement("label");
      lab.className = "check";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = raw.band != null;
      cb.addEventListener("change", () => {
        if (cb.checked) raw.band = defaultPart("band", raw);
        else delete raw.band;
        st.sel = cb.checked ? "band" : null;
        buildParts();
        changed(true);
      });
      lab.append(cb, " 帯を敷く（背景に白い板を敷く）");
      body.append(lab);
    }
    if (key !== "band" || raw.band != null) {
      const part = raw[key] && typeof raw[key] === "object" ? raw[key] : {};
      const form = document.createElement("div");
      form.className = "form";
      form.style.marginTop = "8px";
      for (const f of visibleFields(key, part, raw)) form.append(...fieldRow(key, f, raw));
      body.append(form);
    }
    det.append(body);
    det.addEventListener("toggle", () => {
      if (det.open && st.sel !== key) {
        st.sel = key;
        for (const o of box.querySelectorAll("details")) o.classList.toggle("sel", o === det);
        render();
      }
    });
    box.append(det);
  }
}

function fieldRow(key, f, raw) {
  const [k, label, type] = f;
  const lab = document.createElement("div");
  lab.className = "label";
  lab.textContent = label;
  const ctrl = document.createElement("div");
  ctrl.className = "ctrl";
  const part = () => {
    if (!raw[key] || typeof raw[key] !== "object") raw[key] = {};
    return raw[key];
  };
  const cur = fieldValue(key, raw[key] || {}, f);
  if (type === "num") {
    const inp = document.createElement("input");
    inp.type = "number";
    inp.step = 1;
    inp.value = cur ?? "";
    inp.dataset.k = `${key}.${k}`;
    inp.addEventListener("input", () => {
      if (inp.value === "") delete part()[k];
      else part()[k] = Math.round(+inp.value);
      changed(false);
    });
    inp.addEventListener("change", () => changed(true));
    ctrl.append(inp);
  } else if (type === "sel") {
    const sel = document.createElement("select");
    let opts = f[3] || dateSizeOpts(raw[key] || {});
    if (cur != null && !opts.some((o) => String(o[0]) === String(cur))) opts = [...opts, [cur, String(cur)]];
    for (const [v, t] of opts) {
      const o = document.createElement("option");
      o.value = String(v);
      o.textContent = t;
      sel.append(o);
    }
    if (cur == null) sel.value = "";
    else sel.value = String(cur);
    sel.addEventListener("change", () => {
      const v = typeof opts[0][0] === "number" ? +sel.value : sel.value;
      const p = part();
      if (key === "weather" && k === "at") {
        if (v === "xy") {
          const f0 = view.frame?.boxes.find((b) => b.name === "weather");
          const H = screenOf(!!raw.land)[1];
          delete p.at;
          Object.assign(p, { x: f0 ? Math.round(f0.box[0]) : 20, y: f0 ? Math.round(f0.box[1]) : Math.round(H / 2), align: "left", lines: 1 });
        } else {
          for (const x of ["x", "y", "align", "lines"]) delete p[x];
          p.at = v;
        }
        reorder(p, ["at", "x", "y", "align", "lines", "size", "color"]);
        buildParts();
      } else if (key === "date" && k === "style") {
        p.style = v;
        if (v === "2lines" || v === "1line") {
          const [W, H] = screenOf(!!raw.land);
          if (typeof p.x !== "number") Object.assign(p, { x: Math.round(W / 2), y: Math.round(H * 0.66), align: "center" });
          const ok = v === "2lines" ? [24, 40, 56, 72] : [24, 48, 72];
          if (!ok.includes(p.size)) p.size = v === "2lines" ? 72 : 24;
        } else for (const x of ["x", "y", "align", "size"]) delete p[x];
        reorder(p, ["style", "x", "y", "align", "size", "color"]);
        // 日付を出さないなら、日付のそばの天気は出せない
        if (v !== "2lines" && v !== "1line" && raw.weather && ["below", "above"].includes(raw.weather.at)) raw.weather.at = "notes";
        buildParts();
      } else p[k] = v;
      changed(true);
    });
    ctrl.append(sel);
  } else if (type === "check") {
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!cur;
    cb.addEventListener("change", () => {
      part()[k] = cb.checked;
      changed(true);
    });
    ctrl.append(cb);
  } else if (type === "color") {
    const wrap = document.createElement("span");
    wrap.className = "colorbox";
    const pick = document.createElement("input");
    pick.type = "color";
    const txt = document.createElement("input");
    txt.type = "text";
    txt.spellcheck = false;
    const show = (v) => {
      txt.value = v ?? "";
      const s = String(v ?? f[3]).trim().toLowerCase();
      pick.value = COLORS[s] || (/^#[0-9a-f]{6}$/.test(s) ? s : f[3].toLowerCase());
    };
    show(cur);
    txt.placeholder = f[3];
    pick.addEventListener("input", () => {
      part()[k] = pick.value.toUpperCase();
      txt.value = part()[k];
      changed(false);
    });
    pick.addEventListener("change", () => changed(true));
    txt.addEventListener("change", () => {
      if (txt.value.trim() === "") delete part()[k];
      else part()[k] = txt.value.trim();
      show(part()[k]);
      changed(true);
    });
    wrap.append(pick, txt);
    ctrl.append(wrap);
  }
  return [lab, ctrl];
}

function reorder(obj, keys) {
  const copy = { ...obj };
  for (const k of Object.keys(obj)) delete obj[k];
  for (const k of keys) if (k in copy) obj[k] = copy[k];
  for (const [k, v] of Object.entries(copy)) if (!(k in obj)) obj[k] = v;
}

/** ドラッグ中に入力欄の数だけを合わせる（作り直すと入力中の欄が消えるので）。 */
function syncFields() {
  const raw = curLay();
  if (!raw) return;
  for (const inp of $("parts").querySelectorAll("input[data-k]")) {
    if (inp === document.activeElement) continue;
    const [key, k] = inp.dataset.k.split(".");
    inp.value = raw[key]?.[k] ?? "";
  }
}

// ---------------------------------------------------------------- 一覧と全体

function kindLabel(d) {
  return { analog: "アナログ", digital: "デジタル", words: "言葉" }[kindOf(d)] || "?";
}

function buildList() {
  const list = $("layoutList");
  list.textContent = "";
  st.layouts.forEach((d, i) => {
    const o = document.createElement("option");
    o.value = i;
    const bad = problems(i).some((p) => p[0] === "err");
    o.textContent = `${bad ? "⚠ " : ""}${kindLabel(d)}・${d.name || d.id || "(名前なし)"}${d.land && !String(d.name || "").includes("横") ? "（横）" : ""}  [${d.id ?? ""}]`;
    list.append(o);
  });
  list.value = st.cur >= 0 ? String(st.cur) : "";
  const has = !!curLay();
  $("editCard").hidden = !has;
  for (const id of ["dupBtn", "upBtn", "downBtn", "delBtn"]) $(id).disabled = !has;
  $("upBtn").disabled = st.cur <= 0;
  $("downBtn").disabled = !has || st.cur >= st.layouts.length - 1;
  $("dlBtn").disabled = st.layouts.length === 0;
  $("copyBtn").disabled = st.layouts.length === 0;
}

function buildHead() {
  const raw = curLay();
  if (!raw) return;
  $("fId").value = raw.id ?? "";
  $("fName").value = raw.name ?? "";
  $("fKind").value = kindOf(raw) || "analog";
  $("fLand").checked = !!raw.land;
}

function showProblems() {
  const ul = $("problems");
  ul.textContent = "";
  if (st.cur < 0) return;
  const ps = problems(st.cur);
  for (const [k, msg] of ps) {
    const li = document.createElement("li");
    li.className = k;
    li.textContent = msg;
    ul.append(li);
  }
  $("okLine").hidden = ps.some((p) => p[0] === "err");
  const bad = st.layouts.filter((d, i) => problems(i).some((p) => p[0] === "err")).length;
  $("outNote").textContent = st.layouts.length
    ? `${st.layouts.length} 個の配置${bad ? `（うち ${bad} 個は端末で読めません。⚠ の付いたものを直してください）` : ""}`
    : "配置がありません。";
}

/** 中身が変わった。full なら一覧とファイルの保存も。 */
function changed(full) {
  render();
  syncFields();
  showProblems();
  if (full) {
    buildList();
    save();
  }
  if (ON_DEVICE) {
    const dirty = devSaved !== null && dumps() !== devSaved;
    $("saveDevBtn").textContent = dirty ? "端末に保存（まだ保存していません）" : "端末に保存";
  }
}

function selectLayout(i) {
  st.cur = i;
  st.sel = null;
  buildList();
  buildHead();
  buildParts();
  changed(true);
}

function loadText(textIn, where) {
  let raw;
  try {
    raw = JSON.parse(textIn);
  } catch (e) {
    alertNote(`${where}が JSON として読めません（${e.message}）`);
    return;
  }
  if (!raw || !Array.isArray(raw.layouts)) {
    alertNote(`${where}が {"layouts": [...]} の形ではありません`);
    return;
  }
  st.layouts = raw.layouts.filter((d) => d && typeof d === "object" && !Array.isArray(d));
  if (!ON_DEVICE) guessScreen();
  $("fileNote").textContent = `${where}から ${st.layouts.length} 個の配置を読み込みました。`;
  selectLayout(st.layouts.length ? 0 : -1);
}

function alertNote(msg) {
  $("fileNote").textContent = msg;
  $("fileNote").style.color = "var(--err)";
  setTimeout(() => ($("fileNote").style.color = ""), 6000);
}

/** 読み込んだ配置が今の画面に入らなさそうなら、入る画面に切り替える（Kindle のファイルを読んだときなど）。 */
function guessScreen() {
  let maxX = 0;
  for (const d of st.layouts) {
    if (d.land) continue;
    for (const v of Object.values(d)) {
      if (v && typeof v === "object") {
        const r = (v.x ?? 0) + (v.w ?? 0);
        if (typeof r === "number") maxX = Math.max(maxX, r);
      }
    }
  }
  if (st.screen[0] === 540 && maxX > 560) setScreen([720, 960]);
}

function setScreen(s) {
  st.screen = s;
  const key = s.join("x");
  const radio = document.querySelector(`input[name=dev][value="${key}"]`) || document.querySelector("input[name=dev][value=custom]");
  radio.checked = true;
  $("customBox").hidden = radio.value !== "custom";
  if (radio.value === "custom") [$("cw").value, $("ch").value] = s;
}

// ---------------------------------------------------------------- つなぐ

for (const r of document.querySelectorAll("input[name=dev]")) {
  r.addEventListener("change", () => {
    $("customBox").hidden = r.value !== "custom";
    st.screen = r.value === "custom" ? [+$("cw").value || 540, +$("ch").value || 960] : r.value.split("x").map(Number);
    changed(true);
  });
}
for (const id of ["cw", "ch"]) {
  $(id).addEventListener("change", () => {
    st.screen = [Math.max(100, +$("cw").value || 540), Math.max(100, +$("ch").value || 960)];
    changed(true);
  });
}

$("openBtn").addEventListener("click", () => $("openFile").click());
$("openFile").addEventListener("change", async () => {
  const f = $("openFile").files[0];
  if (f) loadText(await f.text(), f.name);
  $("openFile").value = "";
});
$("pasteBtn").addEventListener("click", () => loadText($("paste").value, "貼り付けたもの"));
$("builtinBtn").addEventListener("click", async () => {
  if (st.layouts.length && !confirm("今の配置を消して、内蔵の配置にしますか？")) return;
  try {
    const { layouts, note } = await loadBuiltin();
    st.layouts = layouts;
    $("fileNote").textContent = `内蔵の配置（${layouts.length} 個）にしました。${note}`;
    selectLayout(0);
  } catch (e) {
    alertNote(e.message);
  }
});
$("clearBtn").addEventListener("click", () => {
  if (st.layouts.length && !confirm("配置をすべて消しますか？")) return;
  st.layouts = [];
  $("fileNote").textContent = "";
  selectLayout(-1);
});

$("bgBtn").addEventListener("click", () => $("bgFile").click());
$("bgFile").addEventListener("change", async () => {
  const f = $("bgFile").files[0];
  $("bgFile").value = "";
  if (f) await setBackground(f, f.name);
});
$("bgClear").addEventListener("click", () => {
  bg = null;
  $("bgInfo").textContent = "";
  $("bgClear").hidden = true;
  render();
});
for (const el of document.querySelectorAll("input[name=bgfit]")) el.addEventListener("change", render);
for (const id of ["sTime", "sWidth", "sBat", "sWx", "sPlate"]) $(id).addEventListener("change", () => changed(false));

$("layoutList").addEventListener("change", () => selectLayout(+$("layoutList").value));
$("addBtn").addEventListener("click", () => {
  st.layouts.push(newLayout($("newKind").value, $("newLand").checked));
  selectLayout(st.layouts.length - 1);
});
$("dupBtn").addEventListener("click", () => {
  const d = structuredClone(curLay());
  d.id = uniqueId(`${d.id || "copy"}_2`.replace(/_2_2$/, "_3"));
  d.name = `${d.name || ""}（複製）`;
  st.layouts.splice(st.cur + 1, 0, d);
  selectLayout(st.cur + 1);
});
$("delBtn").addEventListener("click", () => {
  const d = curLay();
  if (!confirm(`「${d.name || d.id}」を消しますか？`)) return;
  st.layouts.splice(st.cur, 1);
  selectLayout(Math.min(st.cur, st.layouts.length - 1));
});
const move = (k) => {
  const i = st.cur, j = i + k;
  if (j < 0 || j >= st.layouts.length) return;
  [st.layouts[i], st.layouts[j]] = [st.layouts[j], st.layouts[i]];
  selectLayout(j);
};
$("upBtn").addEventListener("click", () => move(-1));
$("downBtn").addEventListener("click", () => move(1));

$("fId").addEventListener("input", () => {
  curLay().id = $("fId").value.trim();
  changed(false);
});
$("fName").addEventListener("input", () => {
  curLay().name = $("fName").value;
  changed(false);
});
for (const id of ["fId", "fName"]) $(id).addEventListener("change", () => changed(true));
$("fKind").addEventListener("change", () => {
  const raw = curLay();
  const k = $("fKind").value;
  raw.kind = k;
  for (const key of k === "analog" ? ["dial"] : k === "digital" ? ["hour", "ruler"] : ["words"]) if (!raw[key]) raw[key] = defaultPart(key, raw);
  for (const key of ["dial", "hour", "ruler", "words"]) if (!partsFor(raw).includes(key)) delete raw[key];
  if (k !== "analog" && raw.date?.style === "window") raw.date = { style: "none", color: raw.date.color ?? "#000000" };
  reorder(raw, ["id", "kind", "name", "land"]);
  st.sel = null;
  buildParts();
  changed(true);
});
$("fLand").addEventListener("change", () => {
  const raw = curLay();
  if ($("fLand").checked) raw.land = true;
  else delete raw.land;
  reorder(raw, ["id", "kind", "name", "land"]);
  changed(true);
});

$("dlBtn").addEventListener("click", () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([dumps()], { type: "application/json" }));
  a.download = "clock_layouts.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
$("copyBtn").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(dumps());
    $("outNote").textContent = "コピーしました。";
  } catch (e) {
    $("outNote").textContent = "コピーできませんでした（ダウンロードを使ってください）";
  }
});

// ---------------------------------------------------------------- 端末のファイルサーバーから

const hashOf = (path) => "#" + path.split("/").map(encodeURIComponent).join("/");

async function initDevice() {
  const dir = DEV_PATH.replace(/\/[^/]*$/, "") || "/";
  document.querySelector(".brand").href = "/";
  const nav = document.querySelector(".site-nav");
  nav.textContent = "";
  const back = document.createElement("a");
  back.href = "/" + hashOf(dir);
  back.textContent = "← ファイルの一覧";
  nav.append(back);
  $("saveDevBtn").hidden = false;
  $("dlBtn").classList.add("sub");
  try {
    const info = await (await fetch("/api/info")).json();
    setScreen(info.device === "kindle" ? [720, 960] : [540, 960]);
  } catch (e) {
    /* 古いファイルサーバー。画面の大きさは選んでもらう */
  }
  const r = await fetch("/dl?path=" + encodeURIComponent(DEV_PATH));
  if (r.ok) loadText(await r.text(), `端末の ${DEV_PATH} `);
  else {
    try {
      const { layouts } = await loadBuiltin();
      st.layouts = layouts;
      $("fileNote").textContent = `端末に ${DEV_PATH} が無いので、内蔵の配置から始めます。`;
    } catch (e) {
      alertNote(e.message);
    }
    selectLayout(st.layouts.length ? 0 : -1);
  }
  devSaved = r.ok ? dumps() : "";
  changed(false);
  // 背景の候補（端末の /clock）
  try {
    const j = await (await fetch("/api/list?path=/clock")).json();
    const imgs = (j.items || []).filter((it) => !it.dir && /\.(jpe?g|png|bmp)$/i.test(it.name));
    for (const it of imgs) {
      const o = document.createElement("option");
      o.value = "/clock/" + it.name;
      o.textContent = it.name;
      $("bgDev").append(o);
    }
    $("bgDev").hidden = !imgs.length;
  } catch (e) {
    /* /clock が無い */
  }
}

async function setBackground(blob, name) {
  try {
    bg = await createImageBitmap(blob);
  } catch (e) {
    $("bgInfo").textContent = "この画像は読めません";
    return;
  }
  const raw = curLay();
  const [W, H] = screenOf(!!raw?.land);
  $("bgInfo").textContent = `${name}（${bg.width}×${bg.height}${bg.width === W && bg.height === H ? "" : `。画面は ${W}×${H}`}）`;
  $("bgClear").hidden = false;
  render();
}

$("bgDev").addEventListener("change", async () => {
  const p = $("bgDev").value;
  if (!p) return;
  const r = await fetch("/dl?inline=1&path=" + encodeURIComponent(p));
  if (r.ok) await setBackground(await r.blob(), p);
  else $("bgInfo").textContent = "画像を取り出せません";
});

$("saveDevBtn").addEventListener("click", async () => {
  const bad = st.layouts.filter((d, i) => problems(i).some((p) => p[0] === "err")).length;
  if (bad && !confirm(`端末で読めない配置が ${bad} 個あります（⚠ の付いたもの）。このまま保存しますか？`)) return;
  const body = dumps();
  $("saveDevBtn").disabled = true;
  let msg;
  try {
    const r = await fetch(`/api/upload?mkdirs=1&path=${encodeURIComponent(DEV_PATH)}`, { method: "PUT", body });
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.status);
    devSaved = body;
    msg = `端末の ${DEV_PATH} に保存しました。次に時計を描くときから使われます。`;
  } catch (e) {
    msg = `保存できませんでした（${e.message}）`;
  }
  $("saveDevBtn").disabled = false;
  changed(false);
  $("outNote").textContent = msg;
});

window.addEventListener("beforeunload", (e) => {
  if (ON_DEVICE && devSaved !== null && dumps() !== devSaved) e.preventDefault();
});

// ---------------------------------------------------------------- はじめ

if (ON_DEVICE) {
  selectLayout(-1);
  initDevice();
} else {
  restore();
  setScreen(st.screen);
  if (!st.layouts.length) st.cur = -1;
  selectLayout(st.cur);
}
if (document.fonts) document.fonts.ready.then(() => render());
