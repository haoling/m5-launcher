// m5-launcher: ブラウザのシリアルターミナル
//
// 端末の print() やエラーを見たり、REPL に打ち込んだりする。115200 bps でつなぐ。

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 画面に残す最大の文字数（長く開きっぱなしにしても重くならないように）
const MAX_CHARS = 200000;

export class SerialTerminal {
  /**
   * @param {HTMLElement} output  出力を書く要素（<pre> など）
   */
  constructor(output) {
    this.output = output;
    this.port = null;
    this.reader = null;
    this.writer = null;
    this.decoder = new TextDecoder();
    this.closing = false;
    this.done = null;
  }

  get isOpen() {
    return this.port !== null;
  }

  /** ポートを開いて読み始める。onClose は端末が抜かれたときなどにも呼ばれる。 */
  async open(port, onClose) {
    await port.open({ baudRate: 115200, bufferSize: 8192 });
    // 開いたときに DTR/RTS で端末がリセットされたり書き込みモードに入ったりしないよう、両方離す
    try {
      await port.setSignals({ dataTerminalReady: false, requestToSend: false });
    } catch (e) {
      /* 対応していないアダプタ */
    }
    this.port = port;
    this.closing = false;
    this.writer = port.writable.getWriter();
    this.done = this._readLoop().finally(async () => {
      const wasClosing = this.closing;
      await this._release();
      if (!wasClosing && onClose) onClose();
    });
  }

  async _readLoop() {
    while (this.port && this.port.readable && !this.closing) {
      this.reader = this.port.readable.getReader();
      try {
        for (;;) {
          const { value, done } = await this.reader.read();
          if (done) return;
          this._append(this.decoder.decode(value, { stream: true }));
        }
      } catch (e) {
        if (!this.closing) this._append(`\n[読み込みエラー: ${e.message}]\n`);
        return;
      } finally {
        this.reader.releaseLock();
        this.reader = null;
      }
    }
  }

  _append(text) {
    // ターミナルの色付けなど（ESC [ ... 文字）は取り除く。改行は \n にそろえる
    text = text.replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "").replace(/\r\n?/g, "\n");
    const out = this.output;
    const atBottom = out.scrollTop + out.clientHeight >= out.scrollHeight - 8;
    let s = out.textContent + text;
    if (s.length > MAX_CHARS) s = s.slice(s.length - MAX_CHARS);
    out.textContent = s;
    if (atBottom) out.scrollTop = out.scrollHeight;
  }

  /** 文字列（またはバイト列）を端末へ送る */
  async send(data) {
    if (!this.writer) return;
    const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
    await this.writer.write(bytes);
  }

  /** RTS で端末をリセットする（Core2 / Paper の自動リセット回路を使う） */
  async reset() {
    if (!this.port) return;
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: true });
    await sleep(100);
    await this.port.setSignals({ dataTerminalReady: false, requestToSend: false });
  }

  clear() {
    this.output.textContent = "";
  }

  async close() {
    if (!this.port) return;
    this.closing = true;
    try {
      if (this.reader) await this.reader.cancel();
    } catch (e) {
      /* 読み込み済み */
    }
    await this.done;
  }

  async _release() {
    if (this.writer) {
      try {
        this.writer.releaseLock();
      } catch (e) {
        /* 解放済み */
      }
      this.writer = null;
    }
    if (this.port) {
      try {
        await this.port.close();
      } catch (e) {
        /* 閉じ済み */
      }
      this.port = null;
    }
  }
}
