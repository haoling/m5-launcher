// 受け取り箱（workers/inbox）とやりとりする小物。send.html と convert.html から使う。
//
// ペアリングした端末は localStorage に { id, server, name } の配列で覚える。
// 端末の QR コードは send.html#d=<端末ID>[&s=<受け取り箱の URL>] を開く。

export const DEFAULT_SERVER = "https://m5-inbox.poko.be/";
export const MAX_SIZE = 25 * 1024 * 1024;
const STORE = "m5inbox.devices";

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

/** "#d=...&s=..." や、送信ページの URL をまるごと貼ったものから端末を取り出す。 */
export function parsePairing(text) {
  const hash = String(text || "").split("#").pop();
  const p = new URLSearchParams(hash);
  let id = p.get("d");
  if (!id && /^[a-z0-9]{20,40}$/.test(hash.trim())) id = hash.trim();
  if (!id || !/^[a-z0-9]{20,40}$/.test(id)) return null;
  return { id, server: p.get("s") || DEFAULT_SERVER };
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

export async function listFiles(dev) {
  return (await call("GET", base(dev) + "/files")).files || [];
}

export async function cancelFile(dev, fid) {
  return call("DELETE", base(dev) + "/files/" + fid);
}

/**
 * ファイルを端末の箱に入れる。onProgress(送った, 全体) で進み具合を知らせる。
 * 進み具合を取るため fetch ではなく XMLHttpRequest を使う。
 */
export function sendFile(dev, blob, name, dir = "", onProgress = () => {}) {
  if (blob.size > MAX_SIZE) return Promise.reject(new Error("25 MiB を超えるファイルは送れません"));
  const q = new URLSearchParams({ name });
  if (dir) q.set("dir", dir);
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
      else reject(new Error((data && data.error) || `HTTP ${x.status}`));
    };
    x.onerror = () => reject(new Error("送れませんでした（ネットワークのエラー）"));
    x.send(blob);
  });
}
