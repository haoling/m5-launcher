// PC のネットワークで「アプリ同期」と「受け取り箱の受け取り」をする（files.html から使う）。
//
// 端末は USB（Web Serial）でつないだまま。ブラウザが Pages・受け取り箱からファイルを取ってきて、
// devfs.js（raw REPL）で端末に書き込む。端末の Wi-Fi は使わないので、Wi-Fi が無い所・つながりにくい所でも使える。
// 端末のアプリ（apps/sync・apps/inbox）と同じ記録ファイルを読み書きするので、どちらで同期・受け取りをしても続きになる。
//
//   アプリ同期     … apps/sync/main.py と同じ。ランチャー本体（/flash）→ microSD のアプリ → 共通フォント。
//                    配信元は端末と同じく /config/launcher.json の repo（省略時は DEFAULT_REPO）。
//                    ブラウザから読むので、配信元は CORS を許している必要がある（GitHub Pages は許している）。
//                    ついでに端末の時計を PC の時刻に合わせる。
//                    run ID を指定すると、Pages の代わりにその Actions の run が組み立てたもの（PR のビルドなど）を入れる。
//                    artifact は受け取り箱の Worker が中継する（/api/runs/<run ID>/。workers/inbox/src/runs.js）。
//                    共通フォントは artifact に入っていないので、いつもの配信元から取る。
//   受け取り箱     … apps/inbox/main.py と同じ。箱の一覧を見て、手元と同じものを除いてまとめて受け取り（tar）、
//                    microSD に書いてから箱から消す。持っている本を受け取り箱に知らせる。
//
// USB は 115200 bps だと 1 秒に 8 KB くらいしか書けない（921600 bps でも数十 KB）ので、大きなもの（共通フォントなど）は時間がかかる。

import { DEFAULT_SERVER, loadDevices, rememberDevice } from "./inbox.js";
import { friendlyError } from "./devfs.js";

const why = (e) => friendlyError(e);

const py = (s) => JSON.stringify(s);

async function sha256hex(data) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(d, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function human(n) {
  if (n == null) return "?";
  if (n < 1024 * 1024) return Math.ceil(n / 1024) + " KB";
  return (n / 1024 / 1024).toFixed(1) + " MB";
}

// 端末のアプリ同期（apps/sync/main.py）と同じ既定の配信元
const DEFAULT_REPO = "https://haoling.github.io/m5-launcher/";

// 配信元に届かない（CORS で断られたときもこうなる）ときは、分かる言葉にする
async function get(url, init) {
  try {
    return await fetch(url, init);
  } catch (e) {
    throw new Error(`取ってこられませんでした: ${url}（ネットワークか、配信元がブラウザからの読み込み（CORS）を許していないかもしれません）`);
  }
}

async function fetchJson(url) {
  const r = await get(url, { cache: "no-store" });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${url}`);
  return r.json();
}

// 取ってきて、SHA-256 を確かめる
async function fetchChecked(url, sha) {
  const r = await get(url, { cache: "no-cache" });
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${url}`);
  const data = new Uint8Array(await r.arrayBuffer());
  if (sha && (await sha256hex(data)) !== sha) throw new Error("取ってきた中身が一致しません: " + url);
  return data;
}

// ui: { log(text), progress(label) -> (done, total) => void, progressDone() }
function writeWithProgress(fs, ui, path, data, label) {
  const p = ui.progress(label);
  return fs.write(path, data, p).finally(() => ui.progressDone());
}

// ================================================================ アプリ同期

// .m5b が使う共通フォントの名前を集める（apps/sync/main.py の scan_books と同じ）
const SCAN_BOOKS = `
import struct
def _bk(d, out, depth):
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        p = d + '/' + n
        if n.lower().endswith('.m5b'):
            try:
                with open(p, 'rb') as f:
                    head = f.read(12)
                    if head[:8] in (b'M5BOOK\\x00\\x02', b'M5BOOK\\x00\\x03', b'M5BOOK\\x00\\x08'):
                        meta = json.loads(f.read(struct.unpack('<I', head[8:12])[0]))
                        for e in meta.get('fonts') or ():
                            if e.get('base'):
                                out.add(e['base'])
            except Exception:
                pass
        elif depth < 4 and not n.startswith('.') and _kind(p) == 'd':
            _bk(p, out, depth + 1)
    return out
`;

async function updateLauncher(fs, ui, base, debug) {
  ui.log("ランチャーを確認中…");
  const listing = await fetchJson(base + "device/files.json");
  const files = (debug && listing.debug_files) || listing.files;
  const path = (f) => "/flash/" + f.path;
  const cur = await fs.shas(files.map(path));
  const todo = files.filter((f) => cur[path(f)] !== f.sha256);
  // 全部を「<名前>.new」に書いて確かめてから置き換える（途中で失敗しても今のランチャーは残る）
  for (const f of todo) {
    const data = await fetchChecked(base + "device/" + f.path, f.sha256);
    await writeWithProgress(fs, ui, path(f) + ".new", data, "ランチャー: " + f.path);
  }
  for (const f of todo) await fs.exec(`_mv(${py(path(f) + ".new")}, ${py(path(f))})`);
  // 一覧に無い古いファイルを消す（installer.install と同じ）
  const keep = new Set(files.map(path));
  let removed = 0;
  for (const d of listing.clean || []) {
    let items;
    try {
      items = await fs.list("/flash/" + d);
    } catch (e) {
      continue;
    }
    for (const it of items) {
      const p = `/flash/${d}/${it.name}`;
      if (!it.dir && !keep.has(p)) {
        await fs.remove(p);
        removed++;
      }
    }
  }
  const st = (await fs.readJson("/flash/.launcher.json")) || {};
  if (todo.length || removed || st.version !== listing.version || (st.debug || false) !== debug) {
    await fs.writeJson("/flash/.launcher.json", { version: listing.version, debug });
  }
  if (todo.length || removed) {
    ui.log(`ランチャーを更新しました (${listing.version})`);
    ui.log("（終わって再起動すると新しくなります）");
  } else {
    ui.log(`ランチャーは最新です (${listing.version})`);
  }
}

async function syncApp(fs, ui, base, app, debug) {
  const d = "/sd/apps/" + app.id;
  const state = (await fs.readJson(d + "/.sync.json")) || {};
  const old = state.files || {};
  const list = (debug && app.debug_files) || app.files;
  const next = {};
  for (const f of list) next[f.path] = f.sha256;
  // .mpy で配られているモジュールの .py が残っていると import でそちらが先に使われるので消す
  const shadows = list
    .filter((f) => f.path.endsWith(".mpy") && !(f.path.slice(0, -4) + ".py" in next))
    .map((f) => f.path.slice(0, -4) + ".py");
  const gone = Object.keys(old).filter((p) => !(p in next));
  const sizes = await fs.sizes([...list.map((f) => f.path), ...gone, ...shadows].map((p) => d + "/" + p));
  let changed = 0;
  for (const f of list) {
    const local = d + "/" + f.path;
    if (old[f.path] === f.sha256 && sizes[local] != null) continue;
    const data = await fetchChecked(base + "apps/" + app.id + "/" + f.path, f.sha256);
    await writeWithProgress(fs, ui, local, data, `${app.name}: ${f.path}`);
    changed++;
  }
  for (const p of [...gone, ...shadows]) {
    if (sizes[d + "/" + p] != null) {
      await fs.remove(d + "/" + p);
      changed++;
    }
  }
  const same =
    state.version === app.version &&
    Object.keys(old).length === list.length &&
    list.every((f) => old[f.path] === f.sha256);
  if (changed || !same) await fs.writeJson(d + "/.sync.json", { version: app.version, files: next });
  return changed;
}

async function syncFonts(fs, ui, base) {
  const FONTS = "/sd/fonts";
  const wanted = (await fs.readJson(FONTS + "/wanted.json")) || [];
  const need = new Set(wanted);
  for (const n of await fs.execJson(SCAN_BOOKS + "_j(sorted(_bk('/sd/books', set(), 0)))", 300000)) need.add(n);
  const state = (await fs.readJson(FONTS + "/.sync.json")) || {};
  const present = new Set();
  try {
    for (const it of await fs.list(FONTS)) if (!it.dir) present.add(it.name);
  } catch (e) {
    /* まだ無い */
  }
  for (const n of present) if (n.endsWith(".vlw")) need.add(n);
  if (!need.size) return;
  ui.log("共通フォントを確認中…");
  let index;
  try {
    index = await fetchJson(base + "fonts/index.json");
  } catch (e) {
    ui.log("共通フォントの一覧がありません（配信元に置かれていません）");
    return;
  }
  const files = Object.fromEntries(index.fonts.map((f) => [f.file, f]));
  let got = 0;
  for (const name of [...need].sort()) {
    const f = files[name];
    if (!f) {
      if (wanted.includes(name)) ui.log("配信元にありません: " + name);
      continue;
    }
    if (state[name] === f.sha256 && present.has(name)) continue;
    ui.log(`フォント ${name} (${human(f.bytes)})`);
    try {
      const data = await fetchChecked(base + "fonts/" + name, f.sha256);
      await writeWithProgress(fs, ui, FONTS + "/" + name, data, "フォント: " + name);
    } catch (e) {
      if (!fs.connected) throw e;
      ui.log(`失敗 ${name}: ${why(e)}`);
      continue;
    }
    present.add(name);
    state[name] = f.sha256;
    await fs.writeJson(FONTS + "/.sync.json", state);
    got++;
  }
  // 取れたものと、配信元に無いもの（待っても取れない）は、もう書いておかない
  const left = wanted.filter((n) => files[n] && !present.has(n));
  if (left.length !== wanted.length) {
    if (left.length) await fs.writeJson(FONTS + "/wanted.json", left);
    else await fs.remove(FONTS + "/wanted.json");
  }
  ui.log(got ? `共通フォント: 取得 ${got}` : "共通フォントは最新です");
}

// 端末の時計を PC の時刻に合わせる（アプリ同期が配信元の Date ヘッダーで合わせるのと同じ記録を残す）
export async function setClock(fs) {
  const t = new Date();
  const parts = [t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate(), t.getUTCHours(), t.getUTCMinutes(), t.getUTCSeconds()];
  return fs.exec(`
import time, machine
_u = time.mktime((${parts.join(", ")}, 0, 0))
_t = time.gmtime(_u)
machine.RTC().datetime((_t[0], _t[1], _t[2], _t[6], _t[3], _t[4], _t[5], 0))
try:
    import esp32
    _n = esp32.NVS('m5launcher')
    _n.set_blob('clock', str(_u).encode())
    _n.commit()
except Exception:
    pass
`);
}

// ================================================================ Actions の run から

/** 「123456」や run の URL（…/actions/runs/123456/job/…）から run ID を取り出す。空なら null。 */
export function parseRun(text) {
  text = (text || "").trim();
  if (!text) return null;
  const m = text.match(/\/actions\/runs\/(\d+)/) || text.match(/^(\d+)$/);
  if (!m) throw new Error("run ID は数字か、Actions の run の URL にしてください: " + text);
  return m[1];
}

// run を中継する受け取り箱（端末の /config/inbox.json の server。無ければいつもの受け取り箱）
async function runServer(fs) {
  const conf = (fs && fs.sd && (await fs.readJson(INBOX_CONF))) || {};
  return (conf.server || DEFAULT_SERVER).replace(/\/?$/, "/");
}

/** 同期に使える run（artifact が残っているもの）の一覧。新しい順。端末は読まない（ほかの操作とぶつからないよう）ので、いつもの受け取り箱に聞く。 */
export async function listRuns() {
  const r = await get(DEFAULT_SERVER + "api/runs", { cache: "no-store" });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data.runs;
}

// 受け取り箱の Worker はエラーを {"error": …} で返すので、それを見せる
async function runError(url) {
  try {
    const r = await get(url, { cache: "no-store" });
    if (r.ok) return null;
    return (await r.json()).error || `HTTP ${r.status}`;
  } catch (e) {
    return why(e);
  }
}

// opts: { fonts: 共通フォントも取る, run: Actions の run ID（Pages の代わりにその run のビルドを入れる） }
export async function syncApps(fs, ui, opts = {}) {
  const conf = (fs.sd && (await fs.readJson("/sd/config/launcher.json"))) || {};
  const repo = (conf.repo || DEFAULT_REPO).replace(/\/?$/, "/");
  let base = repo;
  if (opts.run) {
    base = (await runServer(fs)) + "api/runs/" + opts.run + "/";
    const err = await runError(base);
    if (err) throw new Error("run " + opts.run + ": " + err);
    ui.log(`配信元: run ${opts.run}（${base}）`);
    ui.log("（いつもの配信元に戻すときは、run ID を空にしてもう一度アプリ同期してください）");
  } else {
    ui.log("配信元: " + base);
  }
  const debug = conf.debug === true;
  if (debug) ui.log("デバッグモード: .py を入れます");

  try {
    await setClock(fs);
    ui.log("時計を PC の時刻に合わせました");
  } catch (e) {
    ui.log("時計を合わせられませんでした: " + why(e));
  }

  try {
    await updateLauncher(fs, ui, base, debug);
  } catch (e) {
    if (!fs.connected) throw e;
    ui.log("ランチャーの更新に失敗: " + why(e));
  }

  if (!fs.sd) {
    ui.log("microSD が読めないので、アプリは同期しません");
    return;
  }
  if (fs.board !== "core2" && fs.board !== "paper") throw new Error("端末の種類が分かりません");

  ui.log("一覧を取得中…");
  const index = await fetchJson(base + "apps/index.json");
  const apps = index.apps.filter((a) => !a.devices || a.devices.includes(fs.board));
  let updated = 0;
  for (const app of apps) {
    try {
      if (await syncApp(fs, ui, base, app, debug)) {
        updated++;
        ui.log(`更新 ${app.name} (v${app.version ?? "?"})`);
      }
    } catch (e) {
      if (!fs.connected) throw e;
      ui.log(`失敗 ${app.name}: ${why(e)}`);
    }
  }

  // 同期で入れたアプリのうち、配信元から消えたもの・この端末で動かないものを消す
  const keep = new Set(apps.map((a) => a.id));
  let removed = 0;
  let dirs = [];
  try {
    dirs = (await fs.list("/sd/apps")).filter((it) => it.dir && !keep.has(it.name));
  } catch (e) {
    /* まだ無い */
  }
  const marks = await fs.sizes(dirs.map((it) => `/sd/apps/${it.name}/.sync.json`));
  for (const it of dirs) {
    if (marks[`/sd/apps/${it.name}/.sync.json`] == null) continue;
    await fs.remove("/sd/apps/" + it.name);
    removed++;
    ui.log("削除 " + it.name);
  }

  if (opts.fonts !== false) {
    try {
      await syncFonts(fs, ui, repo);
    } catch (e) {
      if (!fs.connected) throw e;
      ui.log("共通フォントの同期に失敗: " + why(e));
    }
  }
  ui.log(`完了: 更新 ${updated} / 削除 ${removed} / 全 ${apps.length}`);
}

// ================================================================ 受け取り箱

const INBOX_CONF = "/sd/config/inbox.json";
const INBOX_SEEN = "/sd/config/inbox_seen.json";
const INBOX_HASHES = "/sd/config/inbox_hashes.json";
const FETCH_MAX = 50;
const ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";

function luhnOk(text) {
  let total = 0;
  let factor = 1;
  for (let i = text.length - 1; i >= 0; i--) {
    const add = factor * ALPHABET.indexOf(text[i]);
    factor = factor === 2 ? 1 : 2;
    total += Math.floor(add / 32) + (add % 32);
  }
  return total % 32 === 0;
}

const validId = (t) => typeof t === "string" && /^[0-9A-HJKMNP-TV-Z]{12}$/.test(t) && luhnOk(t);

function newId() {
  const r = crypto.getRandomValues(new Uint8Array(11));
  const body = Array.from(r, (b) => ALPHABET[b % 32]).join("");
  for (const c of ALPHABET) if (luhnOk(body + c)) return body + c;
}

function randomText(n) {
  const chars = "abcdefghijklmnopqrstuvwxyz0123456789";
  return Array.from(crypto.getRandomValues(new Uint8Array(n)), (b) => chars[b % 36]).join("");
}

const BAD = '\\:*?"<>|';

function cleanPart(s) {
  s = Array.from(s, (c) => (BAD.includes(c) || c.charCodeAt(0) < 32 ? "_" : c))
    .join("")
    .trim();
  return s === "." || s === ".." ? "" : s;
}

// apps/inbox/main.py の dest_path と同じ。送る側が決めたフォルダも microSD の外へは出さない
function destPath(dest, d, name) {
  const parts = (dest + "/" + (d || "")).split("/").map(cleanPart).filter(Boolean);
  return "/sd/" + [...parts, cleanPart(name.split("/").pop()) || "file"].join("/");
}

function isBook(name) {
  const n = name.toLowerCase();
  const i = n.lastIndexOf(".m5b");
  if (i < 0) return false;
  const rest = n.slice(i + 4);
  return rest === "" || rest === "f" || /^\d+$/.test(rest);
}

function isPart(name) {
  const n = name.toLowerCase();
  const i = n.lastIndexOf(".m5b");
  if (i < 0) return false;
  const rest = n.slice(i + 4);
  return rest === "f" || /^\d+$/.test(rest);
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 回数制限（429）のときは少し待ってからやり直す
async function request(url, init, ui) {
  for (let i = 0; ; i++) {
    const r = await fetch(url, init);
    if (r.status !== 429 || i === 5) return r;
    ui.log("受け取り箱が混んでいるので、少し待ちます…");
    await sleep(10000 + i * 5000);
  }
}

async function api(ui, method, url, body, key) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (key) headers.Authorization = "Bearer " + key;
  const r = await request(url, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) }, ui);
  let data = null;
  try {
    data = await r.json();
  } catch {
    /* 本文が JSON でない */
  }
  if (!r.ok) throw new Error(`受け取り箱: ${(data && data.error) || "HTTP " + r.status}`);
  return data;
}

// ---------------------------------------------------------------- tar（pax 形式）

const pad512 = (n) => (512 - (n % 512)) % 512;
const ascii = (b, s, e) => String.fromCharCode(...b.subarray(s, e));

function parsePax(data) {
  const dec = new TextDecoder();
  const attrs = {};
  let p = 0;
  while (p < data.length) {
    const sp = data.indexOf(0x20, p);
    if (sp < 0) break;
    const n = parseInt(ascii(data, p, sp), 10);
    if (!(n > 0)) break;
    const rec = data.subarray(sp + 1, p + n - 1);
    const eq = rec.indexOf(0x3d);
    if (eq > 0) attrs[dec.decode(rec.subarray(0, eq))] = dec.decode(rec.subarray(eq + 1));
    p += n;
  }
  return attrs;
}

function* tarEntries(buf) {
  let p = 0;
  let pax = {};
  while (p + 512 <= buf.length) {
    const hdr = buf.subarray(p, p + 512);
    p += 512;
    if (hdr.every((b) => b === 0)) return;
    if (ascii(hdr, 257, 262) !== "ustar") throw new Error("受け取ったものが壊れています");
    const size = parseInt(ascii(hdr, 124, 136).split("\0")[0].trim() || "0", 8);
    const type = String.fromCharCode(hdr[156]);
    const data = buf.subarray(p, p + size);
    if (data.length < size) throw new Error("途中で切れました");
    p += size + pad512(size);
    if (type === "x") {
      pax = parsePax(data);
      continue;
    }
    yield { type, data, attrs: pax };
    pax = {};
  }
}

async function inflateRaw(data) {
  const s = new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(s).arrayBuffer());
}

// ---------------------------------------------------------------- 受け取り

export async function receiveInbox(fs, ui) {
  if (!fs.sd) throw new Error("microSD が読めません");
  let conf = (await fs.readJson(INBOX_CONF)) || {};
  if (!validId(conf.id) || !conf.key) {
    // 端末アプリと同じく、初めてなら端末 ID と受け取り鍵を作って書き足す
    conf = { ...conf, id: newId(), key: randomText(40) };
    await fs.writeJson(INBOX_CONF, conf);
    ui.log("端末 ID を作りました");
  }
  const server = (conf.server || DEFAULT_SERVER).replace(/\/?$/, "/");
  const dest = conf.dest || "/books";
  let name = conf.name || (fs.board === "paper" ? "M5Paper" : "M5Core2");
  const devBase = server + "api/devices/" + conf.id;
  const key = conf.key;
  ui.log(`端末 ID: ${conf.id.match(/.{4}/g).join("-")}（${name}）`);

  const reg = await api(ui, "POST", server + "api/devices", { id: conf.id, key, name, dest });
  if (reg && typeof reg.rename === "string" && reg.rename && reg.rename !== name) {
    // 送信ページで名前が変えられていた: 端末の設定に書いて覚え、覚えたことを受け取り箱に知らせる（apps/inbox/main.py と同じ）
    name = reg.rename;
    conf = { ...((await fs.readJson(INBOX_CONF)) || conf), name };
    await fs.writeJson(INBOX_CONF, conf);
    ui.log(`送信ページで変えた名前（${name}）を覚えました`);
    await api(ui, "POST", server + "api/devices", { id: conf.id, key, name, dest }).catch(() => {});
  }
  // このブラウザの送信ページにも、この端末を覚えておく（QR コードを読まなくても送れるように）
  if (!loadDevices().some((d) => d.id === conf.id)) rememberDevice({ id: conf.id, server, name });

  const seen = (await fs.readJson(INBOX_SEEN)) || {};
  for (const fid of Object.keys(seen).sort((a, b) => seen[a] - seen[b]).slice(0, -200)) delete seen[fid];
  const hashes = (await fs.readJson(INBOX_HASHES)) || {};
  const books = (hashes.files = hashes.files || {});

  const files = (await api(ui, "GET", devBase + "/files")).files || [];
  files.sort((a, b) => (isPart(a.name || "") ? 0 : 1) - (isPart(b.name || "") ? 0 : 1) || (a.t || 0) - (b.t || 0));
  // 管理者の鍵で送られたもの（root）は microSD の頭から（apps/inbox/main.py の file_dest と同じ）
  for (const f of files) f.path = destPath(f.root && conf.root !== false ? "" : dest, f.dir, f.name || f.fid);
  const sizes = await fs.sizes(files.filter((f) => books[f.path]).map((f) => f.path));

  const want = [];
  const done = []; // 箱から消す fid
  let same = 0;
  for (const f of files) {
    if (f.fid in seen) {
      done.push(f.fid); // 前に取り込んだのに、消せていなかったもの
      continue;
    }
    const rec = books[f.path];
    if (f.h && rec && rec[0] === f.h && sizes[f.path] === rec[1]) {
      same++;
      done.push(f.fid);
      continue;
    }
    want.push(f);
  }

  let got = 0;
  const onFile = async (f, data) => {
    await writeWithProgress(fs, ui, f.path, data, f.path.slice(3));
    got++;
    if (isBook(f.name || "")) books[f.path] = [await sha256hex(data), data.length];
    seen[f.fid] = f.t || 0;
    done.push(f.fid);
  };

  if (want.length) {
    const total = want.reduce((a, f) => a + (f.size || 0), 0);
    ui.log(`${want.length} 件（${human(total)}）を受け取ります`);
  }
  try {
    for (let i = 0; i < want.length; i += FETCH_MAX) {
      const batch = want.slice(i, i + FETCH_MAX);
      const byFid = new Map(batch.map((f) => [f.fid, f]));
      const r = await request(
        devBase + "/fetch",
        {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: "Bearer " + key },
          body: JSON.stringify({ fids: batch.map((f) => f.fid), inflate: true }),
        },
        ui,
      );
      if (r.status === 404 || r.status === 405) {
        // fetch の無い古い受け取り箱: 1 ファイルずつ
        for (const f of want.slice(i)) {
          ui.log(`↓ ${f.path.slice(3)} (${human(f.size)})`);
          const g = await request(devBase + "/files/" + f.fid, { headers: { Authorization: "Bearer " + key } }, ui);
          if (g.status === 404) {
            ui.log("  （もうありません）");
            seen[f.fid] = f.t || 0;
            done.push(f.fid);
            continue;
          }
          if (!g.ok) throw new Error("受け取り箱: HTTP " + g.status);
          await onFile(f, new Uint8Array(await g.arrayBuffer()));
        }
        break;
      }
      if (!r.ok) {
        let msg = "";
        try {
          msg = (await r.json()).error || "";
        } catch {
          /* JSON でない */
        }
        throw new Error(`受け取り箱: ${msg || "HTTP " + r.status}`);
      }
      ui.log(`箱から取ってきています…（${batch.length} 件）`);
      const buf = new Uint8Array(await r.arrayBuffer());
      for (const e of tarEntries(buf)) {
        const f = byFid.get(e.attrs["M5.fid"]);
        if ((e.type !== "0" && e.type !== "\0") || !f) continue;
        const data = e.attrs["M5.z"] === "1" ? await inflateRaw(e.data) : e.data;
        if ((f.h && (await sha256hex(data)) !== f.h) || (f.size != null && data.length !== f.size)) {
          ui.log(`${f.path.slice(3)}: 中身が合わないので捨てました`);
          seen[f.fid] = f.t || 0;
          done.push(f.fid);
          continue;
        }
        ui.log(`↓ ${f.path.slice(3)} (${human(data.length)})`);
        await onFile(f, data);
      }
    }
  } finally {
    // 途中で切れても、取り込めた分は記録して箱から消す
    if (fs.connected) {
      await fs.writeJson(INBOX_SEEN, seen).catch(() => {});
      await fs.writeJson(INBOX_HASHES, hashes).catch(() => {});
    }
    for (let i = 0; i < done.length; i += FETCH_MAX) {
      await api(ui, "POST", devBase + "/received", { fids: done.slice(i, i + FETCH_MAX) }, key).catch((e) =>
        console.warn("received:", e),
      );
    }
  }
  const missing = want.filter((f) => !(f.fid in seen)).length;
  if (missing) ui.log(`（${missing} 件は箱に見当たらなかったので、次に回します）`);

  try {
    await report(fs, ui, devBase, key, dest, hashes);
  } catch (e) {
    console.warn("have:", e); // 知らせられなくても受け取りはできている
  }
  ui.log(`受け取り ${got} 件` + (same ? `（同じものがあった ${same} 件は受け取りませんでした）` : ""));
  return got;
}

// 持っている本を受け取り箱に知らせる（apps/inbox/main.py の report と同じ）
async function report(fs, ui, devBase, key, dest, hashes) {
  const books = hashes.files;
  const prefix = destPath(dest, null, "x").slice(0, -1);
  const sizes = await fs.sizes(Object.keys(books));
  const have = {};
  for (const [path, rec] of Object.entries(books)) {
    if (sizes[path] !== rec[1]) delete books[path];
    else if (path.startsWith(prefix)) have[path.slice(prefix.length)] = rec[0];
  }
  const body = { files: have };
  const sig = await sha256hex(new TextEncoder().encode(JSON.stringify(body)));
  if (hashes.sent === sig) return;
  await api(ui, "PUT", devBase + "/have", body, key);
  hashes.sent = sig;
  await fs.writeJson(INBOX_HASHES, hashes);
}
