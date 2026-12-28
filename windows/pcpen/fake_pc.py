#!/usr/bin/env python3
"""PC に書く: Windows 側（M5PcPen.exe）の代わりをする試験用の PC 役。

Windows が無くても、Kindle 側のアプリ（apps/pcpen）とのやりとりを確かめられる。
- 1 秒ごとに UDP 47330 番へ名乗りを流し、TCP 47331 番で Kindle を待つ
- 受け取った行を表示し、終わったら（Ctrl+C か --seconds 秒）線を PNG に描く（Pillow があれば）

  python3 windows/pcpen/fake_pc.py [--to 127.0.0.1] [--size 1920x1080] [--png out.png] [--seconds 30]
"""
import argparse
import socket
import threading
import time

BEACON_PORT, TCP_PORT = 47330, 47331


def fake_screen(w, h, n):
    """PC の画面の代わりの絵（窓と字と色の帯）を JPEG にする。"""
    import io

    from PIL import Image, ImageDraw

    im = Image.new("RGB", (w, h), (40, 90, 160))
    d = ImageDraw.Draw(im)
    d.rectangle((w * 0.1, h * 0.1, w * 0.7, h * 0.8), fill="white", outline="black", width=max(1, w // 400))
    d.rectangle((w * 0.1, h * 0.1, w * 0.7, h * 0.16), fill=(200, 200, 200))
    for i in range(12):
        y = h * (0.2 + i * 0.045)
        d.rectangle((w * 0.13, y, w * (0.3 + 0.03 * ((i * 7 + n) % 10)), y + h * 0.02), fill=(30, 30, 30))
    for i in range(8):
        d.rectangle((w * 0.75, h * (0.1 + i * 0.1), w * 0.95, h * (0.18 + i * 0.1)), fill=(i * 32, 255 - i * 32, 128))
    d.rectangle((0, h * 0.95, w, h), fill=(20, 20, 20))
    b = io.BytesIO()
    im.convert("L").save(b, "JPEG", quality=85)
    return b.getvalue()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", default="255.255.255.255", help="名乗りを送る先（qemu の試験なら 127.0.0.1）")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--name", default="FAKE-PC")
    ap.add_argument("--png")
    ap.add_argument("--seconds", type=float, default=0)
    ap.add_argument("--send", action="append", default=[], help="つながって 2 秒後に送る行（例: C）")
    args = ap.parse_args()
    w, h = (int(v) for v in args.size.split("x"))
    stop = threading.Event()

    def beacon():
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        while not stop.is_set():
            u.sendto(f"M5PCPEN 1 {TCP_PORT} {w} {h} {args.name}".encode(), (args.to, BEACON_PORT))
            time.sleep(1)

    threading.Thread(target=beacon, daemon=True).start()
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", TCP_PORT))
    srv.listen(1)
    srv.settimeout(0.5)
    strokes, order, cur = {}, [], None
    t_end = time.time() + args.seconds if args.seconds else None
    lines_seen = []
    n_g = 0
    try:
        while not (t_end and time.time() > t_end):
            try:
                c, addr = srv.accept()
            except socket.timeout:
                continue
            print("connected", addr)
            c.sendall(f"S {w} {h} {args.name}\n".encode())
            c.settimeout(0.5)
            buf = b""
            t_conn = time.time()
            pending = list(args.send)
            while not (t_end and time.time() > t_end):
                if pending and time.time() - t_conn > 2:
                    c.sendall((pending.pop(0) + "\n").encode())
                try:
                    d = c.recv(4096)
                except socket.timeout:
                    continue
                if not d:
                    print("closed")
                    break
                buf += d
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.decode()
                    lines_seen.append(line)
                    if not line.startswith(("P ", "N", "O ")):
                        print("<", line)
                    a = line.split()
                    if not a:
                        continue
                    if a[0] == "G":  # 画面の絵: 1（必ず）か、4 回に 1 回は「変わった」ことにして送る
                        n_g += 1
                        if (len(a) > 3 and a[3] == "1") or n_g % 4 == 0:
                            jpg = fake_screen(int(a[1]), int(a[2]), n_g)
                            c.sendall(f"I {len(jpg)}\n".encode() + jpg)
                            print("> frame", a[1], a[2], len(jpg))
                        continue
                    if a[0] == "W":
                        c.sendall(f"K fake-{a[1]}.png\n".encode())
                        continue
                    if a[0] == "Z":
                        strokes.clear()
                        order.clear()
                    elif a[0] == "B":
                        cur = {"id": int(a[1]), "c": int(a[2]), "w": int(a[3]), "pts": [], "hidden": False}
                        strokes[cur["id"]] = cur
                        order.append(cur)
                    elif a[0] == "P" and cur:
                        v = [int(x) for x in a[1:]]
                        cur["pts"] += [(v[i], v[i + 1], v[i + 2]) for i in range(0, len(v) - 2, 3)]
                    elif a[0] == "E":
                        cur = None
                    elif a[0] in "XR":
                        for i in a[1:]:
                            if int(i) in strokes:
                                strokes[int(i)]["hidden"] = a[0] == "X"
            c.close()
    except KeyboardInterrupt:
        pass
    stop.set()
    n_p = sum(1 for x in lines_seen if x.startswith("P "))
    n_o = sum(1 for x in lines_seen if x.startswith("O "))
    vis = [s for s in order if not s["hidden"]]
    print(f"lines={len(lines_seen)} P={n_p} O={n_o} strokes={len(order)} visible={len(vis)}")
    if args.png:
        from PIL import Image, ImageDraw

        im = Image.new("RGB", (w, h), "white")
        d = ImageDraw.Draw(im, "RGBA")
        cols = [(32, 32, 32, 255), (229, 57, 53, 255), (30, 99, 214, 255), (255, 214, 0, 110)]
        for s in vis:
            pts = [(x * w / 10000, y * h / 10000) for x, y, _p in s["pts"]]
            width = 26 if s["c"] == 3 else [3, 5, 10][s["w"]]
            if len(pts) > 1:
                d.line(pts, fill=cols[s["c"]], width=int(width * h / 1080), joint="curve")
        im.save(args.png)
        print("wrote", args.png)


if __name__ == "__main__":
    main()
