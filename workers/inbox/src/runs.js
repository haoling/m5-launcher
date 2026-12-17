// Actions の run が組み立てたサイト（artifact「site-sync」）を、ブラウザに中継する。
//
// ファイル（USB）ページの「アプリ同期」で、Pages の代わりに PR などのビルドから同期するために使う。
// CI（.github/workflows/pages.yml）は PR でもサイトを組み立て、配る部分（apps/ と device/）を artifact に入れる。
// artifact は公開リポジトリでもトークンが無いと取り出せず、取り出し先（Azure）もブラウザから読めるとは限らないので、
// Worker がトークン（secret の GITHUB_TOKEN）で取ってきて、zip から 1 ファイルずつ返す。
//
// API（CORS はどこからでも可。トークンは要らない）:
//   GET /api/runs                    {"runs": [{run, artifact, branch, sha, created, expires, size}]} 新しい順
//   GET /api/runs/<run ID>/<パス>    artifact の中のファイル（apps/index.json・device/files.json など）
//                                    → ブラウザは https://…/api/runs/<run ID>/ を Pages の代わりの配信元として読む
//   GET /api/runs/<run ID>/firmware/<core2|paper>.bin
//                                    その run のファーム（artifact「firmware-<機種>」の中の <機種>.bin）。
//                                    書き込みページ（flash.html）が、マージ前のファームを書き込むのに使う。
//                                    CI は zip を圧縮せずに上げる（compression-level: 0）ので、ここで展開はしない
//   GET /api/runs/<run ID>/kindle/<パス>
//                                    Kindle の実行環境（artifact「kindle-sync」の中のファイル。kindle/files.txt など）。
//                                    Kindle の sync-run.sh が、マージ前のビルドを入れるのに使う（アプリは apps/… から）。
//                                    micropython などが大きいので、CI はこれも圧縮せずに上げる
//
// トークンは Fine-grained token（このリポジトリだけ・Actions: Read-only）で足りる:
//   npx wrangler secret put GITHUB_TOKEN
// リポジトリは vars の GITHUB_REPO（owner/name）。
//
// 取ってきた zip は Cache API に置く（artifact の中身は変わらないので、期限まで使い回す）。同じ isolate の中では
// 最後に使った zip をメモリにも持つ（1 回の同期で数十〜百ファイルを続けて取るため）。
// GitHub に問い合わせるもの（一覧・まだ取っていない zip）だけを回数制限（RATE_LIMIT）に数える。

const ARTIFACT = "site-sync";
const RUN_RE = /^\d{1,20}$/;
const PATH_RE = /^(apps|device)\/[A-Za-z0-9._\-/]+$/;
const FIRMWARE_RE = /^firmware\/(core2|paper)\.bin$/;
const KINDLE_ARTIFACT = "kindle-sync";
const KINDLE_RE = /^kindle\/([A-Za-z0-9._\-/]+)$/;
const CACHE_ORIGIN = "https://m5-inbox.cache/";

const TYPES = {
  json: "application/json; charset=utf-8",
  py: "text/x-python; charset=utf-8",
  png: "image/png",
};

function gh(env, path, init = {}) {
  const repo = env.GITHUB_REPO || "haoling/m5-launcher";
  return fetch(`https://api.github.com/repos/${repo}/${path}`, {
    ...init,
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: "Bearer " + env.GITHUB_TOKEN,
      "User-Agent": "m5-inbox",
      "X-GitHub-Api-Version": "2022-11-28",
    },
  });
}

async function ghJson(env, path) {
  const r = await gh(env, path);
  if (!r.ok) throw new HttpError(502, `GitHub が ${r.status} を返しました（${path}）`);
  return r.json();
}

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function cached(key, ttl, ctx, make) {
  const cache = caches.default;
  const req = new Request(CACHE_ORIGIN + key);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await make();
  const copy = new Response(res.clone().body, {
    headers: { "Content-Type": res.headers.get("Content-Type") || "application/octet-stream", "Cache-Control": "max-age=" + ttl },
  });
  ctx.waitUntil(cache.put(req, copy));
  return res;
}

function summarize(a) {
  return {
    run: a.workflow_run && a.workflow_run.id,
    artifact: a.id,
    branch: a.workflow_run && a.workflow_run.head_branch,
    sha: a.workflow_run && a.workflow_run.head_sha,
    created: a.created_at,
    expires: a.expires_at,
    size: a.size_in_bytes,
  };
}

async function listRuns(env, ctx, limited) {
  const res = await cached("runs", 60, ctx, async () => {
    if (await limited()) throw new HttpError(429, "回数が多すぎます。少し待ってください");
    const data = await ghJson(env, `actions/artifacts?name=${ARTIFACT}&per_page=50`);
    const runs = data.artifacts.filter((a) => !a.expired && a.workflow_run).map(summarize);
    return new Response(JSON.stringify({ runs }), { headers: { "Content-Type": "application/json" } });
  });
  return res.json();
}

async function artifactOf(env, ctx, limited, run, name = ARTIFACT) {
  const key = name === ARTIFACT ? `run/${run}` : `run/${run}/${name}`;
  const res = await cached(key, 3600, ctx, async () => {
    if (await limited()) throw new HttpError(429, "回数が多すぎます。少し待ってください");
    const r = await gh(env, `actions/runs/${run}/artifacts?name=${name}`);
    if (r.status === 404) throw new HttpError(404, `run ${run} が見つかりません`);
    if (!r.ok) throw new HttpError(502, `GitHub が ${r.status} を返しました`);
    const a = (await r.json()).artifacts.find((x) => x.name === name && !x.expired);
    if (!a) throw new HttpError(404, `run ${run} には ${name} がありません（ビルド中・失敗・期限切れ・古い run かもしれません）`);
    return new Response(JSON.stringify(summarize(a)), { headers: { "Content-Type": "application/json" } });
  });
  return res.json();
}

async function downloadZip(env, artifact) {
  // 取り出し先（Azure）への転送には Authorization を付けない（付けると断られる）
  const r = await gh(env, `actions/artifacts/${artifact}/zip`, { redirect: "manual" });
  const loc = r.headers.get("Location");
  if (r.status !== 302 || !loc) throw new HttpError(502, `artifact を取り出せませんでした（GitHub が ${r.status} を返しました）`);
  const z = await fetch(loc);
  if (!z.ok) throw new HttpError(502, `artifact を取り出せませんでした（${z.status}）`);
  return z;
}

// ---------------------------------------------------------------- zip

// 中央ディレクトリを読んで { パス: {method, size, csize, offset} } にする（ZIP64 は使わない大きさなので扱わない）
function zipIndex(buf) {
  const v = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 22 - 65535); i--) {
    if (v.getUint32(i, true) === 0x06054b50) {
      eocd = i;
      break;
    }
  }
  if (eocd < 0) throw new HttpError(502, "artifact の zip が読めません");
  const count = v.getUint16(eocd + 10, true);
  let p = v.getUint32(eocd + 16, true);
  const dec = new TextDecoder();
  const out = new Map();
  for (let n = 0; n < count; n++) {
    if (v.getUint32(p, true) !== 0x02014b50) throw new HttpError(502, "artifact の zip が読めません");
    const method = v.getUint16(p + 10, true);
    const csize = v.getUint32(p + 20, true);
    const size = v.getUint32(p + 24, true);
    const nlen = v.getUint16(p + 28, true);
    const xlen = v.getUint16(p + 30, true);
    const clen = v.getUint16(p + 32, true);
    const offset = v.getUint32(p + 42, true);
    const name = dec.decode(buf.subarray(p + 46, p + 46 + nlen));
    if (!name.endsWith("/")) out.set(name, { method, size, csize, offset });
    p += 46 + nlen + xlen + clen;
  }
  return out;
}

async function zipEntry(buf, e) {
  const v = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  if (v.getUint32(e.offset, true) !== 0x04034b50) throw new HttpError(502, "artifact の zip が読めません");
  const start = e.offset + 30 + v.getUint16(e.offset + 26, true) + v.getUint16(e.offset + 28, true);
  const data = buf.subarray(start, start + e.csize);
  if (e.method === 0) return data;
  if (e.method === 8) {
    const out = new Response(new Response(data).body.pipeThrough(new DecompressionStream("deflate-raw")));
    return new Uint8Array(await out.arrayBuffer());
  }
  throw new HttpError(502, "artifact の zip の圧縮方式が読めません: " + e.method);
}

// 同じ isolate で最後に使った zip（{artifact, promise: {buf, index}}）
let last = null;

async function openZip(env, ctx, limited, artifact) {
  if (last && last.artifact === artifact) return last.promise;
  const promise = (async () => {
    const res = await cached(`artifact/${artifact}.zip`, 7 * 86400, ctx, async () => {
      if (await limited()) throw new HttpError(429, "回数が多すぎます。少し待ってください");
      return downloadZip(env, artifact);
    });
    const buf = new Uint8Array(await res.arrayBuffer());
    return { buf, index: zipIndex(buf) };
  })();
  last = { artifact, promise };
  promise.catch(() => {
    if (last && last.promise === promise) last = null;
  });
  return promise;
}

// ---------------------------------------------------------------- ファーム

async function firmware(env, ctx, limited, run, dev, CORS) {
  const a = await artifactOf(env, ctx, limited, run, "firmware-" + dev);
  const zip = await openZip(env, ctx, limited, a.artifact);
  const e = zip.index.get(dev + ".bin");
  if (!e) throw new HttpError(404, `firmware-${dev} に ${dev}.bin がありません`);
  // 数 MB を展開すると Worker の CPU 時間が足りないことがあるので、圧縮していない zip だけを扱う
  if (e.method !== 0) throw new HttpError(502, `この run の firmware-${dev} は圧縮されています（古い run です。新しい run を使ってください）`);
  const body = await zipEntry(zip.buf, e);
  return new Response(body, {
    headers: {
      "Content-Type": "application/octet-stream",
      "Content-Length": String(body.length),
      "Cache-Control": "public, max-age=86400, immutable",
      ...CORS,
    },
  });
}

// ---------------------------------------------------------------- Kindle

// kindle-sync は字体などで数十 MB あり、zip ごとメモリに読むと Worker のメモリが足りない。そこで取り出し先（Azure）に
// Range で問い合わせ、zip の末尾（中央ディレクトリ）と要るファイルの部分だけを取る。CI は圧縮せずに上げるので、
// ファイルの部分はそのまま流して返せる。取り出し先の URL（数分で切れる）は、同じ isolate で 3 分使い回す。
const RANGE_URL_SEC = 180;
let rangeUrl = null; // {artifact, url, at}

async function artifactUrl(env, limited, artifact) {
  const now = Date.now() / 1000;
  if (rangeUrl && rangeUrl.artifact === artifact && now - rangeUrl.at < RANGE_URL_SEC) return rangeUrl.url;
  if (await limited()) throw new HttpError(429, "回数が多すぎます。少し待ってください");
  const r = await gh(env, `actions/artifacts/${artifact}/zip`, { redirect: "manual" });
  const loc = r.headers.get("Location");
  if (r.status !== 302 || !loc) throw new HttpError(502, `artifact を取り出せませんでした（GitHub が ${r.status} を返しました）`);
  rangeUrl = { artifact, url: loc, at: now };
  return loc;
}

async function fetchRange(url, range) {
  const r = await fetch(url, { headers: { Range: "bytes=" + range } });
  if (r.status !== 206) throw new HttpError(502, `artifact の一部を取れませんでした（${r.status}）`);
  return r;
}

async function rangeBytes(url, range) {
  const r = await fetchRange(url, range);
  const total = Number((r.headers.get("Content-Range") || "").split("/")[1]);
  return { buf: new Uint8Array(await r.arrayBuffer()), total };
}

// { パス: {method, size, csize, offset} }（JSON にして Cache API に置く）
async function kindleIndex(env, ctx, limited, artifact) {
  const res = await cached(`kindex/${artifact}`, 7 * 86400, ctx, async () => {
    const url = await artifactUrl(env, limited, artifact);
    let { buf: tail, total } = await rangeBytes(url, "-65536");
    const base = total - tail.length;
    const v = new DataView(tail.buffer, tail.byteOffset, tail.byteLength);
    let eocd = -1;
    for (let i = tail.length - 22; i >= 0; i--) {
      if (v.getUint32(i, true) === 0x06054b50) {
        eocd = i;
        break;
      }
    }
    if (eocd < 0) throw new HttpError(502, "artifact の zip が読めません");
    const cdSize = v.getUint32(eocd + 12, true);
    const cdOff = v.getUint32(eocd + 16, true);
    // 中央ディレクトリが末尾の 64 KB に入っていなければ、そこだけ取り直す
    let cd;
    if (cdOff >= base) cd = tail.subarray(cdOff - base, cdOff - base + cdSize);
    else cd = (await rangeBytes(url, `${cdOff}-${cdOff + cdSize - 1}`)).buf;
    // zipIndex は「中央ディレクトリ＋EOCD」の並びを読めるので、EOCD を付けて渡す（オフセットは 0 からに直す）
    const eo = tail.slice(eocd, eocd + 22);
    new DataView(eo.buffer).setUint32(16, 0, true);
    const both = new Uint8Array(cd.length + eo.length);
    both.set(cd);
    both.set(eo, cd.length);
    const index = Object.fromEntries(zipIndex(both));
    return new Response(JSON.stringify(index), { headers: { "Content-Type": "application/json" } });
  });
  return res.json();
}

async function kindleFile(env, ctx, limited, run, path, CORS) {
  const a = await artifactOf(env, ctx, limited, run, KINDLE_ARTIFACT);
  const res = await cached(`kfile/${a.artifact}/${path}`, 7 * 86400, ctx, async () => {
    const e = (await kindleIndex(env, ctx, limited, a.artifact))[path];
    if (!e) throw new HttpError(404, "ありません: kindle/" + path);
    if (e.method !== 0) throw new HttpError(502, `この run の ${KINDLE_ARTIFACT} は圧縮されています`);
    const url = await artifactUrl(env, limited, a.artifact);
    const { buf: h } = await rangeBytes(url, `${e.offset}-${e.offset + 29}`);
    const hv = new DataView(h.buffer, h.byteOffset, h.byteLength);
    if (h.length < 30 || hv.getUint32(0, true) !== 0x04034b50) throw new HttpError(502, "artifact の zip が読めません");
    const start = e.offset + 30 + hv.getUint16(26, true) + hv.getUint16(28, true);
    if (e.csize === 0) return new Response(new Uint8Array(0));
    const r = await fetchRange(url, `${start}-${start + e.csize - 1}`);
    return new Response(r.body, { headers: { "Content-Type": "application/octet-stream", "Content-Length": String(e.csize) } });
  });
  return new Response(res.body, {
    headers: {
      "Content-Type": TYPES[path.split(".").pop()] || "application/octet-stream",
      "Cache-Control": "public, max-age=86400, immutable",
      ...CORS,
    },
  });
}

// ---------------------------------------------------------------- 入り口

// parts: ["api", "runs", <run>, ...パス]。ほかの /api/… と同じ json・error・CORS を使う
export async function handleRuns(request, env, ctx, parts, { json, error, CORS, limited }) {
  if (request.method !== "GET") return error(405, "使えないメソッドです");
  if (!env.GITHUB_TOKEN) return error(503, "この受け取り箱には GitHub のトークンが設定されていません（wrangler secret put GITHUB_TOKEN）");
  const tooMany = () => limited(request, env, "gh");
  try {
    if (parts.length === 2) return json(await listRuns(env, ctx, tooMany));
    const run = parts[2];
    if (!RUN_RE.test(run)) return error(400, "run ID が違います（数字だけです）");
    const path = parts.slice(3).join("/");
    if (!path) return json(await artifactOf(env, ctx, tooMany, run));
    const fw = path.match(FIRMWARE_RE);
    if (fw) return await firmware(env, ctx, tooMany, run, fw[1], CORS);
    const kd = path.match(KINDLE_RE);
    if (kd) {
      if (kd[1].split("/").includes("..")) return error(404, "ありません");
      return await kindleFile(env, ctx, tooMany, run, kd[1], CORS);
    }
    if (!PATH_RE.test(path) || path.split("/").includes("..")) return error(404, "ありません");
    const a = await artifactOf(env, ctx, tooMany, run);
    const zip = await openZip(env, ctx, tooMany, a.artifact);
    const e = zip.index.get(path);
    if (!e) return error(404, "ありません: " + path);
    const body = await zipEntry(zip.buf, e);
    return new Response(body, {
      headers: {
        "Content-Type": TYPES[path.split(".").pop()] || "application/octet-stream",
        // 同じ run の中身は変わらない
        "Cache-Control": "public, max-age=86400, immutable",
        ...CORS,
      },
    });
  } catch (e) {
    if (e instanceof HttpError) return error(e.status, e.message);
    throw e;
  }
}
