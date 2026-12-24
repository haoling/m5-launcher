# スマホ経由の通信の常駐係。relay.sh が Bluetooth を借りてから動かす。
#
#   micropython relayd.py <デバイス> <ポート> <状態のフォルダ> [使わない時間の上限（秒）]
#
# 127.0.0.1:<ポート> で HTTP プロキシになり、スマホ（中継アプリ）とは BLE の L2CAP でつなぐ。
# 状態のフォルダには state（up / wait）を書く。見張りの curl はこれを見て、up のときだけここを使う。
# 起きている間はスマホとつなぎっぱなしにする（使っていない間は接続の間隔を長くして電池を食わない）。
# スリープ（スクリーンセーバー）中に何も通さない時間が上限を超えたら終わる（次に要るとき relay.sh がまた起こす）。
import os
import sys
import time

_here = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
sys.path.insert(0, _here)
sys.path.insert(1, _here + "/../gb")

import proxy  # noqa: E402
from classic import DualLink  # noqa: E402
from gblink import HciError, log, now_ms, since  # noqa: E402


def write_state(d, v):
    try:
        with open(d + "/state.tmp", "w") as f:
            f.write(v + "\n")
        os.rename(d + "/state.tmp", d + "/state")
    except OSError:
        pass


SAVER = "/var/tmp/m5k-saver"  # run.sh が goingToScreenSaver〜outOfScreenSaver の間だけ置く


def sleeping():
    """スクリーンセーバー（スリープ）中か。ランチャー（run.sh）が、その間だけ置く印で見る。"""
    try:
        os.stat(SAVER)
        return True
    except OSError:
        return False


def main(argv):
    dev, port, sdir = argv[1], int(argv[2]), argv[3]
    idle_s = int(argv[4]) if len(argv) > 4 else 600
    link = DualLink(dev)
    write_state(sdir, "wait")
    link.setup()
    px = proxy.Proxy(link, port, log=log)
    px.poller.register(link.f, proxy.POLLIN)
    link.advertise(True)
    link.need_adv = False
    last_use = now_ms()
    seen_up = 0
    stats_t = now_ms()
    try:
        while True:
            for obj, ev in px.poller.poll(1000):
                if px.handle(obj, ev):
                    continue
                link.pump(0)
            if link.new_conn:
                link.after_connect()
            link.kick_idle()
            while link.events:
                e = link.events.pop(0)
                if e == "open":
                    write_state(sdir, "up")
                    px.link_up(link.name)
                    seen_up += 1
                else:
                    write_state(sdir, "wait")
                    px.link_down()
            d = link.take()
            if d:
                px.feed(d)
            link.flush()
            if link.conn is None and getattr(link, "need_adv", False):
                link.need_adv = False
                link.advertise(True)
            if not px.idle():
                last_use = now_ms()
            elif since(last_use) > idle_s * 1000 and sleeping():
                # 起きている間はつなぎっぱなし（間隔を長くして待つ）。眠っている間に使わなければ終わる
                log("relay: 眠っている間に %d 秒使わなかったので終わる" % idle_s)
                return 0
            link.tune(since(last_use))
            if since(stats_t) > 60000:
                stats_t = now_ms()
                st = link.stats
                log("relay: 本数 %d 上り %d 下り %d / ACL 送り %d 受け %d、ACL 空き待ち %dms、クレジット待ち %dms" % (
                    px.opened, px.bytes_up, px.bytes_down, st.get("acl_out", 0), st.get("acl_in", 0),
                    st.get("acl_wait_ms", 0), st.get("credit_wait_ms", 0)))
    except HciError as e:
        # Kindle が眠るとチップも止まる。終わって、次に要るときに起こし直してもらう
        log("relay: %s" % (e,))
        return 1
    finally:
        write_state(sdir, "down")
        link.close_chan()
        link.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
