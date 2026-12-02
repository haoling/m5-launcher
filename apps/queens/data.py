# クイーン置き: ステージ（levels.bin）・記録（/sd/config/queens.json）・クイーンの絵を読む
#
# microSD と画面は同じ SPI バスなので、ここの読み書きは描いている途中（startWrite 中）に呼ばないこと。

import json
import os
import struct

SAVE = "/sd/config/queens.json"
# クイーンの絵。上から探して、最初に描けたものを使う（/sd/config に置けば入れ替えられる）
QUEEN_IMAGES = ("/sd/config/queens.jpg", "/sd/config/queens.png", "queen.jpg")


class Levels:
    """levels.bin（tools/make_queens_levels.py が作る）を読む。"""

    def __init__(self, path):
        with open(path, "rb") as f:
            d = f.read()
        if d[:4] != b"QNS1":
            raise ValueError("levels.bin の形が違います")
        (cnt,) = struct.unpack("<H", d[4:6])
        self.data = d
        self.offs = []
        self.sizes = []
        p = 6
        for _ in range(cnt):
            n = d[p]
            self.offs.append(p)
            self.sizes.append(n)
            p += 2 + n + (n * n + 1) // 2
        # 大きさごとのまとまり [(N, 最初の番号, 数)]（ファイルは大きさ順に並んでいる）
        self.groups = []
        for i, n in enumerate(self.sizes):
            if self.groups and self.groups[-1][0] == n:
                g = self.groups[-1]
                self.groups[-1] = (n, g[1], g[2] + 1)
            else:
                self.groups.append((n, i, 1))

    def __len__(self):
        return len(self.offs)

    def get(self, i):
        """(N, 難しさ 0〜255, 答え [行ごとの列], エリア [マスごとの番号])。"""
        d = self.data
        p = self.offs[i]
        n = d[p]
        diff = d[p + 1]
        sol = list(d[p + 2 : p + 2 + n])
        reg = []
        q = p + 2 + n
        for k in range(n * n):
            b = d[q + k // 2]
            reg.append(b >> 4 if k % 2 == 0 else b & 15)
        return n, diff, sol, reg

    def group_of(self, i):
        for gi, (n, first, cnt) in enumerate(self.groups):
            if first <= i < first + cnt:
                return gi
        return 0


class Store:
    """クリアの記録と、遊んでいる途中の盤面。

    {"best": {"12": 95, ...},   ステージの番号（0 から）→ いちばん速いクリアの秒数
     "last": 12,                 最後に遊んだステージ
     "play": {"12": {"c": "0120...", "t": 34}, ...},  途中の盤面（マスごとに 0 空 / 1 ✕ / 2 クイーン）と経過秒数
     "assist": true,             おたすけ（クイーンが置けないマスに点を出す）
     "drag_mode": "fast"}        なぞっている間の電子ペーパーの更新モード（省略可。手で書く。
                                 "fastest" / "fast" / "text" / "quality"。省略すると main.DRAG_MODE）
    """

    def __init__(self):
        self.best = {}
        self.last = 0
        self.play = {}
        self.assist = True
        self.drag_mode = None
        try:
            with open(SAVE) as f:
                d = json.load(f)
            self.best = d.get("best", {}) or {}
            self.last = int(d.get("last", 0))
            self.play = d.get("play") or {}
            if not isinstance(self.play, dict):
                self.play = {}
            self.assist = bool(d.get("assist", True))
            m = d.get("drag_mode")
            if m in ("fastest", "fast", "text", "quality"):
                self.drag_mode = m
        except Exception as e:  # noqa: BLE001
            print("queens: no save", e)

    def cleared(self, i):
        return str(i) in self.best

    def record(self, i, sec):
        """クリアを記録する。ベストを更新したら True。"""
        k = str(i)
        old = self.best.get(k)
        if old is None or sec < old:
            self.best[k] = sec
            return True
        return False

    def set_play(self, i, cells, sec):
        """途中の盤面を残す（cells が None なら消す）。古いものから捨てて 30 面までにする。"""
        k = str(i)
        self.play.pop(k, None)
        if cells is not None:
            # n は残した順番（MicroPython の dict は順番を覚えていないため）
            n = max([v.get("n", 0) for v in self.play.values()] + [0]) + 1
            self.play[k] = {"c": cells, "t": sec, "n": n}
            while len(self.play) > 30:
                old = min(self.play, key=lambda key: self.play[key].get("n", 0))
                del self.play[old]

    def save(self):
        try:
            try:
                os.mkdir("/sd/config")
            except OSError:
                pass
            d = {"best": self.best, "last": self.last, "play": self.play, "assist": self.assist}
            if self.drag_mode:
                d["drag_mode"] = self.drag_mode
            tmp = SAVE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(d, f)
            try:
                os.remove(SAVE)
            except OSError:
                pass
            os.rename(tmp, SAVE)
        except Exception as e:  # noqa: BLE001
            print("queens: save failed", e)


def image_size(data):
    """(種類, 幅, 高さ)。種類は "jpeg" / "jpeg-progressive" / "png" / None。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return "png", w, h
    if data[:2] != b"\xff\xd8":
        return None, 0, 0
    i = 2
    n = len(data)
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        (seg,) = struct.unpack(">H", data[i + 2 : i + 4])
        if m in (0xC0, 0xC1, 0xC2, 0xC3):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return ("jpeg-progressive" if m == 0xC2 else "jpeg"), w, h
        i += 2 + seg
    return None, 0, 0


def load_queen(app_dir):
    """クイーンの絵 (中身, 幅, 高さ, パス) を返す。描けるものが無ければ None。"""
    for p in QUEEN_IMAGES:
        path = p if p.startswith("/") else app_dir + "/" + p
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            continue
        kind, w, h = image_size(data)
        if kind in ("jpeg", "png") and w > 0 and h > 0:
            print("queens: image", path, w, h)
            return data, w, h, path
        print("queens: cannot draw", path, kind)
    return None
