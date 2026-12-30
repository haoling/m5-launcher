// 手書きノート（Kindle）と Google ドライブの中継（Google Apps Script）。使い方は README の「Google ドライブと同期する」。
//
// はじめて開いたときに、マイドライブに「手書きノート」フォルダと、Kindle に渡す設定 inkcloud.json（この中継の URL と鍵）を
// 作る。Kindle はこの中継だけを呼び、「手書きノート」フォルダの中しか読み書きできない。
//
// POST の本文は JSON（鍵は URL に入れない）。返事も JSON。path はフォルダの中の「名前」か「フォルダ/名前」
//   {key, op: "list"}                    → {files: {path: {v, id}}}   v は版（変わると違う文字になる）
//   {key, op: "get", path}               → {v, data: base64}
//   {key, op: "put", path, base, data}   → {v}。いまの版が base（新しく作るなら ""）と違えば、書かずに {conflict: いまの版}。
//                                           base が "*" なら確かめずに書く
// 上書きした前の版は、Google ドライブの「版の管理」かゴミ箱に残る。

const FOLDER = "手書きノート";
const CONF = "inkcloud.json";
const NAME_RE = /\.(xopp|jpg)$/i;

function doGet() {
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const props = PropertiesService.getScriptProperties();
    if (props.getProperty("key")) {
      return page_("設定は済んでいます。",
        "Kindle に渡す設定を作り直すときは、Apps Script の画面で resetKey を実行してから、もう一度このページを開いてください。");
    }
    const key = Utilities.getUuid().replace(/-/g, "") + Utilities.getUuid().replace(/-/g, "");
    const folder = dir_(DriveApp.getRootFolder(), FOLDER, true);
    // 鍵はこのページには出さない（ドライブを見られる人＝本人にだけ渡る）
    DriveApp.createFile(CONF, JSON.stringify({ url: ScriptApp.getService().getUrl(), key: key }), "application/json");
    props.setProperties({ folder: folder.getId(), key: key });
    return page_("できました。",
      "マイドライブに「" + FOLDER + "」フォルダと " + CONF + " を作りました。" + CONF + " を Kindle に送ってください。");
  } finally {
    lock.releaseLock();
  }
}

// 鍵を捨てる（Kindle をなくしたときなど）。このあとウェブアプリの URL を開くと、新しい inkcloud.json ができる
function resetKey() {
  PropertiesService.getScriptProperties().deleteProperty("key");
}

function doPost(e) {
  let out;
  try {
    out = handle_(JSON.parse(e.postData.contents));
  } catch (err) {
    out = { error: String((err && err.message) || err) };
  }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

function handle_(q) {
  const props = PropertiesService.getScriptProperties();
  const key = props.getProperty("key");
  if (!key || q.key !== key) return { error: "key" };
  const root = DriveApp.getFolderById(props.getProperty("folder"));
  if (q.op === "list") return { files: list_(root) };
  const at = split_(q.path);
  if (q.op === "get") {
    const dir = dir_(root, at.dir, false);
    const f = dir && file_(dir, at.name);
    if (!f) return { error: "not found" };
    const v = version_(f); // 中身より先に取る（読んでいる間に変わったら、次に新しい版として見つかる）
    return { v: v, data: Utilities.base64Encode(f.getBlob().getBytes()) };
  }
  if (q.op === "put") {
    const lock = LockService.getScriptLock();
    lock.waitLock(20000);
    try {
      const dir = dir_(root, at.dir, true);
      const old = file_(dir, at.name);
      const now = old ? version_(old) : "";
      if (q.base !== "*" && q.base !== now) return { conflict: now };
      const bytes = Utilities.base64Decode(q.data);
      // 文字のファイルは中身だけ差し替える（同じファイルのまま、前の版も残る）。DriveApp は、文字でないものと
      // 10 MB を超えるものを差し替えられないので、新しく作って前のものをゴミ箱へ
      const gz = bytes.length > 1 && bytes[0] === 0x1f && (bytes[1] & 0xff) === 0x8b; // Xournal++ が保存したもの
      if (old && !gz && /\.xopp$/i.test(at.name) && bytes.length < 9000000) {
        old.setContent(Utilities.newBlob(bytes).getDataAsString("UTF-8"));
      } else {
        dir.createFile(Utilities.newBlob(bytes, /\.jpg$/i.test(at.name) ? "image/jpeg" : "application/x-xopp", at.name));
        if (old) old.setTrashed(true);
      }
      return { v: version_(file_(dir, at.name)) };
    } finally {
      lock.releaseLock();
    }
  }
  return { error: "op" };
}

function split_(path) {
  const p = String(path || "").split("/");
  const name = p.pop();
  if (p.length > 1 || !NAME_RE.test(name) || p.some((d) => !d || d.startsWith("."))) throw new Error("path");
  return { dir: p[0] || "", name: name };
}

function dir_(root, name, create) {
  if (!name) return root;
  for (const it = root.getFoldersByName(name); it.hasNext(); ) {
    const d = it.next();
    if (!d.isTrashed()) return d;
  }
  return create ? root.createFolder(name) : null;
}

// ドライブは同じ名前のファイルを並べて置けるので、新しい方を使う。ゴミ箱のものは使わない
function newer_(a, b) {
  if (b.isTrashed()) return a;
  return !a || b.getLastUpdated().getTime() > a.getLastUpdated().getTime() ? b : a;
}

function file_(dir, name) {
  let f = null;
  for (const it = dir.getFilesByName(name); it.hasNext(); ) f = newer_(f, it.next());
  return f;
}

function version_(f) {
  return f.getLastUpdated().getTime() + "-" + f.getSize();
}

function list_(root) {
  const found = {};
  const walk = (dir, prefix) => {
    for (const it = dir.getFiles(); it.hasNext(); ) {
      const f = it.next();
      const p = prefix + f.getName();
      const n = NAME_RE.test(p) && newer_(found[p], f);
      if (n) found[p] = n;
    }
  };
  walk(root, "");
  for (const it = root.getFolders(); it.hasNext(); ) {
    const d = it.next();
    if (!d.isTrashed()) walk(d, d.getName() + "/");
  }
  const out = {};
  for (const p in found) out[p] = { v: version_(found[p]), id: found[p].getId() };
  return out;
}

function page_(title, text) {
  return HtmlService.createHtmlOutput("<h2>" + title + "</h2><p>" + text + "</p>").setTitle("手書きノートの同期");
}
