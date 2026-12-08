#!/usr/bin/env python3
"""端末の起動にかかる時間を、USB シリアルの出力にパソコン側の時刻を付けて測る。

    pip install pyserial
    python3 tools/boottime.py /dev/ttyUSB0 --reset      # リセットして 1 回測る（電源 ON と同じ経路）
    python3 tools/boottime.py /dev/ttyUSB0              # リセットせずに待つ（ランチャーへ戻る・時計ボタンなど、
                                                         # 端末を操作して machine.reset() したときを測る）

Windows なら COM3 のように、Mac なら /dev/cu.usbserial-… のように指定する。

1 行ずつ「ROM がリセットを知らせた行（rst:...）からのミリ秒」を付けて出し、起動ごとに内訳をまとめる。
端末が出す時刻の行（boot: [ミリ秒] ...）は、firmware/boot-trace.sh（ファームの C 側）と
device/main.py・device/launcher（Python 側）が出す。ミリ秒はファームが動き始めてからの時間なので、
パソコン側の時刻と比べると、ファームが動き始めるまで（ブートローダー・イメージの検証・
PSRAM のメモリテスト）にかかった時間も分かる。

M5Paper は ROM の起動メッセージ（rst:...）を出さないので、ファームが出す boot: [..] start の行で
起動の始まりを知る。--reset なら、RTS を戻した時刻を 0 ms にする（ファームが動き始めるまでも測れる）。

--reset は USB シリアルの RTS で ESP32 の EN を引いてリセットする（esptool と同じ配線の前提。
M5Paper・M5Core2 はそうなっている）。この経路は電源 ON のリセット（rst:0x1）として扱われる。
Ctrl-C で終わる。
"""

import argparse
import re
import sys
import time

try:
    import serial
except ImportError:
    sys.exit("pyserial が要ります: pip install pyserial")

RST = re.compile(r"rst:0x([0-9a-f]+)\s*\(([A-Z0-9_]+)\)")
MARK = re.compile(r"boot: \[(\d+)\] (.*)")
START = re.compile(r"boot: \[(\d+)\] start \(reset (\d+)\)")
# esp_reset_reason() の値
REASONS = {1: "電源 ON", 3: "machine.reset()", 4: "例外", 5: "割り込みのウォッチドッグ", 6: "タスクのウォッチドッグ",
           7: "ウォッチドッグ", 8: "ディープスリープから", 9: "電圧低下"}


class Boot:
    """1 回の起動（rst: の行から次の rst: の行まで）。"""

    def __init__(self, t0, reason):
        self.t0 = t0
        self.reason = reason
        self.entry = None  # ROM が 2 段目のブートローダーへ移るときの行（entry 0x...）
        self.marks = []  # (パソコン側のミリ秒, 端末のミリ秒, 何)
        self.started = False  # ファームの start の行を見た

    def ms(self, t):
        return int((t - self.t0) * 1000)

    def summary(self):
        out = ["", "---- 起動の内訳（%s） ----" % self.reason]
        if self.entry is not None:
            out.append("%6d ms  ROM が 2 段目のブートローダーへ移った（entry）" % self.entry)
        if self.marks:
            host, dev, what = self.marks[0]
            zero = host - dev  # ファームの時計が 0 だったときの、パソコン側の時刻（推定）
            out.append("%6d ms  ファームの時計が動き始めた（推定。ここまでが、ブートローダーでの"
                       "イメージの検証・読み込みと、PSRAM のメモリテストなど）" % zero)
            prev = None
            for host, dev, what in self.marks:
                step = "" if prev is None else "  (+%d)" % (host - prev)
                out.append("%6d ms  %s  [端末 %d ms]%s" % (host, what, dev, step))
                prev = host
        else:
            out.append("（boot: の行がありません。boot-trace の入ったファームと、新しいランチャーか確かめてください）")
        return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port", help="USB シリアルのポート（/dev/ttyUSB0・COM3 など）")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--reset", action="store_true", help="始めに RTS で端末をリセットする")
    ap.add_argument("--quiet", action="store_true", help="1 行ずつは出さず、内訳だけ出す")
    args = ap.parse_args()

    ser = serial.Serial()
    ser.port = args.port
    ser.baudrate = args.baud
    ser.timeout = 0.05
    # 開いた瞬間に DTR・RTS が立つとリセットやダウンロードモードになるので、下げてから開く
    ser.dtr = False
    ser.rts = False
    ser.open()

    boot = None
    t_reset = None
    if args.reset:
        ser.rts = True  # EN を下げる
        time.sleep(0.1)
        t_reset = time.monotonic()
        ser.rts = False  # EN を上げる（ここから起動）
        print("リセットしました。Ctrl-C で終わります")
    else:
        print("待っています（端末を操作して再起動させてください）。Ctrl-C で終わります")

    buf = b""
    try:
        while True:
            chunk = ser.read(256)
            now = time.monotonic()
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").rstrip("\r")
                m = RST.search(line)
                if m:
                    if boot is not None and boot.marks:
                        print(boot.summary())
                    # --reset のときは、RTS を戻した時刻から数える（ROM の行が出るまでも含める）
                    t0 = t_reset if (t_reset is not None and boot is None) else now
                    boot = Boot(t0, "rst:0x%s %s" % (m.group(1), m.group(2)))
                st = START.search(line)
                if st and (boot is None or boot.started):
                    # ROM の rst: の行が出ない端末（M5Paper など）。ファームの start の行で起動の始まりを知る
                    if boot is not None and boot.marks:
                        print(boot.summary())
                    reason = REASONS.get(int(st.group(2)), "reset %s" % st.group(2))
                    if t_reset is not None and boot is None:
                        boot = Boot(t_reset, reason + "。0 ms はリセットした時刻")
                    else:
                        # リセットした時刻が分からないので、ファームの時計の 0 を 0 ms にする
                        boot = Boot(now - int(st.group(1)) / 1000, reason + "。0 ms はファームの時計の 0（それより前は測れない）")
                if st and boot is not None:
                    boot.started = True
                if boot is None:
                    if not args.quiet:
                        print("       %s" % line)
                    continue
                ms = boot.ms(now)
                if line.startswith("entry 0x") and boot.entry is None:
                    boot.entry = ms
                mk = MARK.search(line)
                if mk:
                    boot.marks.append((ms, int(mk.group(1)), mk.group(2)))
                if not args.quiet:
                    print("%6d %s" % (ms, line))
    except KeyboardInterrupt:
        pass
    finally:
        ser.close()
    if boot is not None:
        print(boot.summary())


if __name__ == "__main__":
    main()
