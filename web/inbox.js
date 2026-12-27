// 受け取り箱（workers/inbox）とやりとりする小物。send.html と convert.html から使う。
//
// ペアリングした端末は localStorage に { id, server, name } の配列で覚える。
// 端末の QR コードは send.html#d=<端末ID>[&s=<受け取り箱の URL>] を開く。
//
// 端末 ID は Crockford の base32（0-9 と I・L・O・U を除く英大文字）12 文字で、最後の 1 文字は
// チェック文字（Luhn mod 32）。画面では ABCD-EFGH-JKMN のように 4 文字ずつ区切って出す。

export const DEFAULT_SERVER = "https://m5-inbox.poko.be/";
export const MAX_SIZE = 25 * 1024 * 1024;
const STORE = "m5inbox.devices";
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

/** 手で打った端末 ID を正規化する（小文字・区切り・まぎらわしい字を直す）。 */
export function normalizeId(text) {
  return String(text || "")
    .toUpperCase()
    .replace(/[\s\-_.]/g, "")
    .replace(/O/g, "0")
    .replace(/[IL]/g, "1")
    .replace(/U/g, "V");
}

/**
 * 端末 ID を確かめる。正しければ null、違えばその理由を返す。
 * チェック文字で、1 文字の打ち間違いと、となりどうしの入れ替えのほとんどが分かる。
 */
export function checkId(id) {
  if (id.length !== 12) return `12 文字です（今は ${id.length} 文字）`;
  if ([...id].some((c) => !ALPHABET.includes(c))) return "使えない字が入っています";
  let sum = 0;
  let factor = 1;
  for (let i = id.length - 1; i >= 0; i--) {
    let add = factor * ALPHABET.indexOf(id[i]);
    factor = factor === 2 ? 1 : 2;
    sum += Math.floor(add / 32) + (add % 32);
  }
  return sum % 32 === 0 ? null : "打ち間違いがあるようです（端末の画面と見比べてください）";
}

export const formatId = (id) => id.match(/.{1,4}/g).join("-");

const base = (dev) => (dev.server || DEFAULT_SERVER).replace(/\/?$/, "/") + "api/devices/" + dev.id;

export function loadDevices() {
  try {
    return JSON.parse(localStorage.getItem(STORE)) || [];
  } catch {
    return [];
  }
}

export function saveDevices(list) {
  localStorage.setItem(STORE, JSON.stringify(list));
}

/** 端末を覚える（同じ id なら上書き）。覚えた一覧を返す。 */
export function rememberDevice(dev) {
  const list = loadDevices().filter((d) => d.id !== dev.id);
  list.unshift(dev);
  saveDevices(list);
  return list;
}

export function forgetDevice(id) {
  const list = loadDevices().filter((d) => d.id !== id);
  saveDevices(list);
  return list;
}

/**
 * "#d=...&s=..."・送信ページの URL・手で打った端末 ID のどれかから端末を取り出す。
 * 戻り値: { dev: { id, server } } か { error: "理由" }
 */
export function parsePairing(text) {
  text = String(text || "").trim();
  let id = text;
  let server = DEFAULT_SERVER;
  if (text.includes("d=")) {
    const p = new URLSearchParams(text.split("#").pop());
    id = p.get("d") || "";
    server = p.get("s") || DEFAULT_SERVER;
  }
  id = normalizeId(id);
  const err = checkId(id);
  return err ? { error: err } : { dev: { id, server } };
}

async function call(method, url, body) {
  const r = await fetch(url, { method, body });
  let data = null;
  try {
    data = await r.json();
  } catch {
    /* 本文が JSON でないとき */
  }
  if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
  return data;
}

/** 端末の名前を問い合わせる（登録されていなければ例外）。 */
export async function deviceInfo(dev) {
  return call("GET", base(dev));
}

/**
 * 端末の名前を変える。送信ページにはすぐ出て、端末は次に受け取り箱を起動したときに覚える。
 * 戻り値: { name, dest, renaming }。古い受け取り箱（名前を変えられない）なら例外
 */
export async function renameDevice(dev, name) {
  const r = await fetch(base(dev), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  let data = null;
  try {
    data = await r.json();
  } catch {
    /* 本文が JSON でないとき */
  }
  if (r.status === 405) throw new Error("受け取り箱が古く、名前を変えられません");
  if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
  return data;
}

export async function listFiles(dev) {
  return (await call("GET", base(dev) + "/files")).files || [];
}

export async function cancelFile(dev, fid) {
  return call("DELETE", base(dev) + "/files/" + fid);
}

/**
 * sendFile で入れたファイル（sent = sendFile の返り値 {fid, name, dir, t}）と同じフォルダ・同じ名前で、
 * まだ箱に残っている古いものを取り消す（あとから送ったものだけを残す）。取り消した数を返す。
 * Worker でも消しているが、KV の一覧の遅れで漏れたものや、古い Worker のときのために送る側でも消す。
 */
export async function dropOlder(dev, sent) {
  if (!sent || !sent.fid) return 0;
  let n = 0;
  for (const f of await listFiles(dev)) {
    if (f.fid === sent.fid || f.name !== sent.name || (f.dir || "") !== (sent.dir || "")) continue;
    if (sent.t && (f.t || 0) > sent.t) continue; // 自分よりあとに（別の人が）送ったものは残す
    try {
      await cancelFile(dev, f.fid);
      n++;
    } catch {
      /* もう受け取られた・消えたとき */
    }
  }
  return n;
}

/**
 * 生の deflate に圧縮する。9 割より小さくならなければ（JPEG・.m5b など、もう圧縮してあるもの）null。
 * 遅い回線でも速く届くよう、送る側でファイルごとに圧縮しておく（端末が受け取りながら戻す）。
 */
export async function compress(blob) {
  if (blob.size < 1024 || typeof CompressionStream === "undefined") return null;
  try {
    const z = await new Response(blob.stream().pipeThrough(new CompressionStream("deflate-raw"))).blob();
    return z.size < blob.size * 0.9 ? z : null;
  } catch {
    return null;
  }
}

/**
 * ファイルを端末の箱に入れる。onProgress(送った, 全体) で進み具合を知らせる。
 * 縮むものは圧縮して送る（h は圧縮する前の SHA-256。分かっていれば渡すと計算し直さない）。
 * 進み具合を取るため fetch ではなく XMLHttpRequest を使う。
 */
export async function sendFile(dev, blob, name, dir = "", onProgress = () => {}, h = null) {
  const q = new URLSearchParams({ name });
  if (dir) q.set("dir", dir);
  const z = await compress(blob);
  if (z) {
    q.set("z", "1");
    q.set("h", h || (await sha256Hex(blob)));
    q.set("size", String(blob.size));
  }
  const body = z || blob;
  if (body.size > MAX_SIZE) throw new Error("25 MiB を超えるファイルは送れません（圧縮したあとの大きさ）");
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("PUT", base(dev) + "/files?" + q);
    x.upload.onprogress = (e) => onProgress(e.loaded, e.total);
    x.onload = () => {
      let data = null;
      try {
        data = JSON.parse(x.responseText);
      } catch {
        /* 本文が JSON でないとき */
      }
      if (x.status >= 200 && x.status < 300) resolve(data);
      else reject(Object.assign(new Error((data && data.error) || `HTTP ${x.status}`), { status: x.status }));
    };
    x.onerror = () => reject(new Error("送れませんでした（ネットワークのエラー）"));
    x.send(body);
  });
}

/** 端末が持っている本（取り込み先からのパス → SHA-256）。古い受け取り箱なら空。 */
export async function deviceHave(dev) {
  try {
    return (await call("GET", base(dev) + "/have")).files || {};
  } catch {
    return {};
  }
}

export async function sha256Hex(blob) {
  const buf = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** 分けた本の中身（.m5b1, .m5b2, …）かフォント（.m5bf）か。目次より先に送る */
export const isPart = (name) => /\.m5b(\d+|f)$/i.test(name);

/**
 * 本のファイル（[{ name, blob }]。分けた本なら目次と中身）を送る。中身を先に、目次を最後に送る。
 * 端末が同じもの（名前と SHA-256 が同じ）を持っているファイルと、同じものが箱にあるファイルは送らない。
 * 回数制限（429）にかかったら、少し待ってやり直す。log(文) で進み具合を知らせる。
 * 戻り値: { sent, skipped }
 */
export async function sendBook(dev, files, dir = "", log = () => {}) {
  const have = await deviceHave(dev);
  const pending = new Map();
  try {
    for (const f of await listFiles(dev)) pending.set(`${f.dir || ""}|${f.name}`, f.h);
  } catch {
    /* 一覧が取れなくても送れる */
  }
  const order = [...files].sort((a, b) => Number(!isPart(a.name)) - Number(!isPart(b.name)));
  let sent = 0;
  let skipped = 0;
  for (const f of order) {
    const h = await sha256Hex(f.blob);
    if (have[(dir ? dir + "/" : "") + f.name] === h || pending.get(`${dir}|${f.name}`) === h) {
      skipped++;
      continue;
    }
    for (let tries = 0; ; tries++) {
      try {
        const r = await sendFile(dev, f.blob, f.name, dir, () => {}, h);
        if (r && r.skipped) skipped++;
        else {
          sent++;
          log(`${f.name}（${Math.round(f.blob.size / 1024)} KB）を送りました`);
          if (!isPart(f.name)) await dropOlder(dev, r).catch(() => {});
        }
        break;
      } catch (e) {
        if (e.status !== 429 || tries >= 6) throw e;
        log("回数制限にかかったので、少し待ちます…");
        await new Promise((r) => setTimeout(r, 15000));
      }
    }
  }
  return { sent, skipped };
}
