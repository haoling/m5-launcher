# スリザーリンク: ステージ（levels.bin）と記録（/sd/config/slither.json）を読む
#
# microSD と画面は同じ SPI バスなので、ここの読み書きは描いている途中（startWrite 中）に呼ばないこと。

import json
import os
import struct

SAVE = "/sd/config/slither.json"


class Levels:
    """levels.bin（tools/make_slither_levels.py が作る）を読む。"""

    def __init__(self, path):
        with open(path, "rb") as f:
            d = f.read()
        if d[:4] != b"SLK1":
            raise ValueError("levels.bin の形が違います")
        (cnt,) = struct.unpack("<H", d[4:6])
        self.data = d
        self.offs = []
        self.sizes = []
        p = 6
        for _ in range(cnt):
            rows, cols = d[p], d[p + 1]
            ne = (rows + 1) * cols + rows * (cols + 1)
            self.offs.append(p)
            self.sizes.append((rows, cols))
            p += 3 + (rows * cols + 1) // 2 + (ne + 7) // 8
        # 大きさごとのまとまり [((R, C), 最初の番号, 数)]（ファイルは大きさ順に並んでいる）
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
        """(行数, 列数, 難しさ 0〜255, 数字 [マスごと、None は数字なし], 答え [辺ごとに 1 / 0])。"""
        d = self.data
        p = self.offs[i]
        rows, cols, diff = d[p], d[p + 1], d[p + 2]
        p += 3
        clues = []
        for k in range(rows * cols):
            b = d[p + k // 2]
            v = b >> 4 if k % 2 == 0 else b & 15
            clues.append(None if v > 3 else v)
        p += (rows * cols + 1) // 2
        ne = (rows + 1) * cols + rows * (cols + 1)
        sol = [(d[p + e // 8] >> (e % 8)) & 1 for e in range(ne)]
        return rows, cols, diff, clues, sol

    def group_of(self, i):
        for gi, (n, first, cnt) in enumerate(self.groups):
            if first <= i < first + cnt:
                return gi
        return 0


class Store:
    """クリアの記録と、遊んでいる途中の盤面。

    {"best": {"12": 95, ...},   ステージの番号（0 から）→ いちばん速いクリアの秒数
     "last": 12,                 最後に遊んだステージ
     "play": {"12": {"c": "0120...", "t": 34}, ...},  途中の盤面（辺ごとに 0 空 / 1 線 / 2 ×）と経過秒数
     "assist": true}             おたすけ（合った数字を薄く、合わない数字を反転して出す）
    """

    def __init__(self):
        self.best = {}
        self.last = 0
        self.play = {}
        self.assist = True
        try:
            with open(SAVE) as f:
                d = json.load(f)
            self.best = d.get("best", {}) or {}
            self.last = int(d.get("last", 0))
            self.play = d.get("play") or {}
            if not isinstance(self.play, dict):
                self.play = {}
            self.assist = bool(d.get("assist", True))
        except Exception as e:  # noqa: BLE001
            print("slither: no save", e)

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
            tmp = SAVE + ".tmp"
            with open(tmp, "w") as f:
                json.dump(d, f)
            try:
                os.remove(SAVE)
            except OSError:
                pass
            os.rename(tmp, SAVE)
        except Exception as e:  # noqa: BLE001
            print("slither: save failed", e)
