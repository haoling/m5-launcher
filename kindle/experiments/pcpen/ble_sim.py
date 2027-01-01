# 手書きノートと M5PcPen の Bluetooth のやりとり（kindle/runtime/pcble.py）を PC だけで試す。Kindle の模擬（qemu の micropython）を
# Bumble の仮想 BLE コントローラー（pty）につなぎ、Mac 役が見つけて、鍵を合わせ、切り抜きを送り、［コピー］の線を受け取る。
#
#   pip install bumble==0.0.236 pillow
#   KSIM=<runtime を写したところ> KMP="qemu-arm <micropython>" KFONTS=<字体> SD=<sd の置き場> SHOTS=<画面の置き場> \
#     TAPS=<M5K_TAPS> python3 ble_sim.py <切り抜きの画像> <書き戻す先> [秒] [Mac に打つ文字]
#   文字を省くと SD/config/pclink.json の bt_code（無ければ作って書く）。SD に "bt": true を入れておくと、開くだけで待つ
#   DROP=1 なら、絵を半分送った所で一度切る。EVIL=1 なら、つながった後に壊した区切りを 1 つ送る（Kindle が切るはず）
import asyncio
import hashlib
import hmac
import io
import json
import os
import subprocess
import sys
import time

from bumble.controller import Controller
from bumble.core import BT_LE_TRANSPORT
from bumble.device import Device, Peer
from bumble.hci import Address
from bumble.link import LocalLink
from bumble.transport import open_transport
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..", "..")
sys.path.insert(0, os.path.join(ROOT, "windows", "pcpen"))
from fake_pc import draw_items  # noqa: E402

PTY = "/tmp/pcpen-ble-pty"
ADV = "4D355043-5065-6E31-8000-00805F9B34FB"
NUS = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
RX = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
TX = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"


def mac(key, *parts):
    return hmac.new(key, b"".join(parts), hashlib.sha256).digest()


class Box:
    def __init__(self, ks, way):
        self.enc, self.mac, self.seq = mac(ks, way, b" enc"), mac(ks, way, b" mac"), 0

    def xor(self, d):
        s = self.seq.to_bytes(4, "big")
        ks = b"".join(hashlib.sha256(self.enc + s + i.to_bytes(4, "big")).digest() for i in range((len(d) + 31) // 32))
        return bytes(a ^ b for a, b in zip(d, ks))

    def seal(self, d):
        ct = self.xor(d)
        h = len(ct).to_bytes(2, "big")
        out = h + ct + mac(self.mac, self.seq.to_bytes(4, "big"), h, ct)[:16]
        self.seq += 1
        return out

    def open(self, h, body):
        assert hmac.compare_digest(mac(self.mac, self.seq.to_bytes(4, "big"), h, body[:-16])[:16], body[-16:]), "bad frame"
        d = self.xor(body[:-16])
        self.seq += 1
        return d


async def session(dev, psk, img, out_path, t_end, st):
    """1 回つないで、切れるまで"""
    found = asyncio.get_running_loop().create_future()

    def on_adv(adv):
        if ADV in str(adv.data.to_string()).upper() or bytes.fromhex(ADV.replace("-", ""))[::-1] in bytes(adv.data):
            if not found.done():
                found.set_result(adv.address)

    dev.on("advertisement", on_adv)
    await dev.start_scanning(active=True)
    try:
        addr = await asyncio.wait_for(found, max(1, t_end - time.time()))
    finally:
        await dev.stop_scanning()
        dev.remove_listener("advertisement", on_adv)
    conn = await dev.connect(addr)
    gone = asyncio.Event()
    conn.on("disconnection", lambda *_: gone.set())
    print("mac: connected", addr)
    peer = Peer(conn)
    mtu = await peer.request_mtu(517)
    await peer.discover_services([NUS])
    svc = peer.get_services_by_uuid(NUS)[0]
    await svc.discover_characteristics()
    ch = {c.uuid.to_hex_str("-").upper(): c for c in svc.characteristics}
    rx, tx = ch[RX], ch[TX]
    buf, q, got = bytearray(), asyncio.Queue(), [0]

    def on_note(v):
        buf.extend(v)
        got[0] += len(v)
        q.put_nowait(1)

    await tx.subscribe(on_note)

    async def write(d):
        for i in range(0, len(d), mtu - 3):
            await rx.write_value(d[i:i + mtu - 3], with_response=False)

    while len(buf) < 24:
        await asyncio.wait_for(q.get(), 10)
    assert buf[:4] == b"M5B1"
    print("mac: id match", bytes(buf[4:8]) == hashlib.sha256(b"M5B1 id" + psk).digest()[:4])
    nonce = os.urandom(16)
    ks = mac(psk, b"M5B1", bytes(buf[8:24]), nonce)
    del buf[:24]
    k2p, p2k = Box(ks, b"K"), Box(ks, b"P")
    await write(nonce)
    text, items, last = b"", [], time.time()

    async def line(s):
        await write(p2k.seal((s + "\n").encode()))

    while time.time() < t_end and not gone.is_set():
        if time.time() - last > 5:
            last = time.time()
            await line("N")
        while len(buf) >= 2:
            n = int.from_bytes(buf[:2], "big") + 16
            if len(buf) < 2 + n:
                break
            text += k2p.open(bytes(buf[:2]), bytes(buf[2:2 + n]))
            del buf[:2 + n]
        *lines, text = text.split(b"\n")
        for ln in lines:
            a = ln.decode().split()
            if a[0] not in "PN":
                print("<", ln.decode())
            if a[0] == "A":
                await line("A 1 FAKE-MAC")
                if not st["opened"]:
                    await line("Q 1000 %d %d" % img.size)
            elif a[0] == "T":
                w, h = min(int(a[2]), img.width), min(int(a[3]), img.height)
                b = io.BytesIO()
                img.convert("L").resize((w, h)).save(b, "JPEG", quality=60)
                d = b"I %d %s\n" % (len(b.getvalue()), a[1].encode()) + b.getvalue()
                t = time.time()
                for i in range(0, len(d), 2000):
                    if os.environ.get("DROP") and not st["dropped"] and i > len(d) // 2:
                        st["dropped"] = True
                        print("mac: drop")
                        await conn.disconnect()
                        return
                    await write(p2k.seal(d[i:i + 2000]))
                st["opened"] = True
                print("> image", w, h, len(d), "%.1fs" % (time.time() - t))
                if os.environ.get("EVIL") and not st["evil"]:
                    st["evil"] = True
                    x = bytearray(p2k.seal(b"L 1000 0\n"))
                    x[4] ^= 1
                    await write(bytes(x))
            elif a[0] == "J":
                items.append((a[2], int(a[3]), int(a[4]), []))
            elif a[0] == "P":
                v = [int(x) / 8 for x in a[1:]]
                items[-1][3].extend(zip(v[::3], v[1::3], v[2::3]))
            elif a[0] == "U":
                draw_items(img, items).save(out_path)
                print("wrote", out_path, "items", len(items), "points", sum(len(i[3]) for i in items), "rx bytes", got[0])
                items = []
                await line("L %s 1" % a[1])
        try:
            await asyncio.wait_for(q.get(), 0.5)
        except asyncio.TimeoutError:
            pass
    print("mac: session end", "(gone)" if gone.is_set() else "")


async def main():
    img = Image.open(sys.argv[1]).convert("RGB")
    out_path = sys.argv[2]
    secs = float(sys.argv[3]) if len(sys.argv) > 3 else 60
    sd = os.environ.get("SD", "/tmp/sd")
    conf = sd + "/config/pclink.json"
    os.makedirs(sd + "/config", exist_ok=True)
    c = json.load(open(conf)) if os.path.exists(conf) else {}
    if not c.get("bt_code"):
        c["bt_code"] = "0123456789ABCDEF"
        json.dump(c, open(conf, "w"))
    code = sys.argv[4] if len(sys.argv) > 4 else c["bt_code"]
    psk = hashlib.sha256(b"M5 PC Pen " + code.encode()).digest()

    link = LocalLink()
    if os.path.islink(PTY):
        os.unlink(PTY)
    tr = await open_transport("pty:" + PTY)
    kctl = Controller("kindle", host_source=tr.source, host_sink=tr.sink, link=link, public_address="C0:FF:EE:12:34:56")
    orig = link.send_acl_data

    def send_acl_data(sender, dest, transport, data):  # 仮想リンクは送り元をランダムアドレスにするので公開アドレスに
        if sender is kctl and transport == BT_LE_TRANSPORT:
            c = link.find_le_controller(dest)
            if c is not None:
                asyncio.get_running_loop().call_soon(lambda: c.on_link_acl_data(kctl.public_address, transport, data))
            return
        orig(sender, dest, transport, data)

    link.send_acl_data = send_acl_data
    ctl = Controller("pc", link=link, public_address="F0:F1:F2:F3:F4:F5")
    dev = Device.with_hci("pc", Address("F0:F1:F2:F3:F4:F5"), ctl, ctl)
    await dev.power_on()
    subprocess.run(["stty", "-F", PTY, "raw", "-echo", "min", "0", "time", "0"], check=True)
    shots = os.environ.get("SHOTS", "/tmp/pcpen-ble-shots")
    os.makedirs(shots, exist_ok=True)
    env = dict(os.environ, M5K_SIM="1", M5K_SCREEN=os.environ.get("SCR", "1860x2480@300"),
               M5K_FONTS=os.environ.get("KFONTS", "/tmp/kfonts"), M5K_PCPEN_BLE=PTY, M5K_SHOTS=shots, M5K_TAPS=os.environ.get("TAPS", ""))
    mp = os.environ.get("KMP", "qemu-arm /tmp/kbuild/out/micropython").split()
    log = open(shots + ".log", "wb")
    app = await asyncio.create_subprocess_exec(*mp, "-X", "heapsize=64M", os.environ.get("KSIM", "/tmp/ksim") + "/run_app.py",
                                               os.path.abspath(os.path.join(ROOT, "apps", "inknote")), sd,
                                               env=env, stdout=log, stderr=subprocess.STDOUT)
    t_end = time.time() + secs
    st = {"opened": False, "dropped": False, "evil": False}
    while time.time() < t_end and app.returncode is None:
        try:
            await session(dev, psk, img, out_path, t_end, st)
        except Exception as e:  # noqa: BLE001
            print("mac:", type(e).__name__, e)
            await asyncio.sleep(1)
    if app.returncode is None:
        app.terminate()
    await app.wait()


asyncio.run(main())
