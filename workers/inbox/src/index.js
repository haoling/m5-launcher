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
//
// API（CORS はどこからでも可。クッキーは使わない）:
//   POST   /api/devices                     {"id", "key", "name", "dest"} 端末を登録する（同じ id と key なら名前・取り込み先の更新）
//   GET    /api/devices/<id>                {"name", "dest"} 端末の名前と取り込み先（送信ページの表示用）
//   GET    /api/devices/<id>/files          {"files": [{fid, name, dir, size, t, h}]} 箱の中身（h は中身の SHA-256）
//   PUT    /api/devices/<id>/files?name=&dir=  本文をそのままファイルにする → {"fid", "name", "dir", "size", "t", "h", "replaced"}
//                                           同じフォルダ・同じ名前でまだ受け取られていないものは消す（あとから送ったものだけ残す）
//                                           端末が同じもの（名前と SHA-256 が同じ）を持っているとき（下の have）は、
//                                           入れずに {"skipped": "device", …}。同じものが箱にあるときは {"skipped": "pending", …}
//   GET    /api/devices/<id>/files/<fid>    中身（Authorization: Bearer <key> が要る）
//   DELETE /api/devices/<id>/files/<fid>    消す（送った人の取り消し・端末の受け取り済み）
//   GET    /api/devices/<id>/have           {"files": {"フォルダ/名前": SHA-256, …}, "t"} 端末が持っているファイル
//   PUT    /api/devices/<id>/have           {"files": {…}} 端末が知らせる（Authorization: Bearer <key> が要る）
//                                           分けた本（.m5b と .m5b1, .m5b2, …）だけ。送る側は、同じものを送らずに済む
//
// KV のキー:
//   dev:<id>          {"k": sha256(key), "name", "d": 取り込み先（"books" など。先頭の / なし）, "t"}
//   f:<id>:<fid>      ファイルの中身。メタデータに {n: 名前, d: フォルダ, s: 大きさ, t: 時刻, h: SHA-256}
//   have:<id>         端末が持っているファイル {"files": {"フォルダ/名前": SHA-256}, "t"}（パスは取り込み先から）
//
// 分けた本の中身（名前が .m5b1, .m5b2, … で終わるもの）は、箱の件数（MAX_FILES）に数えない
// （連載中の小説を初めて送ると、数十個になるため）。
//
// KV は結果整合なので、入れたファイルが一覧に出るまで・消したファイルが一覧から消えるまで
// 最大 1 分ほどかかることがある。端末側は受け取った fid を覚えておき、二重に取り込まない。

const MAX_SIZE = 25 * 1024 * 1024; // KV の値の上限
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"; // Crockford の base32
const ID_RE = /^[0-9A-HJKMNP-TV-Z]{12}$/;
const FID_RE = /^[a-z0-9]{8,40}$/;
const PART_RE = /\.m5b\d+$/i; // 分けた本の中身
const MAX_HAVE = 4000; // 端末が知らせるファイルの数の上限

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
function cleanDir(dir) {
  const parts = [];
  for (const p of (dir || "").split(/[\\/]/)) {
    const c = p.replace(/[\x00-\x1f\x7f:*?"<>|]/g, "_").trim();
    if (c && c !== "." && c !== "..") parts.push(c.slice(0, 60));
  }
  return parts.slice(0, 4).join("/");
}

async function getDevice(env, id) {
  if (!validId(id)) return null;
  return env.INBOX.get("dev:" + id, { type: "json" });
}

async function authorized(env, request, dev) {
  const m = (request.headers.get("Authorization") || "").match(/^Bearer\s+(\S+)$/);
  return !!m && (await sha256(m[1])) === dev.k;
}

async function listFiles(env, id) {
  const files = [];
  let cursor;
  do {
    const r = await env.INBOX.list({ prefix: `f:${id}:`, cursor });
    for (const k of r.keys) {
      const m = k.metadata || {};
      files.push({ fid: k.name.slice(id.length + 3), name: m.n, dir: m.d || "", size: m.s, t: m.t, h: m.h });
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
  const name = String(body.name || "M5").slice(0, 40);
  const d = cleanDir(typeof body.dest === "string" ? body.dest : "") || "books";
  if (!validId(id)) return error(400, "id の形が違います");
  if (typeof key !== "string" || key.length < 32 || key.length > 128) return error(400, "key は 32〜128 文字");
  const k = await sha256(key);
  const old = await env.INBOX.get("dev:" + id, { type: "json" });
  if (old && old.k !== k) return error(409, "この id は別の端末が使っています");
  if (!old || old.name !== name || old.d !== d) {
    await env.INBOX.put("dev:" + id, JSON.stringify({ k, name, d, t: Date.now() }));
  }
  return json({ id, name, dest: "/" + d }, old ? 200 : 201);
}

async function upload(request, env, id, dev, url) {
  const name = cleanName(url.searchParams.get("name"));
  if (!name) return error(400, "name（ファイル名）が要ります");
  const dir = cleanDir(url.searchParams.get("dir"));
  const len = request.headers.get("Content-Length");
  if (len === null || !/^\d+$/.test(len)) return error(411, "Content-Length が要ります");
  const size = Number(len);
  if (size > MAX_SIZE) return error(413, "1 ファイル 25 MiB までです");
  const maxFiles = Number(env.MAX_FILES || 50);
  const files = await listFiles(env, id);
  // 同じフォルダ・同じ名前のものは、新しいほうで置き換えるので数に入れない
  const older = files.filter((f) => f.name === name && f.dir === dir);
  const isPart = PART_RE.test(name);
  const counted = files.filter((f) => !PART_RE.test(f.name || ""));
  // 分けた本の中身は別に数える（多すぎるときだけ断る）
  if (isPart ? files.length - older.length >= maxFiles * 20 : counted.length - older.length >= maxFiles) {
    return error(429, `箱がいっぱいです（${maxFiles} 件まで）。端末で受け取ってから送ってください`);
  }
  const body = await request.arrayBuffer();
  const h = await sha256(body);
  // 端末が同じものを持っていれば入れない（箱に残っている、同じ名前の古いものは消す）
  const have = await env.INBOX.get("have:" + id, { type: "json" });
  if (have && have.files && have.files[relPath(dir, name)] === h) {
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
  await env.INBOX.put(`f:${id}:${fid}`, body, {
    expirationTtl: ttl,
    metadata: { n: name, d: dir, s: size, t, h },
  });
  await Promise.all(older.map((f) => env.INBOX.delete(`f:${id}:${f.fid}`)));
  return json({ fid, name, dir, size, t, h, replaced: older.length }, 201);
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

async function download(request, env, id, dev, fid) {
  if (!(await authorized(env, request, dev))) return error(403, "受け取り鍵が違います");
  const { value, metadata } = await env.INBOX.getWithMetadata(`f:${id}:${fid}`, { type: "arrayBuffer" });
  if (value === null) return error(404, "ありません（受け取り済みか、期限切れ）");
  // 端末の HTTP クライアント（HTTP/1.0）でも読めるよう、長さの決まった本文で返す
  return new Response(value, {
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Length": String(value.byteLength),
      "X-File-Name": encodeURIComponent((metadata && metadata.n) || fid),
      ...CORS,
    },
  });
}

async function handle(request, env) {
  const url = new URL(request.url);
  const method = request.method;
  if (method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });

  const parts = url.pathname.replace(/\/+$/, "").split("/").slice(1); // ["api", "devices", id, "files", fid]
  if (parts[0] !== "api") {
    if (url.pathname === "/") return new Response("m5-inbox\n", { headers: { "Content-Type": "text/plain", ...CORS } });
    return error(404, "ありません");
  }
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
    if (method === "GET") return json({ id, name: dev.name, dest: "/" + (dev.d || "books") });
    return error(405, "使えないメソッドです");
  }
  if (parts[3] === "have" && parts.length === 4) {
    if (method === "GET") return json((await env.INBOX.get("have:" + id, { type: "json" })) || { files: {}, t: 0 });
    if (method === "PUT") return putHave(request, env, id, dev);
    return error(405, "使えないメソッドです");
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
  async fetch(request, env) {
    try {
      return await handle(request, env);
    } catch (e) {
      console.error(e);
      return error(500, "サーバーのエラー: " + (e && e.message));
    }
  },
};
