// m5-inbox: ブラウザから特定の M5 端末へファイルを送るための「受け取り箱」
//
// 端末ごとに箱があり、ブラウザ（Pages の送信ページ）がファイルを入れ、端末が取りに来て消す。
// 保存先は Workers KV（1 ファイル 25 MiB まで）。受け取られなかったファイルも TTL_DAYS 日で消える。
//
// 鍵は 2 つ:
//   端末 ID（id）  … 送る側の鍵。知っている人はその端末へ送れる・箱の一覧を見られる・取り消せる。
//                    端末の画面（QR コードと文字）に出る。手で打てるよう、Crockford の base32
//                    （0-9 と I・L・O・U を除く英大文字）の乱数 11 文字 + チェック文字 1 文字（Luhn mod 32）。
//                    乱数は 55 ビット。総当たりは、IP ごとの回数制限（RATE_LIMIT）で現実的でなくする。
//                    チェック文字は打ち間違いを見つけるためのもの（守りにはならない）。
//   受け取り鍵（key）… 端末だけが持つ。ファイルの中身を取り出すのに要る。KV には SHA-256 だけを置く。
//   管理者の鍵（secret の ADMIN_TOKEN）… 端末の取り込み先（dest）の外、microSD のどこへでも置ける
//                    ファイル（root=1）を入れるのに要る。端末 ID は画面に出る「送る側の鍵」なので、それだけで
//                    /apps（プログラム）や /config（設定）を書き換えられないようにするため。
//                    設定していなければ root=1 は使えない。n8n のワークフローなど、決まった所だけに持たせる。
//
// API（CORS はどこからでも可。クッキーは使わない）:
//   POST   /api/devices                     {"id", "key", "name", "dest"} 端末を登録する（同じ id と key なら名前・取り込み先の更新）
//                                           送信ページで名前を変えてあって、端末がまだ覚えていないときは、送ってきた name ではなく
//                                           変えた名前のままにして {"rename": 新しい名前} を返す（端末はそれを設定に書く）
//   GET    /api/devices/<id>                {"name", "dest"[, "renaming": true]} 端末の名前と取り込み先（送信ページの表示用）
//                                           renaming は、変えた名前を端末がまだ覚えていない（受け取り箱を起動していない）とき
//   PUT    /api/devices/<id>                {"name"} 送信ページから端末の名前を変える（端末 ID だけで変えられる）。
//                                           すぐに送信ページの名前になり、端末は次に受け取り箱を起動したときに覚える
//   GET    /api/devices/<id>/files          {"files": [{fid, name, dir, size, t, h}]} 箱の中身（h は中身の SHA-256）
//   PUT    /api/devices/<id>/files?name=&dir=[&z=1&h=&size=][&root=1]
//                                           本文をそのままファイルにする → {"fid", "name", "dir", "size", "t", "h", "replaced"}
//                                           root=1 なら dir は取り込み先ではなく microSD の頭から（"apps/picross" など）。
//                                           Authorization: Bearer <ADMIN_TOKEN> が要る。一覧では root: 1 が付く。
//                                           端末が持っているもの（have）との照らし合わせはしない
//                                           z=1 なら本文は送る側で生の deflate に圧縮したもの。h と size は圧縮する前の
//                                           SHA-256 と大きさ（Worker は確かめない。端末が戻したあとに確かめる）
//                                           同じフォルダ・同じ名前でまだ受け取られていないものは消す（あとから送ったものだけ残す）
//                                           端末が同じもの（名前と SHA-256 が同じ）を持っているとき（下の have）は、
//                                           入れずに {"skipped": "device", …}。同じものが箱にあるときは {"skipped": "pending", …}
//   GET    /api/devices/<id>/files/<fid>    中身（Authorization: Bearer <key> が要る。圧縮して置いたものは戻して返す）
//   POST   /api/devices/<id>/fetch          {"fids": [...], "inflate": true} 欲しいものをまとめて tar で返す（鍵が要る）
//                                           下の「まとめて受け取る」を参照
//   POST   /api/devices/<id>/received       {"fids": [...]} 受け取ったものをまとめて消す（鍵が要る）
//   DELETE /api/devices/<id>/files/<fid>    消す（送った人の取り消し・端末の受け取り済み）
//   GET    /api/devices/<id>/have           {"files": {"フォルダ/名前": SHA-256, …}, "t"} 端末が持っているファイル
//   PUT    /api/devices/<id>/have           {"files": {…}} 端末が知らせる（Authorization: Bearer <key> が要る）
//                                           分けた本（.m5b と .m5b1, .m5b2, …）だけ。送る側は、同じものを送らずに済む
//   GET    /api/runs[/<run ID>/<パス>]      Actions の run が組み立てたサイトの中継（ファイル（USB）ページのアプリ同期用）。
//                                           受け取り箱とは別のもの。src/runs.js を参照
//
// KV のキー:
//   dev:<id>          {"k": sha256(key), "name", "d": 取り込み先（"books" など。先頭の / なし）, "t",
//                      "pn": 送信ページで変えて、端末がまだ覚えていない名前（覚えたら消す）}
//   f:<id>:<fid>      ファイルの中身。メタデータに {n: 名前, d: フォルダ, s: 大きさ, t: 時刻, h: SHA-256,
//                     z: 1（圧縮して置いた）, c: 置いた大きさ（圧縮したもの）, r: 1（microSD の頭から。root=1）}。
//                     s と h は圧縮する前のもの
//   have:<id>         端末が持っているファイル {"files": {"フォルダ/名前": SHA-256}, "t"}（パスは取り込み先から）
//
// 分けた本の中身（名前が .m5b1, .m5b2, … で終わるもの）は、箱の件数（MAX_FILES）に数えない
// （連載中の小説を初めて送ると、数十個になるため）。
//
// まとめて受け取る（fetch）:
//   端末は一覧（h）と手元のファイルを照らし合わせ、欲しい fid だけを取り込みたい順に送る。Worker はそれを
//   1 本の tar（POSIX の pax 形式）にして、KV から 1 つずつ流す（Worker もファイルをまるごとはメモリに置かない）。
//   大きさは先に全部分かるので、Content-Length の決まった本文になる（端末の HTTP/1.0 でも読める）。
//   ファイルごとに pax の拡張ヘッダーを付ける: path（フォルダ/名前）, M5.fid, M5.h（圧縮する前の SHA-256）,
//   M5.size（圧縮する前の大きさ）, M5.z=1（中身は生の deflate のまま。端末が戻す）, M5.root=1（root=1 で入れたもの）。
//   "inflate": false なら（deflate を戻せない端末）、圧縮したものも Worker が戻して入れる。
//   一覧に無い fid（受け取り済み・期限切れ・一覧の遅れ）は入れない。端末は、入っていなかったものを次に回す。
//   遅い回線でも Worker がまとめて圧縮しないで済むよう、圧縮は送る側がファイルごとにしておく（縮まないものはそのまま）。
//
// KV は結果整合なので、入れたファイルが一覧に出るまで・消したファイルが一覧から消えるまで
// 最大 1 分ほどかかることがある。端末側は受け取った fid を覚えておき、二重に取り込まない。

import { handleRuns } from "./runs.js";

const MAX_SIZE = 25 * 1024 * 1024; // KV の値の上限
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"; // Crockford の base32
const ID_RE = /^[0-9A-HJKMNP-TV-Z]{12}$/;
const FID_RE = /^[a-z0-9]{8,40}$/;
const PART_RE = /\.m5b\d+$/i; // 分けた本の中身
const MAX_HAVE = 4000; // 端末が知らせるファイルの数の上限
const MAX_FETCH = 100; // 1 回の fetch で返すファイルの数の上限（KV の読み出しの回数を抑える）
const MAX_ORIG = 1024 * 1024 * 1024; // 圧縮して送るときの、圧縮する前の大きさの上限
const MAX_DEPTH = 4; // フォルダの深さの上限（取り込み先の下）
const MAX_ROOT_DEPTH = 8; // root=1 のときの、microSD の頭からの深さの上限

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, PUT, POST, DELETE, OPTIONS",
  "Access-Control-Allow-Headers": "Authorization, Content-Type",
  "Access-Control-Max-Age": "86400",
};

// Luhn mod 32。右端のチェック文字まで含めて足すと 32 の倍数になる
function luhnOk(id) {
  let sum = 0;
  let factor = 1;
  for (let i = id.length - 1; i >= 0; i--) {
    let add = factor * ALPHABET.indexOf(id[i]);
    factor = factor === 2 ? 1 : 2;
    add = Math.floor(add / 32) + (add % 32);
    sum += add;
  }
  return sum % 32 === 0;
}

function validId(id) {
  return ID_RE.test(id || "") && luhnOk(id);
}

// 総当たりを遅くする。端末 ID を使うリクエストは IP ごとに 1 分 60 回まで（端末の待ち受けは 1 分 3 回）
async function limited(request, env, kind) {
  if (!env.RATE_LIMIT) return false;
  const ip = request.headers.get("CF-Connecting-IP") || "local";
  const { success } = await env.RATE_LIMIT.limit({ key: kind + ":" + ip });
  return !success;
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...CORS },
  });
}

function error(status, message) {
  return json({ error: message }, status);
}

async function sha256(data) {
  if (typeof data === "string") data = new TextEncoder().encode(data);
  const buf = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const relPath = (dir, name) => (dir ? dir + "/" + name : name);

function newFid() {
  // 時刻順に並ぶよう、先頭を時刻（36 進数）にする
  const rand = crypto.getRandomValues(new Uint8Array(6));
  return Date.now().toString(36).padStart(9, "0") + [...rand].map((b) => (b % 36).toString(36)).join("");
}

// ファイル名: パスの区切りや制御文字・FAT で使えない字を外す
function cleanName(name) {
  name = (name || "").split(/[\\/]/).pop();
  name = name.replace(/[\x00-\x1f\x7f:*?"<>|]/g, "_").trim();
  if (!name || name === "." || name === "..") return null;
  return name.slice(0, 120);
}

// フォルダ: microSD の中の相対パス（"books/漫画" など）。".." や先頭の "/" は外す
function cleanDir(dir, depth = MAX_DEPTH) {
  const parts = [];
  for (const p of (dir || "").split(/[\\/]/)) {
    const c = p.replace(/[\x00-\x1f\x7f:*?"<>|]/g, "_").trim();
    if (c && c !== "." && c !== "..") parts.push(c.slice(0, 60));
  }
  return parts.slice(0, depth).join("/");
}

async function getDevice(env, id) {
  if (!validId(id)) return null;
  return env.INBOX.get("dev:" + id, { type: "json" });
}

async function authorized(env, request, dev) {
  const m = (request.headers.get("Authorization") || "").match(/^Bearer\s+(\S+)$/);
  return !!m && (await sha256(m[1])) === dev.k;
}

// 管理者の鍵（ADMIN_TOKEN）。長さで早く抜けないよう、SHA-256 どうしを比べる
async function isAdmin(env, request) {
  if (!env.ADMIN_TOKEN) return false;
  const m = (request.headers.get("Authorization") || "").match(/^Bearer\s+(\S+)$/);
  return !!m && (await sha256(m[1])) === (await sha256(env.ADMIN_TOKEN));
}

async function listFiles(env, id) {
  const files = [];
  let cursor;
  do {
    const r = await env.INBOX.list({ prefix: `f:${id}:`, cursor });
    for (const k of r.keys) {
      const m = k.metadata || {};
      const f = { fid: k.name.slice(id.length + 3), name: m.n, dir: m.d || "", size: m.s, t: m.t, h: m.h };
      if (m.z) Object.assign(f, { z: 1, c: m.c });
      if (m.r) f.root = 1;
      files.push(f);
    }
    cursor = r.list_complete ? null : r.cursor;
  } while (cursor);
  return files;
}

async function register(request, env) {
  let body;
  try {
    body = await request.json();
  } catch {
    return error(400, "JSON で送ってください");
  }
  const { id, key } = body;
  let name = cleanDevName(body.name) || "M5";
  const d = cleanDir(typeof body.dest === "string" ? body.dest : "") || "books";
  if (!validId(id)) return error(400, "id の形が違います");
  if (typeof key !== "string" || key.length < 32 || key.length > 128) return error(400, "key は 32〜128 文字");
  const k = await sha256(key);
  const old = await env.INBOX.get("dev:" + id, { type: "json" });
  if (old && old.k !== k) return error(409, "この id は別の端末が使っています");
  // 送信ページで名前を変えてあれば、端末がその名前を送ってくる（覚えた）までは、変えた名前のままにする
  const pn = old && old.pn && old.pn !== name ? old.pn : null;
  if (pn) name = pn;
  if (!old || old.name !== name || old.d !== d || (old.pn && !pn)) {
    const dev = { k, name, d, t: Date.now() };
    if (pn) dev.pn = pn;
    await env.INBOX.put("dev:" + id, JSON.stringify(dev));
  }
  const res = { id, name, dest: "/" + d };
  if (pn) res.rename = pn;
  return json(res, old ? 200 : 201);
}

// 端末の名前。制御文字を除き、前後の空白を取って 40 文字まで。空なら null
function cleanDevName(name) {
  if (typeof name !== "string") return null;
  name = [...name.replace(/[\x00-\x1f\x7f]/g, "").trim()].slice(0, 40).join("").trim();
  return name || null;
}

// 送信ページから端末の名前を変える
async function rename(request, env, id, dev) {
  let body;
  try {
    body = await request.json();
  } catch {
    return error(400, "JSON で送ってください");
  }
  const name = cleanDevName(body && body.name);
  if (!name) return error(400, "名前を入れてください");
  if (name !== dev.name || dev.pn !== name) {
    await env.INBOX.put("dev:" + id, JSON.stringify({ ...dev, name, pn: name, t: Date.now() }));
  }
  return json({ id, name, dest: "/" + (dev.d || "books"), renaming: true });
}

async function upload(request, env, id, dev, url) {
  const name = cleanName(url.searchParams.get("name"));
  if (!name) return error(400, "name（ファイル名）が要ります");
  // root=1: 取り込み先の外（microSD の頭から）。管理者の鍵が要る
  const root = url.searchParams.get("root") === "1";
  if (root && !(await isAdmin(env, request))) return error(403, "root=1 には管理者の鍵が要ります");
  const dir = cleanDir(url.searchParams.get("dir"), root ? MAX_ROOT_DEPTH : MAX_DEPTH);
  const len = request.headers.get("Content-Length");
  if (len === null || !/^\d+$/.test(len)) return error(411, "Content-Length が要ります");
  const stored = Number(len);
  if (stored > MAX_SIZE) return error(413, "1 ファイル 25 MiB までです（圧縮したあとの大きさ）");
  // z=1: 送る側で生の deflate に圧縮してある。h と size は圧縮する前のもの
  const z = url.searchParams.get("z") === "1";
  let size = stored;
  let h = null;
  if (z) {
    h = url.searchParams.get("h") || "";
    const s = url.searchParams.get("size") || "";
    if (!/^[0-9a-f]{64}$/.test(h)) return error(400, "z=1 のときは h（圧縮する前の SHA-256）が要ります");
    if (!/^\d+$/.test(s) || Number(s) > MAX_ORIG) return error(400, "z=1 のときは size（圧縮する前の大きさ）が要ります");
    size = Number(s);
  }
  const maxFiles = Number(env.MAX_FILES || 50);
  const files = await listFiles(env, id);
  // 同じフォルダ・同じ名前のものは、新しいほうで置き換えるので数に入れない
  const older = files.filter((f) => f.name === name && f.dir === dir && !!f.root === root);
  const isPart = PART_RE.test(name);
  const counted = files.filter((f) => !PART_RE.test(f.name || ""));
  // 分けた本の中身は別に数える（多すぎるときだけ断る）
  if (isPart ? files.length - older.length >= maxFiles * 20 : counted.length - older.length >= maxFiles) {
    return error(429, `箱がいっぱいです（${maxFiles} 件まで）。端末で受け取ってから送ってください`);
  }
  const body = await request.arrayBuffer();
  if (body.byteLength !== stored) return error(400, "本文の長さが Content-Length と違います");
  if (!z) h = await sha256(body);
  // 端末が同じものを持っていれば入れない（箱に残っている、同じ名前の古いものは消す）
  const have = await env.INBOX.get("have:" + id, { type: "json" });
  if (!root && have && have.files && have.files[relPath(dir, name)] === h) {
    await Promise.all(older.map((f) => env.INBOX.delete(`f:${id}:${f.fid}`)));
    return json({ skipped: "device", name, dir, size, h, replaced: older.length });
  }
  // 同じものがもう箱にあれば、それを残す
  const same = older.find((f) => f.h === h);
  if (same) {
    const rest = older.filter((f) => f !== same);
    await Promise.all(rest.map((f) => env.INBOX.delete(`f:${id}:${f.fid}`)));
    return json({ skipped: "pending", fid: same.fid, name, dir, size, t: same.t, h, replaced: rest.length });
  }
  const fid = newFid();
  const t = Date.now();
  const ttl = Math.max(1, Number(env.TTL_DAYS || 3)) * 86400;
  const metadata = z ? { n: name, d: dir, s: size, t, h, z: 1, c: stored } : { n: name, d: dir, s: size, t, h };
  if (root) metadata.r = 1;
  await env.INBOX.put(`f:${id}:${fid}`, body, { expirationTtl: ttl, metadata });
  await Promise.all(older.map((f) => env.INBOX.delete(`f:${id}:${f.fid}`)));
  const res = { fid, name, dir, size, t, h, replaced: older.length };
  if (root) res.root = 1;
  return json(res, 201);
}

// 端末が持っているファイル（分けた本）を覚える。送る側が同じものを送らずに済むように
async function putHave(request, env, id, dev) {
  if (!(await authorized(env, request, dev))) return error(403, "受け取り鍵が違います");
  let body;
  try {
    body = await request.json();
  } catch {
    return error(400, "JSON で送ってください");
  }
  const files = {};
  let n = 0;
  for (const [path, h] of Object.entries((body && body.files) || {})) {
    if (typeof h !== "string" || !/^[0-9a-f]{64}$/.test(h)) continue;
    const parts = path.split("/");
    const name = cleanName(parts.pop());
    if (!name) continue;
    if (++n > MAX_HAVE) return error(413, `${MAX_HAVE} 件までです`);
    files[relPath(cleanDir(parts.join("/")), name)] = h;
  }
  const t = Date.now();
  await env.INBOX.put("have:" + id, JSON.stringify({ files, t }));
  return json({ ok: true, files: n, t });
}

// 1 ファイルずつ受け取る（まとめて受け取る fetch より前の端末のため）。圧縮して置いたものは戻して返す
async function download(request, env, id, dev, fid) {
  if (!(await authorized(env, request, dev))) return error(403, "受け取り鍵が違います");
  const { value, metadata } = await env.INBOX.getWithMetadata(`f:${id}:${fid}`, { type: "stream" });
  if (value === null) return error(404, "ありません（受け取り済みか、期限切れ）");
  const m = metadata || {};
  // 端末の HTTP クライアント（HTTP/1.0）でも読めるよう、長さの決まった本文で返す
  const { readable, writable } = new FixedLengthStream(m.s);
  (m.z ? value.pipeThrough(new DecompressionStream("deflate-raw")) : value).pipeTo(writable).catch(() => {});
  return new Response(readable, {
    headers: {
      "Content-Type": "application/octet-stream",
      "X-File-Name": encodeURIComponent(m.n || fid),
      ...CORS,
    },
  });
}

// ---------------------------------------------------------------- tar（pax 形式）

const enc = new TextEncoder();
const pad512 = (n) => (512 - (n % 512)) % 512;

// ustar のヘッダー（512 バイト）。name は ASCII（本当の名前は pax の path に入れる）
function tarHeader(name, size, type, mtime) {
  const b = new Uint8Array(512);
  const put = (off, text) => b.set(enc.encode(text), off);
  const oct = (off, len, n) => put(off, n.toString(8).padStart(len - 1, "0") + "\0");
  put(0, name.slice(0, 100));
  oct(100, 8, 0o644);
  oct(108, 8, 0);
  oct(116, 8, 0);
  oct(124, 12, size);
  oct(136, 12, Math.floor(mtime / 1000));
  put(148, "        ");
  put(156, type);
  put(257, "ustar\0");
  put(263, "00");
  let sum = 0;
  for (const x of b) sum += x;
  put(148, sum.toString(8).padStart(6, "0") + "\0 ");
  return b;
}

// pax の拡張ヘッダーの中身。1 行は「長さ 鍵=値\n」で、長さは行全体（長さの数字も含む）のバイト数
function paxRecords(attrs) {
  const out = [];
  for (const [k, v] of Object.entries(attrs)) {
    const body = enc.encode(` ${k}=${v}\n`);
    let n = body.length + 1;
    while (String(n).length + body.length !== n) n = String(n).length + body.length;
    out.push(enc.encode(String(n)), body);
  }
  const len = out.reduce((a, x) => a + x.length, 0);
  const r = new Uint8Array(len);
  let p = 0;
  for (const x of out) {
    r.set(x, p);
    p += x.length;
  }
  return r;
}

// 1 ファイルの前に付けるもの（pax ヘッダー + 中身 + 詰め物 + ファイルのヘッダー）
function entryHead(f, size, packed) {
  const attrs = { path: relPath(f.dir, f.name), "M5.fid": f.fid, "M5.size": String(f.size) };
  if (f.h) attrs["M5.h"] = f.h;
  if (packed) attrs["M5.z"] = "1";
  if (f.root) attrs["M5.root"] = "1";
  const pax = paxRecords(attrs);
  const out = new Uint8Array(512 + pax.length + pad512(pax.length) + 512);
  out.set(tarHeader("PaxHeaders/" + f.fid, pax.length, "x", f.t || 0), 0);
  out.set(pax, 512);
  out.set(tarHeader(f.fid, size, "0", f.t || 0), out.length - 512);
  return out;
}

// 欲しいものをまとめて tar で返す。KV から 1 つずつ流すので、Worker もまるごとはメモリに置かない
async function fetchFiles(request, env, ctx, id, dev) {
  if (!(await authorized(env, request, dev))) return error(403, "受け取り鍵が違います");
  let body;
  try {
    body = await request.json();
  } catch {
    return error(400, "JSON で送ってください");
  }
  const fids = Array.isArray(body && body.fids) ? body.fids : null;
  if (!fids || fids.length > MAX_FETCH) return error(400, `fids は ${MAX_FETCH} 件までの配列です`);
  const canInflate = body.inflate !== false;
  const byFid = new Map((await listFiles(env, id)).map((f) => [f.fid, f]));
  const entries = [];
  const used = new Set();
  for (const fid of fids) {
    const f = byFid.get(fid);
    if (!f || used.has(fid)) continue;
    used.add(fid);
    const packed = !!f.z && canInflate; // 圧縮したまま入れる
    const size = packed ? f.c : f.size;
    entries.push({ f, packed, size, head: entryHead(f, size, packed) });
  }
  const total = entries.reduce((a, e) => a + e.head.length + e.size + pad512(e.size), 0) + 1024;
  const { readable, writable } = new FixedLengthStream(total);
  const write = async (bytes) => {
    const w = writable.getWriter();
    try {
      await w.write(bytes);
    } finally {
      w.releaseLock();
    }
  };
  const produce = async () => {
    try {
      for (const e of entries) {
        await write(e.head);
        const value = await env.INBOX.get(`f:${id}:${e.f.fid}`, { type: "stream" });
        // 一覧を取ったあとに消えた（取り消し・期限切れ）。長さを約束しているので、ここで打ち切る
        if (value === null) throw new Error("消えたファイルがあります: " + e.f.fid);
        const src = e.f.z && !e.packed ? value.pipeThrough(new DecompressionStream("deflate-raw")) : value;
        await src.pipeTo(writable, { preventClose: true });
        if (pad512(e.size)) await write(new Uint8Array(pad512(e.size)));
      }
      await write(new Uint8Array(1024)); // tar の終わり
      await writable.close();
    } catch (err) {
      console.error(err);
      await writable.abort(err).catch(() => {});
    }
  };
  ctx.waitUntil(produce());
  return new Response(readable, {
    headers: { "Content-Type": "application/x-tar", "X-Files": String(entries.length), ...CORS },
  });
}

// 受け取ったものをまとめて消す
async function received(request, env, id, dev) {
  if (!(await authorized(env, request, dev))) return error(403, "受け取り鍵が違います");
  let body;
  try {
    body = await request.json();
  } catch {
    return error(400, "JSON で送ってください");
  }
  const fids = Array.isArray(body && body.fids) ? body.fids.filter((f) => FID_RE.test(String(f))) : null;
  if (!fids || fids.length > MAX_FETCH) return error(400, `fids は ${MAX_FETCH} 件までの配列です`);
  await Promise.all(fids.map((fid) => env.INBOX.delete(`f:${id}:${fid}`)));
  return json({ ok: true, deleted: fids.length });
}

async function handle(request, env, ctx) {
  const url = new URL(request.url);
  const method = request.method;
  if (method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });

  const parts = url.pathname.replace(/\/+$/, "").split("/").slice(1); // ["api", "devices", id, "files", fid]
  if (parts[0] !== "api") {
    if (url.pathname === "/") return new Response("m5-inbox\n", { headers: { "Content-Type": "text/plain", ...CORS } });
    return error(404, "ありません");
  }
  if (parts[1] === "runs") return handleRuns(request, env, ctx, parts, { json, error, CORS, limited });
  if (parts[1] !== "devices") return error(404, "ありません");

  if (parts.length === 2) {
    if (method !== "POST") return error(405, "使えないメソッドです");
    if (await limited(request, env, "reg")) return error(429, "回数が多すぎます。少し待ってください");
    return register(request, env);
  }

  if (await limited(request, env, "dev")) return error(429, "回数が多すぎます。少し待ってください");
  const id = parts[2];
  if (!validId(id)) return error(400, "端末 ID が違います（打ち間違いかもしれません）");
  const dev = await getDevice(env, id);
  if (!dev) return error(404, "端末が見つかりません（端末で受け取り箱アプリを一度起動してください）");

  if (parts.length === 3) {
    if (method === "GET") {
      const res = { id, name: dev.name, dest: "/" + (dev.d || "books") };
      if (dev.pn) res.renaming = true;
      return json(res);
    }
    if (method === "PUT") return rename(request, env, id, dev);
    return error(405, "使えないメソッドです");
  }
  if (parts[3] === "have" && parts.length === 4) {
    if (method === "GET") return json((await env.INBOX.get("have:" + id, { type: "json" })) || { files: {}, t: 0 });
    if (method === "PUT") return putHave(request, env, id, dev);
    return error(405, "使えないメソッドです");
  }
  if ((parts[3] === "fetch" || parts[3] === "received") && parts.length === 4) {
    if (method !== "POST") return error(405, "使えないメソッドです");
    return parts[3] === "fetch" ? fetchFiles(request, env, ctx, id, dev) : received(request, env, id, dev);
  }
  if (parts[3] !== "files") return error(404, "ありません");

  if (parts.length === 4) {
    if (method === "GET") return json({ files: await listFiles(env, id) });
    if (method === "PUT" || method === "POST") return upload(request, env, id, dev, url);
    return error(405, "使えないメソッドです");
  }

  const fid = parts[4];
  if (parts.length !== 5 || !FID_RE.test(fid)) return error(404, "ありません");
  if (method === "GET") return download(request, env, id, dev, fid);
  if (method === "DELETE") {
    await env.INBOX.delete(`f:${id}:${fid}`);
    return json({ ok: true });
  }
  return error(405, "使えないメソッドです");
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await handle(request, env, ctx);
    } catch (e) {
      console.error(e);
      return error(500, "サーバーのエラー: " + (e && e.message));
    }
  },
};
