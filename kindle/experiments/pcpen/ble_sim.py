# 「PC に書く」（apps/pcpen）の Bluetooth を PC で試す。Kindle の模擬（qemu の micropython）を Bumble の仮想 BLE
# コントローラー（pty）につなぎ、もう 1 台（ブラウザ役のセントラル）で見つけて、線の行と画面の絵（G → I＋JPEG）をやりとりする。
#
#   pip install bumble==0.0.236 pillow
#   KSIM=<runtime を写したところ> KMP="qemu-arm <micropython>" KFONTS=<字体> SD=<sd の置き場> python3 ble_sim.py
#   （SD/config/pcpen.json に {"pc": "@ble", "mirror": 1} を入れておくと、起動してすぐ Bluetooth で待つ）
# 模擬の画面は M5K_SHOTS（/tmp/pcpen-ble-shots）に出る。
import asyncio, io, os, subprocess, time
from bumble.controller import Controller
from bumble.device import Device, Peer
from bumble.hci import Address
from bumble.link import LocalLink
from bumble.transport import open_transport
from PIL import Image, ImageDraw

PTY = "/tmp/pcpen-ble-pty"
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..", "..", "..", "apps", "pcpen")
SHOTS = "/tmp/pcpen-ble-shots"
NUS = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

def jpeg(w, h):
    im = Image.new("L", (w, h), 230)
    d = ImageDraw.Draw(im)
    for i in range(0, w, 60):
        d.line((i, 0, w - i, h), fill=40, width=5)
    d.rectangle((w // 4, h // 4, w // 2, h // 2), fill=0)
    b = io.BytesIO(); im.save(b, "JPEG", quality=60); return b.getvalue()

async def main():
    link = LocalLink()
    if os.path.islink(PTY): os.unlink(PTY)
    tr = await open_transport("pty:" + PTY)
    kctl = Controller("kindle", host_source=tr.source, host_sink=tr.sink, link=link, public_address="C0:FF:EE:12:34:56")
    from bumble.core import BT_LE_TRANSPORT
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
    env = dict(os.environ, M5K_SIM="1", M5K_SCREEN=os.environ.get("SCR", "2480x1860@300"), M5K_FONTS=os.environ.get("KFONTS", "/tmp/kfonts"),
               M5K_PCPEN_BLE=PTY, M5K_SHOTS=SHOTS,
               M5K_TAPS="w14;h500,600,1.0,800,700;w30;300,300")
    os.makedirs(SHOTS, exist_ok=True)
    ksim = os.environ.get("KSIM", "/tmp/ksim")
    mp = os.environ.get("KMP", "qemu-arm /tmp/kbuild/out/micropython").split()
    app = await asyncio.create_subprocess_exec(*mp, "-X", "heapsize=64M", ksim + "/run_app.py", APP,
                                               os.environ.get("SD", "/tmp/sd"), env=env,
                                               stdout=open("/tmp/pcpen-ble-app.log", "wb"), stderr=subprocess.STDOUT)
    found = asyncio.get_running_loop().create_future()
    def on_adv(adv):
        n = adv.data.get(0x09)
        if n and str(n).startswith("M5 PC Pen") and not found.done():
            found.set_result((adv.address, n))
    dev.on("advertisement", on_adv)
    await dev.start_scanning(active=True)
    addr, name = await asyncio.wait_for(found, 60)
    await dev.stop_scanning()
    print("pc: found", addr, name)
    conn = await dev.connect(addr)
    peer = Peer(conn)
    mtu = await peer.request_mtu(517)
    print("pc: mtu", mtu)
    await peer.discover_services([NUS])
    svc = peer.get_services_by_uuid(NUS)[0]
    await svc.discover_characteristics()
    rx = [c for c in svc.characteristics if str(c.uuid).lower() == RX][0]
    tx = [c for c in svc.characteristics if str(c.uuid).lower() == TX][0]
    lines = []
    buf = bytearray()
    gq = asyncio.Queue()
    def on_note(v):
        buf.extend(v)
        while b"\n" in buf:
            i = buf.index(b"\n"); l = bytes(buf[:i]).decode(); del buf[:i + 1]
            lines.append(l)
            if not l.startswith("P"): print("<", l)
            if l.startswith("G "): gq.put_nowait(l)
    await tx.subscribe(on_note)
    async def write(data):
        step = mtu - 3
        for i in range(0, len(data), step):
            await rx.write_value(data[i:i + step], with_response=False)
    await write(b"S 1600 1000 testtab\n")
    t0 = time.time()
    frames = 0
    while time.time() - t0 < 60:
        try:
            g = await asyncio.wait_for(gq.get(), 5)
        except asyncio.TimeoutError:
            if app.returncode is not None: break
            continue
        f = g.split()
        w, h = int(f[1]), int(f[2])
        j = jpeg(w, h)
        t1 = time.time()
        await write(b"I %d\n" % len(j) + j)
        frames += 1
        print("pc: sent frame %dx%d %d bytes in %.2fs" % (w, h, len(j), time.time() - t1))
    print("pc: lines", len(lines), "B", sum(l.startswith("B") for l in lines), "P", sum(l.startswith("P") for l in lines),
          "frames", frames)
    if app.returncode is None:
        app.terminate()
    await app.wait()

asyncio.run(main())
