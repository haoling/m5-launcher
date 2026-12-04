// ブラウザから USB シリアル（Web Serial）経由で、端末の /flash にあるランチャーを書き換える。
// tools/push.sh launcher と同じことを、MicroPython の raw REPL を使って行う。
//
// 流れ:
//   1. Ctrl-C で動いているランチャー・アプリを止め、Ctrl-A で raw REPL に入る
//   2. device/files.json のファイルを「<名前>.tmp」として書き込み、端末側で sha256 を確かめる
//   3. すべて揃ったら本来の名前に置き換え、一覧に無い古いファイルを消して再起動する
//
// 途中で失敗しても、置き換え前なら元のランチャーはそのまま残る。

const enc = new TextEncoder();
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class RawRepl {
  // readable / writable は Web Streams（SerialPort の readable / writable と同じもの）
  constructor(readable, writable) {
    this.buf = "";
    this.closed = false;
    this.wake = null;
    this.pace = 10; // 256 バイトごとに待つ時間（ms）。raw-paste が使えないときだけ効く
    this.paste = null; // raw-paste モードが使えるか（null: まだ分からない）
    this.reader = readable.getReader();
    this.writer = writable.getWriter();
    this._pump();
  }

  async _pump() {
    try {
      for (;;) {
        const { value, done } = await this.reader.read();
        if (done) break;
        let s = "";
        for (const b of value) s += String.fromCharCode(b);
        this.buf += s;
        this._notify();
      }
    } catch (e) {
      this.error = e;
    }
    this.closed = true;
    this._notify();
  }

  _notify() {
    const w = this.wake;
    this.wake = null;
    if (w) w();
  }

  // 端末の受信バッファがあふれないよう、少しずつ送る（mpremote と同じやり方）
  async write(s) {
    const data = enc.encode(s);
    for (let i = 0; i < data.length; i += 256) {
      await this.writer.write(data.subarray(i, i + 256));
      if (data.length > 256 && this.pace) await sleep(this.pace);
    }
  }

  async readUntil(marker, timeoutMs) {
    const end = Date.now() + timeoutMs;
    for (;;) {
      const i = this.buf.indexOf(marker);
      if (i >= 0) {
        const out = this.buf.slice(0, i);
        this.buf = this.buf.slice(i + marker.length);
        return out;
      }
      if (this.closed) throw new Error("シリアルが切れました");
      const left = end - Date.now();
      if (left <= 0) throw new Error("端末から応答がありません");
      await new Promise((r) => {
        this.wake = r;
        setTimeout(r, left);
      });
    }
  }

  async enter(tries = 15) {
    for (let i = 0; i < tries; i++) {
      await this.write("\r\x03\x03");
      await sleep(150);
      this.buf = "";
      await this.write("\x01");
      try {
        await this.readUntil("raw REPL; CTRL-B to exit\r\n>", 800);
        return;
      } catch (e) {
        if (this.closed) throw e;
      }
    }
    throw new Error("REPL に入れませんでした（他のソフトがポートを使っていないか確認してください）");
  }

  // markers のどれかが来るまで待ち、来たものを返す。consume に無いものは読まずに残す
  async waitAny(markers, consume, timeoutMs) {
    const end = Date.now() + timeoutMs;
    for (;;) {
      let best = -1;
      let which = null;
      for (const m of markers) {
        const i = this.buf.indexOf(m);
        if (i >= 0 && (best < 0 || i < best)) {
          best = i;
          which = m;
        }
      }
      if (which !== null) {
        if (consume.includes(which)) this.buf = this.buf.slice(best + which.length);
        return which;
      }
      if (this.closed) throw new Error("シリアルが切れました");
      const left = end - Date.now();
      if (left <= 0) return null;
      await new Promise((r) => {
        this.wake = r;
        setTimeout(r, left);
      });
    }
  }

  // n 文字（バイト）をそのまま読む
  async readN(n, timeoutMs) {
    const end = Date.now() + timeoutMs;
    while (this.buf.length < n) {
      if (this.closed) throw new Error("シリアルが切れました");
      const left = end - Date.now();
      if (left <= 0) throw new Error("端末から応答がありません");
      await new Promise((r) => {
        this.wake = r;
        setTimeout(r, left);
      });
    }
    const out = this.buf.slice(0, n);
    this.buf = this.buf.slice(n);
    return out;
  }

  // raw-paste モード（MicroPython 1.14 から。mpremote と同じ）でコードを送る。端末が受け取れた分だけ
  // 合図（\x01）を返すので、速い通信速度でも端末の受信バッファがあふれない。
  // 使えない端末なら false を返す（そのときは raw REPL のまま、ふつうに送れる状態に戻っている）
  async _pasteWrite(code) {
    if (this.paste === false) return false;
    await this.write("\x05A\x01");
    const head = await this.readN(2, 3000);
    if (head === "R\x00") {
      this.paste = false; // 分かるが使えない。raw REPL のまま
      return false;
    }
    if (head !== "R\x01") {
      // raw-paste を知らない端末: \x01 で raw REPL に入り直している
      this.paste = false;
      await this.readUntil("raw REPL; CTRL-B to exit\r\n>", 3000);
      return false;
    }
    this.paste = true;
    const w = await this.readN(2, 3000);
    const win = w.charCodeAt(0) | (w.charCodeAt(1) << 8);
    const data = enc.encode(code);
    let remain = win;
    let i = 0;
    while (i < data.length) {
      while (remain === 0 || this.buf.length) {
        const c = await this.readN(1, 10000);
        if (c === "\x01") remain += win;
        else if (c === "\x04") {
          await this.writer.write(enc.encode("\x04")); // 端末が受け取りをやめた
          throw new Error("端末がコードの受け取りを止めました");
        } else throw new Error("raw-paste の途中で思わぬ応答がありました: " + c.charCodeAt(0));
      }
      const n = Math.min(remain, data.length - i);
      await this.writer.write(data.subarray(i, i + n));
      remain -= n;
      i += n;
    }
    await this.writer.write(enc.encode("\x04"));
    await this.readUntil("\x04", 10000); // 受け取り終わりの返事
    return true;
  }

  // コードを送って実行を始める（終わるのは待たない）
  async _start(code) {
    if (!(await this._pasteWrite(code))) {
      await this.write(code);
      await this.write("\x04");
      await this.readUntil("OK", 3000);
    }
  }

  // コードを実行して、標準出力を返す。例外が出たら Error にする
  async exec(code, timeoutMs = 20000) {
    await this._start(code);
    return this._finish(timeoutMs);
  }

  // コードを実行し、その間 talk() で端末とじかにやりとりする（バイナリを送るときなど）。
  // talk() が終わったら、ふつうの exec と同じく標準出力を返す
  async execTalk(code, talk, timeoutMs = 20000) {
    await this._start(code);
    await talk();
    return this._finish(timeoutMs);
  }

  async _finish(timeoutMs) {
    const out = await this.readUntil("\x04", timeoutMs);
    const err = await this.readUntil("\x04", 3000);
    await this.readUntil(">", 3000);
    if (err.trim()) throw new Error(err.trim());
    return out;
  }

  // 返事を待たずに送る（再起動など）
  async send(code) {
    await this.write(code + "\x04");
  }

  async release() {
    try {
      await this.reader.cancel();
    } catch (e) {
      /* 閉じ済み */
    }
    this.reader.releaseLock();
    this.writer.releaseLock();
  }
}

export function toBase64(bytes) {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s);
}

const py = (s) => JSON.stringify(s); // ASCII のパスだけなので JSON 文字列はそのまま Python の文字列になる

const HELPERS = `
import os, binascii, hashlib
def _mk(p):
    try:
        os.mkdir(p)
    except OSError:
        pass
def _sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        while True:
            b = f.read(1024)
            if not b:
                break
            h.update(b)
    print(binascii.hexlify(h.digest()).decode())
def _mv(a, b):
    try:
        os.remove(b)
    except OSError:
        pass
    os.rename(a, b)
def _clean(d, keep):
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        p = d + '/' + n
        if p not in keep and not os.stat(p)[0] & 0x4000:
            os.remove(p)
            print(p)
`;

// root: 端末側の置き場所（既定 /flash）
// fetchFile(path) -> Uint8Array、log(text) は進み具合の表示
export async function updateLauncher(repl, listing, fetchFile, log, root = "/flash") {
  log("端末に接続中…");
  await repl.enter();
  await repl.exec(HELPERS);

  const dirs = new Set();
  for (const f of listing.files) {
    const parts = f.path.split("/").slice(0, -1);
    for (let i = 1; i <= parts.length; i++) dirs.add(root + "/" + parts.slice(0, i).join("/"));
  }
  for (const d of [...dirs].sort()) await repl.exec(`_mk(${py(d)})`);

  for (const f of listing.files) {
    log(`書き込み中: ${f.path}`);
    const data = await fetchFile(f.path);
    const tmp = `${root}/${f.path}.tmp`;
    await repl.exec(`_f = open(${py(tmp)}, 'wb')`);
    for (let i = 0; i < data.length; i += 768) {
      await repl.exec(`_f.write(binascii.a2b_base64(${py(toBase64(data.subarray(i, i + 768)))}))`);
    }
    await repl.exec("_f.close()");
    const got = (await repl.exec(`_sha(${py(tmp)})`)).trim();
    if (got !== f.sha256) throw new Error(`${f.path} の中身が一致しません（もう一度試してください）`);
  }

  log("置き換え中…");
  for (const f of listing.files) {
    await repl.exec(`_mv(${py(`${root}/${f.path}.tmp`)}, ${py(`${root}/${f.path}`)})`);
  }
  const keep = listing.files.map((f) => `${root}/${f.path}`);
  for (const d of listing.clean || []) {
    const removed = (await repl.exec(`_clean(${py(`${root}/${d}`)}, ${py(keep)})`)).trim();
    if (removed) log("削除: " + removed.split(/\r?\n/).join(", "));
  }
}

export async function rebootDevice(repl) {
  await repl.send("import machine\nmachine.reset()");
  await sleep(300);
}

// microSD を /sd に用意する（ランチャーが付けていればそのまま、無ければ付ける）。
// ピンは device/installer.py の _SD_PINS と同じ
const SD_MOUNT = `
import os
def _sd():
    if 'sd' in os.listdir('/'):
        return True
    import M5, machine
    b = M5.getBoard()
    if b == M5.BOARD.M5StackCore2:
        pins = dict(sck=18, miso=38, mosi=23, cs=4)
    elif b == M5.BOARD.M5Paper:
        pins = dict(sck=14, miso=13, mosi=12, cs=4)
    else:
        return False
    for slot in (2, 3):
        try:
            os.mount(machine.SDCard(slot=slot, width=1, freq=20000000, **pins), '/sd')
            return True
        except Exception:
            pass
    return False
print(_sd())
`;

export async function ensureSd(repl) {
  const ok = (await repl.exec(SD_MOUNT)).trim();
  if (ok !== "True") throw new Error("microSD が見つかりません（挿さっているか確かめてください）");
}

// microSD のファイルを書き込む。path は /sd から始める（例: /sd/config/wifi.json）
export async function writeSdFile(repl, path, data, log) {
  log("端末に接続中…");
  await repl.enter();
  await repl.exec(HELPERS);
  await ensureSd(repl);
  const parts = path.split("/").slice(1, -1); // ["sd", "config"]
  for (let i = 2; i <= parts.length; i++) await repl.exec(`_mk(${py("/" + parts.slice(0, i).join("/"))})`);
  log(`書き込み中: ${path}`);
  const tmp = path + ".tmp";
  await repl.exec(`_f = open(${py(tmp)}, 'wb')`);
  for (let i = 0; i < data.length; i += 768) {
    await repl.exec(`_f.write(binascii.a2b_base64(${py(toBase64(data.subarray(i, i + 768)))}))`);
  }
  await repl.exec("_f.close()");
  const want = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", data)))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  const got = (await repl.exec(`_sha(${py(tmp)})`)).trim();
  if (got !== want) throw new Error("書き込んだ中身が一致しません（もう一度試してください）");
  await repl.exec(`_mv(${py(tmp)}, ${py(path)})`);
}

// microSD のファイルを読む。無ければ null
export async function readSdFile(repl, path, log) {
  log("端末に接続中…");
  await repl.enter();
  await repl.exec(HELPERS);
  await ensureSd(repl);
  const out = (
    await repl.exec(
      `try:\n    _f = open(${py(path)}, 'rb')\nexcept OSError:\n    print('-')\nelse:\n    print(binascii.b2a_base64(_f.read()).decode().strip())\n    _f.close()\n`,
    )
  ).trim();
  if (out === "-") return null;
  const bin = atob(out.replace(/\s+/g, ""));
  return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}
