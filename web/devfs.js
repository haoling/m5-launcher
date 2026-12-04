// USB シリアル（Web Serial）でつないだ端末のファイルを、MicroPython の raw REPL 経由で読み書きする。
// files.html（ファイルの読み書き）が使う。つなぎ方そのもの（RawRepl）は flash-update.js にある。
//
// 端末側には、つないだときに小さな関数（_ls・_rd など）を一度だけ送っておき、あとはそれを呼ぶ。
// ファイルの中身は base64 にしてやりとりする。書き込むときは「<名前>.tmp」に書いて sha256 を
// 確かめてから本来の名前に置き換えるので、途中で切れても元のファイルは残る。

import { RawRepl, toBase64, ensureSd, rebootDevice } from "./flash-update.js";

// 1 回に送る・受け取る量（base64 にする前のバイト数）。速い通信速度のときは大きくする
const CHUNKS = { slow: [2048, 6144], fast: [6144, 12288] };

// 速いつなぎ方。MicroPython の REPL は 115200 bps なので、つないだ後に端末の UART0（REPL）の
// レジスタ（UART_CLKDIV_REG と UART_CONF0_REG）だけを書き換えて、ブラウザも同じ速さで開き直す。
// UART を作り直す（machine.UART(0)）と REPL の受信が外れることがあるので、レジスタだけを触る。
// ESP32 の MicroPython は、REPL の UART の時計に REF_TICK（1 MHz。CPU の周波数が変わっても速さが
// 変わらない）を使っていることがある。1 MHz では 921600 bps を作れないので、そのときは時計を APB
// （80 MHz）に切り替える（UART_CONF0_REG の bit 27 = UART_TICK_REF_ALWAYS_ON。1 で APB）。
// 書き込みページのファーム書き込みも 921600 bps なので、USB シリアルの変換チップまでは通る。
// 再起動すれば 115200 bps に戻る。止めたまま切るときは、切る直前に戻しておく。
export const FAST_BAUD = 921600;
const SLOW_BAUD = 115200;
const UART0_CLKDIV = 0x3ff40014; // ESP32 の UART0 の UART_CLKDIV_REG（[19:0] 整数部・[23:20] 小数部 1/16）
const UART0_CONF0 = 0x3ff40020; // ESP32 の UART0 の UART_CONF0_REG
const UART0_FIFO_AHB = 0x60000000; // ESP32 の UART0 の UART_FIFO_REG（AHB 側。DPORT 側から書くと欠けることがある）
const UART0_STATUS = 0x3ff4001c; // ESP32 の UART0 の UART_STATUS_REG（[23:16] が送信 FIFO に残っているバイト数）
const TICK_APB = 1 << 27; // UART_TICK_REF_ALWAYS_ON（1: APB、0: REF_TICK）
const APB_HZ = 80e6;
const BAUD_HELPERS = `
import machine, time
def _setb(d, c, wait=30):
    time.sleep_ms(wait)
    machine.mem32[${UART0_CONF0}] = c
    machine.mem32[${UART0_CLKDIV}] = d
def _bauds_back(d, c):
    global _btm
    _btm = machine.Timer(3)
    _btm.init(mode=machine.Timer.ONE_SHOT, period=300, callback=lambda t: _setb(d, c, 0))
print(machine.mem32[${UART0_CLKDIV}] & 0xffffff, machine.mem32[${UART0_CONF0}] & 0xffffffff)
`;

// 今のレジスタ（115200 bps のときのもの）から、baud にするときの値 {div, conf} を出す。
// おかしければ理由の文字列を返す
function uartFor(div, conf, baud) {
  const d16 = (div & 0xfffff) * 16 + ((div >> 20) & 0xf);
  const clk = (d16 * SLOW_BAUD) / 16; // 今の UART の時計
  const apb = (conf & TICK_APB) !== 0;
  let newConf = conf;
  if (apb && clk > 40e6 && clk < 81e6) {
    // APB のまま（ふつうは 80 MHz）
  } else if (!apb && clk > 0.9e6 && clk < 1.1e6) {
    newConf = (conf | TICK_APB) >>> 0; // REF_TICK（1 MHz）から APB（80 MHz）へ
  } else {
    return `UART の設定が思ったものと違います: CLKDIV=0x${div.toString(16)} CONF0=0x${conf.toString(16)}`;
  }
  const n16 = Math.round(((newConf === conf ? clk : APB_HZ) * 16) / baud);
  if (n16 < 16 * 16) return `分周の値が小さすぎます: ${n16}`;
  return { div: ((n16 & 0xf) << 20) | (n16 >> 4), conf: newConf };
}

// 生のバイト列で受け取る（DeviceFs._writeBlocks）。窓の入れ物は先に確保し、gc.collect() も先に済ませて、
// 読んでいる間はメモリを確保しない（ガベージコレクションで止まると、受信バッファ（数百バイト）があふれる）。
// データに 0x03 が入っていても止まらないよう、読んでいる間は Ctrl-C を切る
const RX_HELPERS = `
import sys, gc, micropython, time
def _rxf(p, total, bs):
    buf = bytearray(max(1, min(bs, total)))
    mv = memoryview(buf)
    h = hashlib.sha256()
    inp = sys.stdin.buffer
    got = 0
    with open(p, 'wb') as f:
        gc.collect()
        micropython.kbd_intr(-1)
        try:
            while got < total:
                n = min(len(buf), total - got)
                part = mv[:n]
                sys.stdout.write('\x06')
                inp.readinto(part)
                f.write(part)
                h.update(part)
                got += n
        finally:
            micropython.kbd_intr(3)
    print(binascii.hexlify(h.digest()).decode())
# 実機で測ると、標準出力（sys.stdout.buffer.write）は 1 バイトに 85 µs ほど（115200 bps の 1 バイト分）
# かかり、921600 bps でも 1 秒に 12 KB ほどしか出なかった。読み出しのときは標準出力を通さず、UART0 の
# 送信 FIFO（ESP32 の errata に従い、FIFO は AHB 側の 0x60000000 から書く）にじかに書く。
# viper の使えないファームでは _txraw は None になり、標準出力で書く
try:
    exec('''
@micropython.viper
def _txraw(buf, n: int) -> int:
    p = ptr8(buf)
    fifo = ptr32(${UART0_FIFO_AHB})
    st = ptr32(${UART0_STATUS})
    i = 0
    w = 0
    while i < n:
        if ((st[0] >> 16) & 0xff) < 120:
            fifo[0] = p[i]
            i += 1
        else:
            w += 1
    return w
''')
except Exception:
    _txraw = None
def _txf(p, total, fifo=0):
    buf = bytearray(4096)
    mv = memoryview(buf)
    h = hashlib.sha256()
    out = sys.stdout.buffer
    sent = 0
    real = 0
    tr = tw = tf = calls = spins = 0
    t0 = time.ticks_us()
    if fifo:
        import machine
        m32 = machine.mem32
    with open(p, 'rb') as f:
        while sent < total:
            n = min(4096, total - sent)
            a = time.ticks_us()
            k = f.readinto(mv[:n]) or 0
            if k < n:
                mv[k:n] = bytes(n - k)
            b = time.ticks_us()
            tr += time.ticks_diff(b, a)
            if fifo and _txraw:
                # 標準出力を通さず、UART0 の送信 FIFO にじかに書く（viper）
                spins += _txraw(buf, n)
                calls += 1
            elif fifo:
                # 1 回に 20 バイトまで、送信 FIFO（128 バイト）の空いている分だけ書く。
                # MicroPython は 20 バイトを超えて出すと GIL を手放し、そのたびに 1 tick（10 ms）取られる。
                # FIFO が一杯でも 1 tick 眠るので、空きも見る
                j = 0
                while j < n:
                    if 128 - ((m32[${UART0_STATUS}] >> 16) & 0xff) < 20:
                        spins += 1
                        continue
                    e = min(n, j + 20)
                    out.write(mv[j:e])
                    calls += 1
                    j = e
            else:
                out.write(mv[:n])
                calls += 1
            a = time.ticks_us()
            tw += time.ticks_diff(a, b)
            h.update(mv[:k])
            tf += time.ticks_diff(time.ticks_us(), a)
            real += k
            sent += n
        if f.read(1):
            real += 1
    t = time.ticks_diff(time.ticks_us(), t0)
    print(binascii.hexlify(h.digest()).decode(), real, t // 1000, tr // 1000, tw // 1000, tf // 1000, calls, spins)
`;
const MAX_BLOCK = 65536;
const MIN_BLOCK = 4096;

// Python の文字列にする。JSON の文字列は（\uXXXX も含めて）そのまま Python の文字列として読める
const py = (s) => JSON.stringify(s);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// RawRepl は受けたバイトを 1 文字ずつの文字列にしているので、UTF-8 として読み直す
function utf8(s) {
  return new TextDecoder().decode(Uint8Array.from(s, (c) => c.charCodeAt(0)));
}

function fromBase64(s) {
  const bin = atob(s.replace(/\s+/g, ""));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function sha256hex(data) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
  return Array.from(d, (b) => b.toString(16).padStart(2, "0")).join("");
}

// 端末で使う関数。MicroPython でも CPython でも動くように書く（試験は CPython で行う）
const HELPERS = `
import os, binascii, hashlib, json
def _j(x):
    print(json.dumps(x))
def _kind(p):
    try:
        return 'd' if os.stat(p)[0] & 0x4000 else 'f'
    except OSError:
        return '-'
def _ls(d):
    out = []
    for n in os.listdir(d):
        p = ('' if d == '/' else d) + '/' + n
        try:
            st = os.stat(p)
        except OSError:
            continue
        isd = st[0] & 0x4000 != 0
        out.append([n, 1 if isd else 0, 0 if isd else st[6], int(st[8])])
    _j(out)
def _df(p):
    try:
        s = os.statvfs(p)
        _j([s[1] * s[2], s[1] * s[4]])
    except Exception:
        _j(None)
def _size(p):
    try:
        st = os.stat(p)
    except OSError:
        _j(None)
        return
    _j(-1 if st[0] & 0x4000 else st[6])
def _ro(p):
    global _f
    _f = open(p, 'rb')
def _rn(n):
    print(binascii.b2a_base64(_f.read(n)).decode().strip())
def _wo(p):
    global _f
    _f = open(p, 'wb')
def _ww(s):
    _f.write(binascii.a2b_base64(s))
def _fc():
    global _f
    try:
        _f.close()
    except Exception:
        pass
    _f = None
def _sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        while True:
            b = f.read(4096)
            if not b:
                break
            h.update(b)
    print(binascii.hexlify(h.digest()).decode())
def _shaof(p):
    h = hashlib.sha256()
    try:
        with open(p, 'rb') as f:
            while True:
                b = f.read(4096)
                if not b:
                    break
                h.update(b)
    except OSError:
        return None
    return binascii.hexlify(h.digest()).decode()
def _shas(ps):
    _j({p: _shaof(p) for p in ps})
def _sizes(ps):
    out = {}
    for p in ps:
        try:
            st = os.stat(p)
            out[p] = None if st[0] & 0x4000 else st[6]
        except OSError:
            out[p] = None
    _j(out)
def _jl(p):
    try:
        with open(p) as f:
            x = json.load(f)
    except Exception:
        x = None
    _j(x)
def _mkp(p):
    cur = ''
    for part in p.split('/')[1:]:
        cur += '/' + part
        if _kind(cur) == '-':
            os.mkdir(cur)
def _mv(a, b):
    if _kind(b) == 'f':
        os.remove(b)
    os.rename(a, b)
def _ren(a, b):
    if _kind(b) != '-':
        print('exists')
        return
    os.rename(a, b)
    print('ok')
def _mkdir(p):
    if _kind(p) != '-':
        print('exists')
        return
    os.mkdir(p)
    print('ok')
def _rm(p):
    n = 1
    if _kind(p) == 'd':
        for name in os.listdir(p):
            n += _rm(p + '/' + name)
        os.rmdir(p)
    else:
        os.remove(p)
    return n
def _board():
    try:
        import M5
        b = M5.getBoard()
        if b == M5.BOARD.M5StackCore2:
            return 'core2'
        if b == M5.BOARD.M5Paper:
            return 'paper'
    except Exception:
        pass
    return 'unknown'
def _apps():
    apps = {}
    for where, base in (('flash', '/flash/apps'), ('sd', '/sd/apps')):
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for n in names:
            if n.startswith('.'):
                continue
            try:
                with open(base + '/' + n + '/app.json') as f:
                    m = json.load(f)
            except Exception:
                continue
            if not isinstance(m, dict):
                continue
            i = m.get('id') or n
            apps[i] = {'id': i, 'name': m.get('name', n), 'description': m.get('description', ''),
                       'order': m.get('order', 100), 'hidden': m.get('hidden') is True,
                       'devices': m.get('devices'), 'where': where}
    _j({'board': _board(), 'apps': list(apps.values())})
`;

// 端末の Python の例外を、分かる言葉にする
const ERRNO = {
  2: "見つかりません",
  5: "読み書きに失敗しました（microSD を挿し直してみてください）",
  13: "書き込めない場所です",
  17: "同じ名前のものがあります",
  20: "フォルダではありません",
  21: "フォルダです",
  28: "空きが足りません",
  39: "フォルダが空ではありません",
};

export function friendlyError(e) {
  const msg = String((e && e.message) || e);
  const last = msg.trim().split(/\r?\n/).pop();
  const m = last.match(/^\w*Error: (?:\[Errno )?(\d+)/);
  if (m && ERRNO[m[1]]) return ERRNO[m[1]];
  if (/^OSError: .*ENOENT/.test(last)) return ERRNO[2];
  if (/^OSError: .*ENOSPC/.test(last)) return ERRNO[28];
  return last;
}

export class DeviceFs {
  constructor() {
    this.port = null;
    this.repl = null;
    this.queue = Promise.resolve();
    this.board = "unknown";
    this.sd = false;
    this.baud = SLOW_BAUD;
    this.uart0 = null; // 115200 bps のときの [CLKDIV, CONF0]（止めたまま切るときに戻す）
  }

  get chunks() {
    return CHUNKS[this.baud > SLOW_BAUD ? "fast" : "slow"];
  }

  get connected() {
    return this.repl !== null && !this.repl.closed;
  }

  // ポートを開いて raw REPL に入る（動いているランチャー・アプリは止まる）
  // fast なら、つないだ後に 921600 bps に上げる（だめなら 115200 bps のまま続ける）
  async connect(port, { fast = true, log = () => {} } = {}) {
    this.port = port;
    this.baud = SLOW_BAUD;
    this.uart0 = null;
    this.block = MAX_BLOCK;
    this.binRead = true;
    this.rxReady = false;
    this.txraw = undefined;
    await this._open(SLOW_BAUD);
    try {
      await this.repl.enter();
      await this.repl.exec(HELPERS);
      try {
        await ensureSd(this.repl);
        this.sd = true;
      } catch (e) {
        this.sd = false; // microSD が無くても本体（/flash）は見られる
      }
      this.board = (await this.repl.exec("print(_board())")).trim();
      if (fast && (this.board === "core2" || this.board === "paper")) await this._speedUp(log);
    } catch (e) {
      await this._close();
      throw e;
    }
  }

  async _open(baud) {
    await this.port.open({ baudRate: baud, bufferSize: 65536 });
    this.repl = new RawRepl(this.port.readable, this.port.writable);
  }

  async _reopen(baud) {
    await this.repl.release();
    await this.port.close();
    await this._open(baud);
  }

  async _speedUp(log) {
    // 速い通信速度では、端末が受け取れた分ずつ送る raw-paste モードが要る（無いと受信バッファがあふれる）
    if (!this.repl.paste) {
      log("速いつなぎ方は使えません（このファームは raw-paste モードに対応していません）");
      return;
    }
    let div, conf;
    try {
      [div, conf] = (await this.repl.exec(BAUD_HELPERS)).trim().split(/\s+/).map(Number);
    } catch (e) {
      log("速いつなぎ方は使えません: " + friendlyError(e));
      return;
    }
    const v = uartFor(div, conf, FAST_BAUD);
    if (typeof v === "string") {
      log("速いつなぎ方は使えません（" + v + "）");
      return;
    }
    // 返事（OK）を 115200 bps で受けてから、端末が少し待って速さを変える。終わりの印は読めないので捨てる
    await this.repl.send(`_setb(${v.div}, ${v.conf}, 50)`);
    await this.repl.readUntil("OK", 3000);
    await sleep(150);
    await this._reopen(FAST_BAUD);
    try {
      await this.repl.enter(4);
      const echo = (await this.repl.exec("print('m5-' + 'fast')")).trim();
      if (echo !== "m5-fast") throw new Error("応答が違います");
      this.baud = FAST_BAUD;
      this.uart0 = [div, conf];
      return;
    } catch (e) {
      log("速いつなぎ方に切り替えられませんでした: " + friendlyError(e));
    }
    // 元の速さで入り直す。端末が速くなったまま話せないときは、リセットして（RTS。書き込みページの
    // ターミナルの「端末をリセット」と同じ）115200 bps に戻してから入り直す
    await this._reopen(SLOW_BAUD);
    try {
      await this.repl.enter(3);
      return;
    } catch (e) {
      if (this.repl.closed) throw e;
    }
    log("速いつなぎ方に切り替えられなかったので、端末をリセットしてつなぎ直しました");
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: true });
    await sleep(100);
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: false });
    await sleep(1500);
    try {
      await this.repl.enter();
    } catch (e) {
      throw new Error("端末と話せなくなりました。USB を挿し直すか、端末を再起動してください");
    }
    // 起動し直したので、関数と microSD を用意し直す
    await this.repl.exec(HELPERS);
    try {
      await ensureSd(this.repl);
      this.sd = true;
    } catch (e) {
      this.sd = false;
    }
  }

  // 終わる。reboot なら端末を再起動してランチャーに戻す。そうでなければ止めたままにする
  async disconnect(reboot) {
    await this.queue.catch(() => {});
    if (this.connected) {
      try {
        if (reboot) await rebootDevice(this.repl);
        else {
          // 止めたまま切る: 少し後で 115200 bps に戻るようにしてから、raw REPL を抜ける
          if (this.uart0) await this.repl.exec(`_bauds_back(${this.uart0[0]}, ${this.uart0[1]})`);
          await this.repl.write("\x02");
          if (this.uart0) await sleep(400);
        }
      } catch (e) {
        /* 抜かれた後など */
      }
    }
    await this._close();
  }

  async _close() {
    const repl = this.repl;
    const port = this.port;
    this.repl = null;
    this.port = null;
    if (repl) await repl.release();
    if (port) {
      try {
        await port.close();
      } catch (e) {
        /* 閉じ済み */
      }
    }
  }

  // シリアルは同時に 1 つのことしかできないので、順番に並べて実行する
  _run(fn) {
    const p = this.queue.then(() => {
      if (!this.connected) throw new Error("端末とつながっていません");
      return fn(this.repl);
    });
    this.queue = p.catch(() => {});
    return p;
  }

  async _json(code, timeoutMs) {
    return this._run(async (r) => JSON.parse(utf8((await r.exec(code, timeoutMs)).trim())));
  }

  // [{name, dir, size, mtime}]（フォルダが先、名前順）
  async list(dir) {
    const rows = await this._json(`_ls(${py(dir)})`, 60000);
    const items = rows.map(([name, d, size, mtime]) => ({ name, dir: !!d, size, mtime }));
    items.sort((a, b) => (a.dir !== b.dir ? (a.dir ? -1 : 1) : a.name.localeCompare(b.name, "ja", { numeric: true })));
    return items;
  }

  // [全体, 空き]（バイト）。分からなければ null
  async df(path) {
    return this._json(`_df(${py(path)})`);
  }

  // ファイルの大きさ。無ければ null、フォルダなら -1
  async size(path) {
    return this._json(`_size(${py(path)})`);
  }

  async read(path, progress = () => {}) {
    return this._run(async (r) => {
      const total = JSON.parse((await r.exec(`_size(${py(path)})`)).trim());
      if (total === null) throw new Error("見つかりません");
      if (total < 0) throw new Error("フォルダです");
      // まず生のバイト列で一気に受け取る。だめなら base64 で 1 かたまりずつ
      if (this.binRead) {
        try {
          const data = await this._readRaw(r, path, total, progress);
          if (data) return data;
        } catch (e) {
          if (!this.connected) throw e;
          if (/途中までしか/.test(String(e && e.message))) throw e;
          console.warn("read: raw", e);
          this.binRead = false;
          await r.enter(5);
        }
      }
      const out = new Uint8Array(total);
      let got = 0;
      await r.exec(`_ro(${py(path)})`);
      try {
        progress(0, total);
        while (got < total) {
          const part = fromBase64(await r.exec(`_rn(${this.chunks[1]})`));
          if (!part.length) break;
          out.set(part.subarray(0, total - got), got);
          got += part.length;
          progress(Math.min(got, total), total);
        }
      } finally {
        await r.exec("_fc()");
      }
      if (got < total) throw new Error("途中までしか読めませんでした（読んでいる間にファイルが変わりました）");
      return out;
    });
  }

  // 端末は先に知らせた大きさ（total バイト）ちょうどを生のまま流し、最後に中身の SHA-256 と本当の大きさを出す。
  // 中身に raw REPL の区切り（\x04）が入っていてもよいよう、長さで区切って読む。PC の受け口は大きいので合図は要らない。
  // 中身が合わなければ null（呼んだ側が base64 で読み直す）
  async _readRaw(r, path, total, progress) {
    if (!this.rxReady) {
      await r.exec(RX_HELPERS);
      this.rxReady = true;
    }
    if (this.txraw === undefined) {
      this.txraw = (await r.exec("print(_txraw is not None)")).trim() === "True";
      if (!this.txraw) console.info("read: viper が使えないので、標準出力で書きます");
    }
    const out = new Uint8Array(total);
    const t0 = Date.now();
    const waitMs = 5000 + (total / (this.baud / 10)) * 2000;
    const res = await r.execTalk(
      `_txf(${py(path)}, ${total}, ${this.board === "core2" || this.board === "paper" ? 1 : 0})`,
      async () => {
        progress(0, total);
        const step = 16384;
        for (let got = 0; got < total; ) {
          const n = Math.min(step, total - got);
          const s = await r.readN(n, waitMs);
          for (let i = 0; i < n; i++) out[got + i] = s.charCodeAt(i);
          got += n;
          progress(got, total);
        }
      },
      waitMs,
    );
    const [sha, real, ...dt] = res.trim().split(/\s+/);
    const ms = Date.now() - t0;
    // 遅さを調べるため: 端末の内訳（全体・ファイル読み・書き出し・ハッシュ ms、書き出しの回数、FIFO 待ちの回数）
    console.info(
      `read: raw ${total} B / PC ${ms} ms（${Math.round(total / Math.max(1, ms))} KB/s・${this.txraw ? "FIFO にじか" : "標準出力"}）` +
        ` 端末 全体 ${dt[0]} / 読み ${dt[1]} / 書き出し ${dt[2]} / ハッシュ ${dt[3]} ms、書き出し ${dt[4]} 回、FIFO 待ち ${dt[5]} 回`,
    );
    if (Number(real) !== total) throw new Error("途中までしか読めませんでした（読んでいる間にファイルが変わりました）");
    if (sha !== (await sha256hex(out))) {
      console.warn("read: raw の中身が合わないので base64 で読み直します");
      return null;
    }
    return out;
  }

  // data（Uint8Array）を path に書く。足りないフォルダは作る
  async write(path, data, progress = () => {}) {
    const want = await sha256hex(data);
    return this._run(async (r) => {
      const dir = path.slice(0, path.lastIndexOf("/"));
      if (dir) await r.exec(`_mkp(${py(dir)})`);
      const tmp = path + ".tmp";
      // まず生のバイト列でまとめて送る。欠けたら窓を小さくしてやり直し、だめなら base64 で送る
      while (this.block) {
        let ok;
        try {
          ok = await this._writeBlocks(r, tmp, data, want, progress);
        } catch (e) {
          if (!this.connected) throw e;
          console.warn("write: blocks", this.block, e);
          // 入れ物を取れないなら窓を小さく、それ以外（sys.stdin.buffer が無いなど）なら生のバイト列はやめる
          if (!/MemoryError/.test(String(e && e.message))) this.block = MIN_BLOCK;
          ok = false;
        }
        if (ok) {
          await r.exec(`_mv(${py(tmp)}, ${py(path)})`);
          return;
        }
        this.block = this.block > MIN_BLOCK ? this.block / 4 : 0;
        console.warn("write: 窓を小さくします", this.block);
      }
      await r.exec(`_wo(${py(tmp)})`);
      try {
        progress(0, data.length);
        const n = this.chunks[0];
        for (let i = 0; i < data.length; i += n) {
          await r.exec(`_ww(${py(toBase64(data.subarray(i, i + n)))})`);
          progress(Math.min(i + n, data.length), data.length);
        }
      } finally {
        await r.exec("_fc()");
      }
      const got = (await r.exec(`_sha(${py(tmp)})`, 60000)).trim();
      if (got !== want) {
        await r.exec(`_rm(${py(tmp)})`).catch(() => {});
        throw new Error("書き込んだ中身が一致しません（もう一度試してください）");
      }
      await r.exec(`_mv(${py(tmp)}, ${py(path)})`);
    });
  }

  // 生のバイト列を窓（this.block バイト）ずつ送る。端末は窓の分の入れ物を先に用意してから、
  // 「送って」の合図（\x06）を出し、届いた分を microSD に書いてから次の合図を出す。
  // 欠けたら端末は読み終わらないので、合図が来なくなる。そのときは残りを 0 で埋めて端末の読み込みを
  // 終わらせ、raw REPL に入り直して false を返す（呼んだ側が窓を小さくしてやり直す）
  async _writeBlocks(r, tmp, data, want, progress) {
    if (!this.rxReady) {
      await r.exec(RX_HELPERS);
      this.rxReady = true;
    }
    const bs = this.block;
    const bps = this.baud / 10;
    const waitMs = 3000 + (bs / bps) * 2000; // 窓 1 つ分を送る時間の 2 倍と、microSD に書く時間
    let lost = false;
    let off = 0;
    progress(0, data.length);
    let out = "";
    try {
      out = await r.execTalk(
        `_rxf(${py(tmp)}, ${data.length}, ${bs})`,
        async () => {
          // 合図（\x06）ごとに窓 1 つ分を送る。終わり（\x04）が来たら、そこからは _finish が読む
          let stalls = 0;
          for (;;) {
            if (off >= data.length && !lost) break;
            const m = await r.waitAny(["\x06", "\x04"], ["\x06"], waitMs);
            if (m === "\x04") break;
            if (m === null) {
              // 合図が来ない: 途中が欠けて、端末が窓の残りを待っている。0 で埋めて読み終わらせる
              // （microSD に書いている間に送った分は端末で落ちるので、埋めるのも合図ごとに窓 1 つ分）
              if (++stalls > 8) throw new Error("端末から応答がありません");
              lost = true;
              await r.writer.write(new Uint8Array(bs));
              continue;
            }
            const n = Math.min(bs, Math.max(0, data.length - off)) || bs;
            await r.writer.write(lost || off >= data.length ? new Uint8Array(n) : data.subarray(off, off + n));
            off += n;
            if (!lost) progress(Math.max(0, off - bs), data.length); // microSD に書けたのは 1 つ前の窓まで
          }
        },
        waitMs + 60000,
      );
    } catch (e) {
      if (r.closed || !lost) throw e; // 端末の Python の例外（MemoryError など）はそのまま
    }
    if (lost) {
      // 端末に余った 0 は raw REPL に入り直して捨てる
      await sleep(300);
      await r.enter(5);
      await r.exec(`_rm(${py(tmp)})`).catch(() => {});
      return false;
    }
    if (out.trim() !== want) {
      await r.exec(`_rm(${py(tmp)})`).catch(() => {});
      return false;
    }
    progress(data.length, data.length);
    return true;
  }

  async mkdir(path) {
    const res = await this._run(async (r) => (await r.exec(`_mkdir(${py(path)})`)).trim());
    if (res === "exists") throw new Error("同じ名前のものがあります");
  }

  async rename(from, to) {
    const res = await this._run(async (r) => (await r.exec(`_ren(${py(from)}, ${py(to)})`)).trim());
    if (res === "exists") throw new Error("同じ名前のものがあります");
  }

  // フォルダは中身ごと消す。消した数を返す
  async remove(path) {
    return this._json(`_j(_rm(${py(path)}))`, 300000);
  }

  // 端末で Python を実行して、標準出力（文字列）を返す。アプリ同期・受け取り箱（pcsync.js）が使う
  async exec(code, timeoutMs = 60000) {
    return this._run(async (r) => utf8(await r.exec(code, timeoutMs)));
  }

  // 端末で Python を実行して、print した JSON を返す（_j(...) で出す）
  async execJson(code, timeoutMs = 60000) {
    return this._json(code, timeoutMs);
  }

  // JSON のファイルを読む。無い・読めなければ null
  async readJson(path) {
    return this._json(`_jl(${py(path)})`);
  }

  // JSON のファイルを書く（書いて確かめてから置き換える）
  async writeJson(path, data) {
    return this.write(path, new TextEncoder().encode(JSON.stringify(data)));
  }

  // {パス: SHA-256（無ければ null）}
  async shas(paths) {
    return paths.length ? this._json(`_shas(${py(paths)})`, 300000) : {};
  }

  // {パス: 大きさ（無い・フォルダなら null）}
  async sizes(paths) {
    return paths.length ? this._json(`_sizes(${py(paths)})`, 60000) : {};
  }

  // {board, apps: [{id, name, description, order, hidden, devices, where}]}
  async apps() {
    return this._json("_apps()", 60000);
  }
}
