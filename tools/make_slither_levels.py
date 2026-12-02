#!/usr/bin/env python3
"""スリザーリンク（apps/slither）のステージを作り、levels.bin に書き出す。

ルール: 点の並んだ盤に、点と点を結ぶ線で 1 本の輪（枝分かれも交差もしない）を描く。
マスの数字は、そのマスの 4 辺のうち輪が通る辺の数。数字の無いマスはいくつでもよい。

作るステージは、
  - 答えがちょうど 1 つ
  - 当てずっぽう（深い仮置き）をしなくても、下の推理だけで解ける
ものだけにする。推理の重さで難しさを点数にし、同じ大きさの中で易しい順に並べる。

  1. 数字: 引いた線が数字と同じなら残りの辺は×、引ける辺が数字ぶんしか無ければ全部引く
  2. 点: 線が 2 本の点の残りは×。線が 1 本で残りの辺が 1 本ならそこへ伸ばす。
     線が 0 本で残りの辺が 1 本ならその辺は×
  3. 輪: 同じ線の両端をつなぐと小さな輪が閉じてしまう辺は×
  4. 仮置き: その辺に線を引く（×にする）と 1〜3 だけで行き詰まるなら、逆に決まる

作り方: 盤のマスをひとかたまりに塗り広げ、塗った所とそれ以外の境目を答えの輪にする
（かたまりに穴も、角だけで触れる所も無ければ、境目は 1 本の輪になる）。数字は全部のマスに
付けてから、推理だけで解けるあいだ、ばらばらの順で消していく。

levels.bin の形（数値はリトルエンディアン）:
  "SLK1"  u16 ステージ数
  ステージごとに:
    u8 行数 R, u8 列数 C, u8 難しさ（0〜255。大きいほど難しい）
    ceil(R*C/2) バイト: マスの数字を 4 ビットずつ（0〜3、数字なしは 15）。左上から行ごとに。上位 4 ビットが先
    ceil(E/8) バイト: 答えの輪が通る辺を 1 ビットずつ（下位ビットが先）。E = (R+1)*C + R*(C+1)。
      辺の番号は、横の辺（行 r=0..R、列 c=0..C-1）が r*C+c、続けて縦の辺（行 r=0..R-1、
      列 c=0..C）が (R+1)*C + r*(C+1)+c

使い方:
  tools/make_slither_levels.py                 # apps/slither/levels.bin を作り直す（数分かかる）
  tools/make_slither_levels.py --seed 2 -o x.bin --counts 5:10,7:10
"""

import argparse
import random
import struct
import sys
import time
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "apps" / "slither" / "levels.bin"
DEFAULT_COUNTS = "5:80,6:80,7:100,8:80,10:60"

UNK = -1
OFF = 0
ON = 1


class Grid:
    """R×C の盤の、辺・点・マスのつながり。"""

    def __init__(self, rows, cols):
        self.rows = rows
        self.cols = cols
        nh = (rows + 1) * cols
        self.nh = nh
        self.ne = nh + rows * (cols + 1)
        self.ndots = (rows + 1) * (cols + 1)

        def h(r, c):
            return r * cols + c

        def v(r, c):
            return nh + r * (cols + 1) + c

        def dot(r, c):
            return r * (cols + 1) + c

        self.cell_edges = []
        for r in range(rows):
            for c in range(cols):
                self.cell_edges.append((h(r, c), h(r + 1, c), v(r, c), v(r, c + 1)))
        self.edge_dots = [None] * self.ne
        self.edge_cells = [[] for _ in range(self.ne)]
        for r in range(rows + 1):
            for c in range(cols):
                self.edge_dots[h(r, c)] = (dot(r, c), dot(r, c + 1))
        for r in range(rows):
            for c in range(cols + 1):
                self.edge_dots[v(r, c)] = (dot(r, c), dot(r + 1, c))
        for i, es in enumerate(self.cell_edges):
            for e in es:
                self.edge_cells[e].append(i)
        self.dot_edges = [[] for _ in range(self.ndots)]
        for e, (a, b) in enumerate(self.edge_dots):
            self.dot_edges[a].append(e)
            self.dot_edges[b].append(e)


# ---------------------------------------------------------------- 答えの輪を作る


def loop_edges(g, inside):
    """塗ったマスとそれ以外（盤の外も含む）の境目の辺。"""
    on = [0] * g.ne
    for i, es in enumerate(g.cell_edges):
        if not inside[i]:
            continue
        for e in es:
            on[e] ^= 1
    return on


def is_single_loop(g, on):
    deg = [0] * g.ndots
    total = 0
    for e in range(g.ne):
        if on[e]:
            a, b = g.edge_dots[e]
            deg[a] += 1
            deg[b] += 1
            total += 1
    if total == 0 or any(d not in (0, 2) for d in deg):
        return False
    start = next(d for d in range(g.ndots) if deg[d])
    seen = {start}
    stack = [start]
    n = 0
    while stack:
        d = stack.pop()
        for e in g.dot_edges[d]:
            if on[e]:
                n += 1
                a, b = g.edge_dots[e]
                o = b if a == d else a
                if o not in seen:
                    seen.add(o)
                    stack.append(o)
    return n // 2 == total


def random_loop(g, rng):
    """マスを塗り広げて、その境目を 1 本の輪にする。"""
    rows, cols = g.rows, g.cols
    n = rows * cols
    while True:
        target = int(n * rng.uniform(0.38, 0.62))
        inside = [False] * n
        start = rng.randrange(n)
        inside[start] = True
        size = 1
        fails = 0
        while size < target and fails < n * 4:
            front = []
            for i in range(n):
                if inside[i]:
                    continue
                r, c = divmod(i, cols)
                k = 0
                for rr, cc in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)):
                    if 0 <= rr < rows and 0 <= cc < cols and inside[rr * cols + cc]:
                        k += 1
                if k:
                    front.append((k, i))
            if not front:
                break
            # 細長く伸びるように、隣の塗りが 1 つだけのマスを選びやすくする
            thin = [i for k, i in front if k == 1]
            pick = rng.choice(thin) if thin and rng.random() < 0.8 else rng.choice(front)[1]
            inside[pick] = True
            if is_single_loop(g, loop_edges(g, inside)):
                size += 1
            else:
                inside[pick] = False
                fails += 1
        on = loop_edges(g, inside)
        if size >= max(2, target * 3 // 4) and is_single_loop(g, on):
            return on


# ---------------------------------------------------------------- 推理で解く


class Contradiction(Exception):
    pass


class Solver:
    def __init__(self, g, clues):
        self.g = g
        self.clues = clues  # マスごとの数字（None は数字なし）

    # 1・2: 数字と点で決まる辺を、決まらなくなるまで埋める
    def propagate(self, st, cells, dots):
        g = self.g
        clues = self.clues
        cells = list(cells)
        dots = list(dots)
        changed = 0
        while cells or dots:
            while cells:
                i = cells.pop()
                k = clues[i]
                if k is None:
                    continue
                on = unk = 0
                for e in g.cell_edges[i]:
                    s = st[e]
                    if s == ON:
                        on += 1
                    elif s == UNK:
                        unk += 1
                if on > k or on + unk < k:
                    raise Contradiction
                if unk and (on == k or on + unk == k):
                    val = OFF if on == k else ON
                    for e in g.cell_edges[i]:
                        if st[e] == UNK:
                            self.set(st, e, val, cells, dots)
                            changed += 1
            while dots:
                d = dots.pop()
                on = unk = 0
                for e in g.dot_edges[d]:
                    s = st[e]
                    if s == ON:
                        on += 1
                    elif s == UNK:
                        unk += 1
                if on > 2 or (on == 1 and unk == 0):
                    raise Contradiction
                if not unk:
                    continue
                if on == 2 or (on == 0 and unk == 1):
                    val = OFF
                elif on == 1 and unk == 1:
                    val = ON
                else:
                    continue
                for e in g.dot_edges[d]:
                    if st[e] == UNK:
                        self.set(st, e, val, cells, dots)
                        changed += 1
                        if val == ON:
                            self.check_loop(st, e)
        return changed

    def set(self, st, e, val, cells, dots):
        st[e] = val
        cells.extend(self.g.edge_cells[e])
        dots.extend(self.g.edge_dots[e])

    def other_end(self, st, d, came):
        """点 d から線をたどって、反対の端の点を返す（輪になっていれば d 自身）。"""
        g = self.g
        e = came
        cur = d
        for _ in range(g.ne + 1):
            a, b = g.edge_dots[e]
            cur = b if a == cur else a
            if cur == d:
                return d
            nxt = None
            for f in g.dot_edges[cur]:
                if f != e and st[f] == ON:
                    nxt = f
                    break
            if nxt is None:
                return cur
            e = nxt
        raise Contradiction  # 枝分かれをたどって回り続けた

    def check_loop(self, st, e):
        """辺 e に線を引いたとき、輪が閉じたなら、それが答えになりうるか確かめる。"""
        a, _ = self.g.edge_dots[e]
        if self.other_end(st, a, e) != a:
            return
        # 閉じた輪の長さと、引いた線の数が同じで、数字が全部合っていれば答え
        n = 1
        cur = a
        prev = e
        g = self.g
        x, y = g.edge_dots[e]
        cur = y if x == a else x
        while cur != a:
            if n > g.ne:
                raise Contradiction
            for f in g.dot_edges[cur]:
                if f != prev and st[f] == ON:
                    break
            x, y = g.edge_dots[f]
            cur = y if x == cur else x
            prev = f
            n += 1
        if n != sum(1 for s in st if s == ON):
            raise Contradiction
        for i, k in enumerate(self.clues):
            if k is not None and sum(1 for f in g.cell_edges[i] if st[f] == ON) != k:
                raise Contradiction

    # 3: 同じ線の両端を結ぶ辺は×（それで答えが完成する場合を除く）
    def loop_rule(self, st):
        g = self.g
        deg = [0] * g.ndots
        for e in range(g.ne):
            if st[e] == ON:
                a, b = g.edge_dots[e]
                deg[a] += 1
                deg[b] += 1
        found = []
        for e in range(g.ne):
            if st[e] != UNK:
                continue
            a, b = g.edge_dots[e]
            if deg[a] != 1 or deg[b] != 1:
                continue
            came = next(f for f in g.dot_edges[a] if st[f] == ON)
            if self.other_end(st, a, came) == b:
                t = st[:]
                t[e] = ON
                try:
                    self.check_loop(t, e)
                except Contradiction:
                    found.append(e)
        return found

    def basic(self, st, cells, dots):
        """1〜3 を、決まらなくなるまで。決めた数を返す。"""
        n = self.propagate(st, cells, dots)
        while True:
            found = self.loop_rule(st)
            if not found:
                return n
            c, d = [], []
            for e in found:
                if st[e] == UNK:
                    self.set(st, e, OFF, c, d)
                    n += 1
            n += self.propagate(st, c, d)

    # 4: 仮置きして行き詰まるか
    def lookahead(self, st):
        g = self.g
        for e in range(g.ne):
            if st[e] != UNK:
                continue
            for val in (ON, OFF):
                t = st[:]
                c, d = [], []
                self.set(t, e, val, c, d)
                try:
                    if val == ON:
                        self.check_loop(t, e)
                    self.basic(t, c, d)
                except Contradiction:
                    return e, (OFF if val == ON else ON)
        return None

    def solve(self, use_lookahead=True):
        """(解けたか, 点数, 辺の状態)。"""
        g = self.g
        st = [UNK] * g.ne
        score = 0
        try:
            score += self.basic(st, range(len(self.clues)), range(g.ndots))
            while UNK in st:
                if not use_lookahead:
                    return False, score, st
                x = self.lookahead(st)
                if x is None:
                    return False, score, st
                e, val = x
                score += 12
                c, d = [], []
                self.set(st, e, val, c, d)
                if val == ON:
                    self.check_loop(st, e)
                score += self.basic(st, c, d)
        except Contradiction:
            return False, score, st
        return True, score, st


# ---------------------------------------------------------------- まとめる


def clues_of(g, on):
    return [sum(on[e] for e in es) for es in g.cell_edges]


def make_one(args):
    rows, cols, seed = args
    rng = random.Random(seed)
    g = Grid(rows, cols)
    n = rows * cols
    while True:
        on = random_loop(g, rng)
        full = clues_of(g, on)
        clues = list(full)
        # 残す数字の割合の下限（ばらつかせて、易しい面から難しい面まで作る）
        keep_min = int(n * rng.uniform(0.25, 0.50))
        order = list(range(n))
        rng.shuffle(order)
        left = n
        for i in order:
            if left <= keep_min:
                break
            k = clues[i]
            clues[i] = None
            ok, _, st = Solver(g, clues).solve()
            if ok:
                left -= 1
            else:
                clues[i] = k
        ok, score, st = Solver(g, clues).solve()
        if not ok or [1 if s == ON else 0 for s in st] != on:
            continue
        # 0 の数字ばかりにならないように
        zeros = sum(1 for k in clues if k == 0)
        if zeros > max(2, left // 3):
            continue
        return rows, cols, score, clues, on


def pack(rows, cols, diff, clues, on):
    out = bytearray(struct.pack("<BBB", rows, cols, diff))
    nib = [15 if k is None else k for k in clues]
    if len(nib) % 2:
        nib.append(0)
    for a, b in zip(nib[0::2], nib[1::2]):
        out.append(a << 4 | b)
    bits = bytearray((len(on) + 7) // 8)
    for e, v in enumerate(on):
        if v:
            bits[e // 8] |= 1 << (e % 8)
    return bytes(out + bits)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default=str(DEFAULT_OUT))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--counts", default=DEFAULT_COUNTS, help="大きさ:数 をカンマ区切り（既定 %(default)s）")
    ap.add_argument("-j", "--jobs", type=int, default=None, help="同時に作る数（既定は CPU の数）")
    args = ap.parse_args()

    counts = [tuple(int(v) for v in s.split(":")) for s in args.counts.split(",")]
    records = []
    seen = set()
    with Pool(args.jobs) as pool:
        for n, cnt in counts:
            if not 3 <= n <= 12:
                sys.exit(f"大きさは 3〜12: {n}")
            t0 = time.time()
            got = []
            base = args.seed * 1000003 + n * 10007
            k = 0
            while len(got) < cnt:
                jobs = [(n, n, base + k + j) for j in range(cnt - len(got))]
                k += len(jobs)
                for rows, cols, score, clues, on in pool.imap(make_one, jobs):
                    key = (tuple(clues), tuple(on))
                    if key in seen or len(got) >= cnt:
                        continue
                    seen.add(key)
                    got.append((score, clues, on))
            got.sort(key=lambda x: x[0])
            lo, hi = got[0][0], got[-1][0]
            for score, clues, on in got:
                diff = 0 if hi == lo else round((score - lo) * 255 / (hi - lo))
                records.append(pack(n, n, diff, clues, on))
            print(f"{n}x{n}: {cnt} 面（点数 {lo}〜{hi}、{time.time() - t0:.1f} 秒）", flush=True)

    data = b"SLK1" + struct.pack("<H", len(records)) + b"".join(records)
    Path(args.out).write_bytes(data)
    print(f"{args.out}: {len(records)} 面、{len(data)} バイト")


if __name__ == "__main__":
    main()
