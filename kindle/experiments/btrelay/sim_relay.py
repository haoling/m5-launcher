# PC で Kindle 側の中継（kindle/runtime/btrelay）とスマホ側の中継の中身（android/relay/core）を通しで試す。
#
#   pip install bumble==0.0.236
#   kotlinc android/relay/core/src/main/kotlin/jp/m5launcher/relay/*.kt -include-runtime -d /tmp/core.jar
#   python3 sim_relay.py <micropython か python3> /tmp/core.jar
#
# Bumble の仮想コントローラーを pty に出して relayd.py に渡し、もう 1 台（疑似スマホ）でつないで
# L2CAP（PSM 0x0085）を開く。チャンネルの中身は TCP に出し、それを Kotlin の Mux（PcMain）が読む。
# あとは curl -x で、手元の http / https のサーバーから取ってくる。
import asyncio
import hashlib
import http.server
import os
import ssl
import subprocess
import sys
import threading

from bumble import l2cap
from bumble.controller import Controller
from bumble import rfcomm
from bumble.core import BT_BR_EDR_TRANSPORT, BT_LE_TRANSPORT, UUID
from bumble.device import Device
from bumble.hci import Address
from bumble.link import LocalLink
from bumble.transport import open_transport

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, "..", "..", "runtime", "btrelay")
PTY = "/tmp/btrelay-pty"
STATE = "/tmp/btrelay-state"
WWW = "/tmp/btrelay-www"
PROXY_PORT, HTTP_PORT, HTTPS_PORT, BRIDGE_PORT = 18080, 18081, 18443, 19876
MODE = os.environ.get("SIM_LINK", "coc")  # coc（BLE の L2CAP）か rfcomm（普通の Bluetooth）
RELAY_UUID = UUID("a0f2e7c1-5b6d-4c38-9e0a-6b3d2f1c8e01")


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WWW, **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n)
        out = ("%d %s" % (len(body), hashlib.sha256(body).hexdigest())).encode()
        self.send_response(201)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


def servers():
    os.makedirs(WWW, exist_ok=True)
    with open(WWW + "/big.bin", "wb") as f:
        f.write(os.urandom(1500 * 1024))
    with open(WWW + "/small.json", "w") as f:
        f.write('{"weather":{"w":"晴れ"}}')
    h = http.server.ThreadingHTTPServer(("127.0.0.1", HTTP_PORT), Handler)
    threading.Thread(target=h.serve_forever, daemon=True).start()
    if not os.path.exists("/tmp/btrelay-cert.pem"):
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                        "-subj", "/CN=localhost", "-keyout", "/tmp/btrelay-key.pem", "-out", "/tmp/btrelay-cert.pem"],
                       check=True, capture_output=True)
    hs = http.server.ThreadingHTTPServer(("127.0.0.1", HTTPS_PORT), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain("/tmp/btrelay-cert.pem", "/tmp/btrelay-key.pem")
    hs.socket = ctx.wrap_socket(hs.socket, server_side=True)
    threading.Thread(target=hs.serve_forever, daemon=True).start()


def curl(*args):
    r = subprocess.run(["curl", "-sS", "-k", "--noproxy", "", "-x", "http://127.0.0.1:%d" % PROXY_PORT,
                        "--max-time", "120", *args], capture_output=True)
    return r.returncode, r.stdout, r.stderr.decode(errors="replace")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def tests():
    big = open(WWW + "/big.bin", "rb").read()
    res = {}
    rc, out, err = curl("http://127.0.0.1:%d/small.json" % HTTP_PORT)
    res["http small"] = rc == 0 and "晴れ" in out.decode()
    rc, out, err = curl("https://localhost:%d/small.json" % HTTPS_PORT)
    res["https small"] = rc == 0 and "晴れ" in out.decode()
    import time as _t
    t0 = _t.time()
    rc, out, err = curl("-w", "", "https://localhost:%d/big.bin" % HTTPS_PORT)
    print("https 1.5MB: %.2f s（%.0f KB/s）" % (_t.time() - t0, len(out) / 1024 / max(0.001, _t.time() - t0)))
    res["https 1.5MB"] = rc == 0 and sha(out) == sha(big)
    rc, out, err = curl("http://127.0.0.1:%d/big.bin" % HTTP_PORT)
    res["http 1.5MB"] = rc == 0 and sha(out) == sha(big)
    up = os.urandom(300 * 1024)
    with open("/tmp/btrelay-up.bin", "wb") as f:
        f.write(up)
    rc, out, err = curl("--data-binary", "@/tmp/btrelay-up.bin", "https://localhost:%d/up" % HTTPS_PORT)
    res["https POST 300KB"] = rc == 0 and out.decode() == "%d %s" % (len(up), sha(up))
    rc, out, err = curl("-o", "/dev/null", "-w", "%{http_code}", "https://127.0.0.1:1/")
    res["connect refused → 502"] = b"502" in out or "502" in err
    rc, out, err = curl("-w", "%{http_code}", "-o", "/dev/null", "http://127.0.0.1:%d/nothing" % HTTP_PORT)
    res["404 passes"] = out == b"404"
    # 4 本同時
    procs = [subprocess.Popen(["curl", "-sS", "-k", "--noproxy", "", "-x", "http://127.0.0.1:%d" % PROXY_PORT,
                               "https://localhost:%d/big.bin" % HTTPS_PORT], stdout=subprocess.PIPE)
             for _ in range(4)]
    outs = [p.communicate()[0] for p in procs]
    res["4 at once"] = all(sha(o) == sha(big) for o in outs)
    return res


async def main():
    prog = sys.argv[1] if len(sys.argv) > 1 else "python3"
    jar = sys.argv[2] if len(sys.argv) > 2 else "/tmp/core.jar"
    servers()
    os.makedirs(STATE, exist_ok=True)
    link = LocalLink()
    if os.path.islink(PTY):
        os.unlink(PTY)
    tr = await open_transport("pty:" + PTY)
    kctl = Controller("kindle", host_source=tr.source, host_sink=tr.sink, link=link,
                      public_address="C0:FF:EE:12:34:56")
    orig = link.send_acl_data

    def send_acl_data(sender, dest, transport, data):  # Kindle 役は中継用の固定ランダムアドレスで出る（LE だけ）
        if sender is kctl and transport == BT_LE_TRANSPORT:
            c = link.find_le_controller(dest)
            if c is not None:
                asyncio.get_running_loop().call_soon(lambda: c.on_link_acl_data(kctl.random_address, transport, data))
            return
        orig(sender, dest, transport, data)

    link.send_acl_data = send_acl_data
    phone_ctl = Controller("phone", link=link, public_address="F0:F1:F2:F3:F4:F5")
    dev = Device.with_hci("phone", Address("F0:F1:F2:F3:F4:F5"), phone_ctl, phone_ctl)
    dev.classic_enabled = True
    await dev.power_on()
    subprocess.run(["stty", "-F", PTY, "raw", "-echo", "min", "0", "time", "0"], check=True)
    relayd = await asyncio.create_subprocess_exec(
        *prog.split(), os.path.join(RUNTIME, "relayd.py"), PTY, str(PROXY_PORT), STATE, "60",
        stdout=open("/tmp/btrelay-relayd.log", "wb"), stderr=asyncio.subprocess.STDOUT)

    found = asyncio.get_running_loop().create_future()

    def on_adv(adv):
        uuids = adv.data.get(0x07) or []
        if RELAY_UUID in uuids:
            found_le.append(adv.address)
        m = adv.data.get(0xFF)  # 応答に入っている公開アドレス（会社番号 0xFFFF＋6 バイト）
        if found_le and m and not found.done():
            found.set_result((found_le[0], m))

    found_le = []
    dev.on("advertisement", on_adv)
    await dev.start_scanning(active=True)
    le_addr, manuf = await asyncio.wait_for(found, 15)
    await dev.stop_scanning()
    print("phone: 見つけた", le_addr, "応答", manuf)
    if MODE == "rfcomm":
        raw = manuf[1] if isinstance(manuf, tuple) else bytes(manuf)[2:]
        pub = Address(bytes(raw[:6]), Address.PUBLIC_DEVICE_ADDRESS)
        print("phone: 普通の Bluetooth で", pub)
        conn = await dev.connect(pub, transport=BT_BR_EDR_TRANSPORT)
        ch = await rfcomm.find_rfcomm_channel_with_uuid(conn, str(RELAY_UUID))
        print("phone: SDP で見つけたチャンネル", ch)
        mx = await rfcomm.Client(conn).start()
        chan = await mx.open_dlc(ch)
        print("phone: RFCOMM 開いた")
    else:
        conn = await dev.connect(le_addr)
        chan = await conn.create_l2cap_channel(spec=l2cap.LeCreditBasedChannelSpec(psm=0x0085, mtu=2048, mps=247,
                                                                                   max_credits=10))
        print("phone: L2CAP 開いた（Kindle の MTU %d MPS %d）" % (chan.peer_mtu, chan.peer_mps))

    # チャンネル ⇄ TCP（Kotlin の Mux がつなぎにくる）
    got = asyncio.get_running_loop().create_future()

    async def on_client(r, w):
        chan.sink = lambda sdu: w.write(sdu)
        got.set_result(True)
        while True:
            d = await r.read(4096)
            if not d:
                break
            chan.write(d)
            await chan.drain()

    srv = await asyncio.start_server(on_client, "127.0.0.1", BRIDGE_PORT)
    mux = await asyncio.create_subprocess_exec("java", "-cp", jar, "jp.m5launcher.relay.PcMainKt", "127.0.0.1",
                                               str(BRIDGE_PORT), stderr=open("/tmp/btrelay-mux.log", "wb"))
    await asyncio.wait_for(got, 15)
    for _ in range(50):
        if open(STATE + "/state").read().strip() == "up":
            break
        await asyncio.sleep(0.1)
    print("Kindle の状態:", open(STATE + "/state").read().strip())
    res = await asyncio.get_running_loop().run_in_executor(None, tests)
    for k, v in res.items():
        print("%-24s %s" % (k, "OK" if v else "NG"))
    # 切れたら、curl には 503 がすぐ返る
    await conn.disconnect()
    await asyncio.sleep(1)
    rc, out, err = await asyncio.get_running_loop().run_in_executor(
        None, lambda: curl("-o", "/dev/null", "-w", "%{http_code}", "https://localhost:%d/small.json" % HTTPS_PORT))
    res["phone gone → 503"] = b"503" in out or "503" in err
    print("%-24s %s" % ("phone gone → 503", "OK" if res["phone gone → 503"] else "NG"))
    relayd.terminate()
    mux.terminate()
    await relayd.wait()
    srv.close()
    await tr.close()
    print(open("/tmp/btrelay-relayd.log", "rb").read().decode(errors="replace")[-2500:])
    print("結果:", "全部 OK" if all(res.values()) else res)
    return 0 if all(res.values()) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
