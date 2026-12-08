// m5-launcher: ブラウザからファームを書き込む（esptool-js を直接使う）
//
// ESP Web Tools は 115200 bps 固定で遅いので、esptool-js で書き込み用の小さなプログラム（stub）を
// 端末に送り込んだあと、通信速度を上げてから書き込む。上げられなかったときは esptool-js が
// 115200 bps のまま続けてくれる。

import { ESPLoader, Transport } from "https://unpkg.com/esptool-js@0.7.1/bundle.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/**
 * ファームを書き込む。
 *
 * @param {SerialPort} port  開いていないシリアルポート
 * @param {object} opts
 * @param {string} opts.url        ファームの URL（0x0 から書く 1 ファイル）
 * @param {string} opts.chip       期待するチップ名（例: "ESP32"）
 * @param {number} opts.baudrate   書き込みの通信速度
 * @param {boolean} opts.erase     書き込む前にフラッシュを全部消すか
 * @param {(text: string) => void} opts.log
 * @param {(pct: number) => void} opts.progress
 */
export async function flashFirmware(port, { url, chip, baudrate, erase, log, progress }) {
  log("ファームを読み込んでいます…");
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) {
    // 受け取り箱の Worker（run から取るとき）は、わけを {"error": …} で返す
    const why = await resp.json().then((d) => d.error).catch(() => null);
    throw new Error(`ファームを読み込めませんでした（${resp.status}${why ? "。" + why : ""}）`);
  }
  const data = new Uint8Array(await resp.arrayBuffer());
  log(`ファーム: ${(data.length / 1024 / 1024).toFixed(2)} MB`);

  const transport = new Transport(port, false);
  const terminal = {
    clean() {},
    writeLine(text) {
      log(text);
    },
    write(text) {
      log(text);
    },
  };
  const loader = new ESPLoader({ transport, baudrate, romBaudrate: 115200, terminal });

  try {
    log("端末に接続しています…");
    let found;
    try {
      await loader.main();
      found = loader.chip.CHIP_NAME; // "ESP32" など
    } catch (e) {
      throw new Error(
        "端末に接続できませんでした。電源を入れ直すか、USB を挿し直してからもう一度試してください。（" +
          e.message +
          "）",
      );
    }
    if (chip && found !== chip) {
      throw new Error(`この端末（${found}）には書き込めません（${chip} 用のファームです）`);
    }

    if (erase) {
      log("フラッシュを全部消しています（1 分ほどかかります）…");
      await loader.eraseFlash();
    }

    log(`書き込んでいます（${baudrate} bps）…`);
    const start = Date.now();
    let last = -1;
    await loader.writeFlash({
      fileArray: [{ data, address: 0 }],
      flashSize: "keep",
      flashMode: "keep",
      flashFreq: "keep",
      eraseAll: false,
      compress: true,
      reportProgress(_index, written, total) {
        const pct = Math.floor((written / total) * 100);
        if (pct !== last) {
          last = pct;
          progress(pct);
        }
      },
    });
    progress(100);
    log(`書き込みが終わりました（${Math.round((Date.now() - start) / 1000)} 秒）`);

    log("再起動します");
    await transport.setRTS(true);
    await sleep(100);
    await loader.after();
  } finally {
    try {
      await transport.disconnect();
    } catch (e) {
      /* 閉じ済み */
    }
  }
}
