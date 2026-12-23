# Kindle を Bangle.js に見せかけて Gadgetbridge とつながる試作（gbpoc.sh から動かす）。
#
#   micropython gbpoc.py <デバイス> hello [秒]        チップの情報を出し、Bangle.js として [秒] だけアドバタイズ。
#                                                     つながったら、スマホから届いたものを出す
#   micropython gbpoc.py <デバイス> http <url> [秒]   つながるのを待ち、時刻を受け取り、url を取ってきてもらう
#
# 中身は kindle/runtime/gb/gblink.py（ランチャーの部品）。
import json
import sys

_here = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
for _p in (_here, _here + "/../../runtime/gb", "/mnt/us/m5kindle/runtime/gb"):
    sys.path.append(_p)

from gblink import Gadgetbridge, HciError, Peripheral, log, now_ms, show, since, u16  # noqa: E402


def main(argv):
    if len(argv) < 3:
        print(__doc__ if __doc__ else "usage: gbpoc.py <dev> hello [秒] | http <url> [秒]")
        return 2
    dev, mode = argv[1], argv[2]
    p = Peripheral(dev)
    p.setup()
    gb = Gadgetbridge(p)
    p.advertise(True)
    if mode == "hello":
        sec = int(argv[3]) if len(argv) > 3 else 60
        t0 = now_ms()
        while since(t0) < sec * 1000:
            p.pump(200)
        log("おわり: %s" % p.stats)
        if p.conn is not None:
            p.cmd(0x01, 0x006, u16(p.conn) + b"\x13")  # Disconnect
        return 0
    if mode == "http":
        url = argv[3]
        sec = int(argv[4]) if len(argv) > 4 else 120
        t0 = now_ms()
        while p.conn is None or p.cccd == 0:
            if since(t0) > sec * 1000:
                log("スマホとつながりませんでした")
                return 1
            p.pump(200)
        t1 = now_ms()
        while gb.time is None and since(t1) < 5000:
            p.pump(100)
        try:
            gb.send({"t": "status", "bat": 50})
            body = gb.http(url)
        except HciError as e:
            log(str(e))
            return 1
        log("応答 %d 字:" % len(body))
        try:
            print(show(json.loads(body)))
        except ValueError:
            print(body[:2000])
        # 少し待って、続きの行も見る
        t2 = now_ms()
        while since(t2) < 2000:
            p.pump(100)
        log("おわり: %s" % p.stats)
        return 0
    print("mode は hello か http")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv) or 0)
