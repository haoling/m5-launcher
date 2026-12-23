# PC で gbpoc.py を試す: Bumble の仮想コントローラーを pty に出し、もう 1 台の仮想コントローラーで
# Gadgetbridge（Bangle.js 版）のふりをする「疑似スマホ」を動かす。
#
#   pip install bumble==0.0.236
#   python3 sim_phone.py <micropython か python3> [ケース...]
#
# ケース: ascii（\uXXXX だけの JSON）、latin1（charset の無い UTF-8 の日本語）、long（日本語 2 万字）、err
# 疑似スマホは Gadgetbridge と同じく、受け取った行の \n の前の 1 字を捨てる（\r\n で送らないと } が消える）、
# 20 バイトずつ書き込む、応答は \xHH・8 進・生の Latin-1 バイトを混ぜて返す。
import asyncio
import os
import subprocess
import sys

from bumble.controller import Controller
from bumble.core import UUID
from bumble.device import Device, Peer
from bumble.hci import Address
from bumble.link import LocalLink
from bumble.transport import open_transport

HERE = os.path.dirname(os.path.abspath(__file__))
PTY = "/tmp/gbpoc-pty"
NUS = UUID("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
RX = UUID("6e400002-b5a3-f393-e0a9-e50e24dcca9e")
TX = UUID("6e400003-b5a3-f393-e0a9-e50e24dcca9e")

JP = "日本語のテスト、絵文字😀も。"
CASES = {
    "ascii": ("https://example.com/ascii", '{"w":"\\u6674\\u308c","n":1}', {"w": "晴れ", "n": 1}),
    "latin1": ("https://example.com/latin1", None, {"msg": JP}),
    "long": ("https://example.com/long", None, None),
    "err": ("https://example.com/err", None, None),
    "notify": (None, None, None),  # スマホから通知を送り込む（hello で待つ）
    "weather": ("https://example.com/weather", None, None),  # 時計セイバーの天気（runtime/gb/weather.py ble）
}
WEATHER = {"weather": {"days": [{"d": "2026-12-24", "c": "101", "w": "晴れ 時々 くもり", "pop": 10, "lo": 3, "hi": 12}]}}
SD = "/tmp/gbpoc-sd"
NOTIFY = 'GB({"t":"notify","id":1,"src":"LINE","title":%s,"body":%s})'



def esp_str(s):
    """Gadgetbridge が Espruino に送る文字列の書き方をまねる（\\xHH・8 進・生の Latin-1・\\uXXXX）。"""
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch in '"\\':
            out.append("\\" + ch)
        elif o == 0:
            out.append("\\0")
        elif o < 0x20:
            out.append("\\x%02x" % o)
        elif o < 0x7F:
            out.append(ch)
        elif o < 0x100:
            out.append(ch)  # 生のバイト（Latin-1 で送られる）
        else:
            out.append("\\u%04x" % o)
    out.append('"')
    return "".join(out)


def make_resp(url):
    if url.endswith("/ascii"):
        return CASES["ascii"][1]
    if url.endswith("/latin1"):
        # charset の無い応答: UTF-8 のバイトが 1 字ずつ Latin-1 の字になる
        import json
        return json.dumps({"msg": JP}, ensure_ascii=False).encode("utf-8").decode("latin-1") + "\x0b\x01"
    if url.endswith("/weather"):
        import json
        return json.dumps(WEATHER, ensure_ascii=False).encode("utf-8").decode("latin-1")
    if url.endswith("/long"):
        return "あ" * 20000
    return None


async def main():
    prog = sys.argv[1] if len(sys.argv) > 1 else "python3"
    cases = sys.argv[2:] or list(CASES)
    link = LocalLink()
    if os.path.islink(PTY):
        os.unlink(PTY)  # 前回の残り
    tr = await open_transport("pty:" + PTY)
    kctl = Controller("kindle", host_source=tr.source, host_sink=tr.sink, link=link,
                      public_address="C0:FF:EE:12:34:56")
    # Bumble の仮想リンクは LE の送り元をいつもランダムアドレスにするので、
    # 公開アドレスでアドバタイズする Kindle 役からの送り元は公開アドレスにする
    orig = link.send_acl_data

    def send_acl_data(sender, dest, transport, data):
        if sender is kctl:
            c = link.find_le_controller(dest)
            if c is not None:
                asyncio.get_running_loop().call_soon(
                    lambda: c.on_link_acl_data(kctl.public_address, transport, data))
            return
        orig(sender, dest, transport, data)

    link.send_acl_data = send_acl_data
    phone_ctl = Controller("phone", link=link, public_address="F0:F1:F2:F3:F4:F5")
    dev = Device.with_hci("phone", Address("F0:F1:F2:F3:F4:F5"), phone_ctl, phone_ctl)
    await dev.power_on()
    subprocess.run(["stty", "-F", PTY, "raw", "-echo", "min", "0", "time", "0"], check=True)
    results = {}

    for case in cases:
        url = CASES[case][0]
        args = ("http", url, "20") if url else ("hello", "8")
        script = os.path.join(HERE, "gbpoc.py")
        if case == "weather":
            import json
            os.makedirs(SD + "/config", exist_ok=True)
            for f in ("clock_weather.json", "clock_weather.try"):
                if os.path.exists(SD + "/config/" + f):
                    os.remove(SD + "/config/" + f)
            with open(SD + "/config/phone.json", "w") as f:
                json.dump({"url": url}, f)
            script = os.path.join(HERE, "..", "..", "runtime", "gb", "weather.py")
            args = ("ble", SD)
        proc = await asyncio.create_subprocess_exec(
            *prog.split(), script, *((args + (PTY,)) if case == "weather" else ((PTY,) + args)),
            stdout=open("/tmp/gbpoc-%s.log" % case, "wb"), stderr=asyncio.subprocess.STDOUT)
        found = asyncio.get_running_loop().create_future()

        def on_adv(adv):
            name = adv.data.get(0x09) or b""
            name = name.decode() if isinstance(name, bytes) else str(name)
            if name.startswith("Bangle.js") and not found.done():
                found.set_result((adv.address, name))

        dev.on("advertisement", on_adv)
        await dev.start_scanning()
        addr, name = await asyncio.wait_for(found, 10)
        await dev.stop_scanning()
        dev.remove_listener("advertisement", on_adv)
        print("phone: 見つけた %s %s" % (name, addr))
        conn = await dev.connect(addr)
        peer = Peer(conn)
        await peer.request_mtu(131)
        await peer.discover_services([NUS])
        svc = peer.get_services_by_uuid(NUS)[0]
        await svc.discover_characteristics()
        rx = svc.get_characteristics_by_uuid(RX)[0]
        tx = svc.get_characteristics_by_uuid(TX)[0]
        buf = bytearray()
        lines = asyncio.Queue()

        def on_note(v):
            buf.extend(v)
            while b"\n" in buf:
                i = buf.index(b"\n")
                ln = bytes(buf[:i - 1]) if i > 0 else b""  # Gadgetbridge は \n の前の 1 字を捨てる
                del buf[:i + 1]
                lines.put_nowait(ln.decode("latin-1"))

        await tx.subscribe(on_note)

        async def write_line(s):
            data = ("\x10" + s + "\n").encode("latin-1", errors="strict") if all(ord(c) < 256 for c in s) else None
            for i in range(0, len(data), 20):
                await rx.write_value(data[i:i + 20], with_response=False)

        await write_line("setTime(1797000000);E.setTimeZone(9.0);")
        import json
        if not url:
            await asyncio.sleep(0.5)
            await write_line(NOTIFY % (esp_str("はおりん"), esp_str("Kindle に届く？\n2 行目")))
        while url:
            try:
                ln = await asyncio.wait_for(lines.get(), 15)
            except asyncio.TimeoutError:
                print("phone: 行が来ない")
                break
            print("phone: 受信 %r" % ln[:120])
            try:
                d = json.loads(ln)
            except ValueError:
                print("phone: JSON として読めない（行末が欠けた？）")
                continue
            if d.get("t") != "http":
                continue
            resp = make_resp(d["url"])
            if resp is None:
                body = 'GB({"t":"http","id":%s,"err":"Internal error"})' % esp_str(d["id"])
            else:
                body = 'GB({"t":"http","id":%s,"resp":%s})' % (esp_str(d["id"]), esp_str(resp))
            await write_line(body)
            break
        await asyncio.wait_for(proc.wait(), 60)
        text = open("/tmp/gbpoc-%s.log" % case, "rb").read().decode("utf-8", errors="replace")
        print(text[-1500:])
        try:
            await asyncio.wait_for(conn.disconnect(), 3)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.5)
        ok = proc.returncode == 0
        if case == "ascii":
            ok = ok and "晴れ" in text
        elif case == "latin1":
            ok = ok and JP in text
        elif case == "long":
            ok = ok and "応答 20000 字" in text
        elif case == "notify":
            ok = ok and "Kindle に届く？" in text and "LINE" in text
        elif case == "weather":
            try:
                import json
                ok = ok and json.load(open(SD + "/config/clock_weather.json"))["data"] == WEATHER["weather"]
            except (OSError, ValueError, KeyError):
                ok = False
        elif case == "err":
            ok = proc.returncode == 1 and "Internal error" in text
        results[case] = ok
    print("結果:", results)
    await tr.close()
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
