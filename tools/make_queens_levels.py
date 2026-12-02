#!/usr/bin/env python3
"""クイーン置きパズル（apps/queens）のステージを作り、levels.bin に書き出す。

ルール: N×N の盤面が N 個の色エリアに分かれている。各行・各列・各色エリアにクイーンを
ちょうど 1 つずつ置く。クイーン同士は斜めも含めて隣り合えない。

作るステージは、
  - 答えがちょうど 1 つ
  - 当てずっぽう（深い仮置き）をしなくても、下の推理だけで解ける
ものだけにする。推理の重さで難しさを点数にし、同じ大きさの中で易しい順に並べる。

  1. 候補が 1 つしかない行・列・エリアにクイーンを置く（置いたら行・列・エリア・周りを✕）
  2. k 個のエリアの候補が k 行（k 列）に収まっていたら、その行（列）のほかのマスは✕
     （逆に k 行（k 列）の候補が k 個のエリアに収まっていたら、そのエリアのほかのマスは✕）
  3. そこに置くと、どこかの行・列・エリアの候補が無くなる（1 の繰り返しで行き詰まる）マスは✕

levels.bin の形（数値はリトルエンディアン）:
  "QNS1"  u16 ステージ数
  ステージごとに:
    u8 N, u8 難しさ（0〜255。大きいほど難しい）
    N バイト: 答え（行ごとのクイーンの列）
    ceil(N*N/2) バイト: エリア番号（0〜N-1）を 4 ビットずつ、左上から行ごとに。上位 4 ビットが先

使い方:
  tools/make_queens_levels.py                 # apps/queens/levels.bin を作り直す
  tools/make_queens_levels.py --seed 2 -o x.bin --counts 6:10,8:10
"""

import argparse
import random
import struct
import sys
import time
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "apps" / "queens" / "levels.bin"
DEFAULT_COUNTS = "6:60,7:100,8:120,9:120,10:100"


# ---------------------------------------------------------------- 盤面を作る


def random_solution(n, rng):
    """隣り合う行で列が 2 以上離れている並べ方（= 答えの候補）。"""
    while True:
        cols = []
        used = set()

        def place(r):
            if r == n:
                return True
            opts = [c for c in range(n) if c not in used and (r == 0 or abs(c - cols[-1]) > 1)]
            rng.shuffle(opts)
            for c in opts:
                cols.append(c)
                used.add(c)
                if place(r + 1):
                    return True
                cols.pop()
                used.discard(c)
            return False

        if place(0):
            return cols


def grow_regions(n, sol, rng):
    """クイーンのマスを種にして、エリアをランダムに広げる（エリアはつながっている）。"""
    reg = [-1] * (n * n)
    frontier = []
    for r, c in enumerate(sol):
        reg[r * n + c] = r
    # エリアごとの広がりやすさに差をつけて、大きさをばらけさせる（小さいエリアが手がかりになる）
    weight = [rng.choice((1, 1, 2, 3, 4, 6)) for _ in range(n)]
    left = n * n - n
    while left:
        frontier = []
        for i in range(n * n):
            if reg[i] < 0:
                continue
            r, c = divmod(i, n)
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < n and 0 <= cc < n and reg[rr * n + cc] < 0:
                    frontier.append((rr * n + cc, reg[i]))
        total = sum(weight[g] for _, g in frontier)
        x = rng.random() * total
        for cell, g in frontier:
            x -= weight[g]
            if x <= 0:
                break
        reg[cell] = g
        left -= 1
    return reg


# ---------------------------------------------------------------- 答えを数える


def find_solutions(n, reg, limit=2):
    """答え（行ごとの列）を limit 個まで探す。"""
    found = []
    cols = []
    cols_used = 0
    regs_used = 0

    def rec(r, prev):
        nonlocal cols_used, regs_used
        if r == n:
            found.append(list(cols))
            return len(found) >= limit
        base = r * n
        for c in range(n):
            if cols_used >> c & 1 or (prev >= 0 and abs(c - prev) <= 1):
                continue
            g = reg[base + c]
            if regs_used >> g & 1:
                continue
            cols_used |= 1 << c
            regs_used |= 1 << g
            cols.append(c)
            stop = rec(r + 1, c)
            cols.pop()
            cols_used &= ~(1 << c)
            regs_used &= ~(1 << g)
            if stop:
                return True
        return False

    rec(0, -1)
    return found


def count_solutions(n, reg, limit=2):
    return len(find_solutions(n, reg, limit))


def connected_without(n, reg, g, cell):
    """エリア g から cell を抜いても、g がつながったままで空にならないか。"""
    cells = [i for i in range(n * n) if reg[i] == g and i != cell]
    if not cells:
        return False
    seen = {cells[0]}
    stack = [cells[0]]
    member = set(cells)
    while stack:
        i = stack.pop()
        r, c = divmod(i, n)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = r + dr, c + dc
            j = rr * n + cc
            if 0 <= rr < n and 0 <= cc < n and j in member and j not in seen:
                seen.add(j)
                stack.append(j)
    return len(seen) == len(cells)


def make_unique(n, sol, reg, rng, steps=300):
    """別の答えがある間、その答えに使われているマスを隣のエリアへ移して潰す。

    答え（sol）のマスは動かさない。できなければ None。
    """
    reg = list(reg)
    fixed = {r * n + c for r, c in enumerate(sol)}
    for _ in range(steps):
        sols = find_solutions(n, reg)
        if len(sols) == 1:
            return reg
        alt = sols[0] if sols[0] != sol else sols[1]
        cells = [r * n + c for r, c in enumerate(alt) if r * n + c not in fixed]
        rng.shuffle(cells)
        moved = False
        for i in cells:
            r, c = divmod(i, n)
            nbrs = []
            for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < n and 0 <= cc < n and reg[rr * n + cc] != reg[i]:
                    nbrs.append(reg[rr * n + cc])
            if not nbrs or not connected_without(n, reg, reg[i], i):
                continue
            reg[i] = rng.choice(nbrs)
            moved = True
            break
        if not moved:
            return None
    return None


# ---------------------------------------------------------------- 推理で解く


class Logic:
    """推理だけで解けるかを調べ、使った推理の重さを点数にする。"""

    def __init__(self, n, reg):
        self.n = n
        self.reg = reg
        self.units = []
        for r in range(n):
            self.units.append([r * n + c for c in range(n)])
        for c in range(n):
            self.units.append([r * n + c for r in range(n)])
        for g in range(n):
            self.units.append([i for i in range(n * n) if reg[i] == g])
        self.peers = []
        for i in range(n * n):
            r, c = divmod(i, n)
            p = set()
            for j in range(n * n):
                if j == i:
                    continue
                rr, cc = divmod(j, n)
                if rr == r or cc == c or reg[j] == reg[i] or (abs(rr - r) <= 1 and abs(cc - c) <= 1):
                    p.add(j)
            self.peers.append(p)

    def place(self, cand, queens, i):
        queens.add(i)
        cand -= self.peers[i]
        cand.discard(i)

    def singles(self, cand, queens):
        """候補 1 つの単位に置くことを繰り返す。行き詰まれば False。置いた数も返す。"""
        placed = 0
        while True:
            hit = None
            for u in self.units:
                if any(i in queens for i in u):
                    continue
                cs = [i for i in u if i in cand]
                if not cs:
                    return False, placed
                if len(cs) == 1:
                    hit = cs[0]
                    break
            if hit is None:
                return True, placed
            self.place(cand, queens, hit)
            placed += 1

    def pigeonhole(self, cand, queens):
        """k 個のエリアが k 行（k 列）に収まる、などで✕にできるマスを返す。"""
        n = self.n
        open_regions = [g for g in range(n) if not any(i in queens for i in self.units[2 * n + g])]
        out = set()
        for axis in (0, 1):  # 0: 行、1: 列
            line_of = (lambda i: i // n) if axis == 0 else (lambda i: i % n)
            lines = {}
            for g in open_regions:
                lines[g] = {line_of(i) for i in self.units[2 * n + g] if i in cand}
            open_lines = [x for x in range(n) if not any(i in queens for i in self.units[axis * n + x])]
            for k in range(1, len(open_regions)):
                for grp in combinations(open_regions, k):
                    s = set().union(*(lines[g] for g in grp))
                    if len(s) == k:
                        gs = set(grp)
                        for x in s:
                            for i in self.units[axis * n + x]:
                                if i in cand and self.reg[i] not in gs:
                                    out.add(i)
            # 逆: k 本の線の候補が k 個のエリアに収まる
            regs_of = {x: {self.reg[i] for i in self.units[axis * n + x] if i in cand} for x in open_lines}
            for k in range(1, len(open_lines)):
                for grp in combinations(open_lines, k):
                    s = set().union(*(regs_of[x] for x in grp))
                    if len(s) == k:
                        xs = set(grp)
                        for g in s:
                            for i in self.units[2 * n + g]:
                                if i in cand and line_of(i) not in xs:
                                    out.add(i)
        return out

    def lookahead(self, cand, queens):
        """置くと行き詰まるマスを返す。"""
        out = set()
        for i in sorted(cand):
            c2 = set(cand)
            q2 = set(queens)
            self.place(c2, q2, i)
            ok, _ = self.singles(c2, q2)
            if not ok:
                out.add(i)
        return out

    def solve(self):
        """(解けたか, 点数)。"""
        n = self.n
        cand = set(range(n * n))
        queens = set()
        score = 0
        while len(queens) < n:
            ok, placed = self.singles(cand, queens)
            if not ok:
                return False, score
            score += placed
            if len(queens) == n:
                break
            x = self.pigeonhole(cand, queens)
            if x:
                score += 3
                cand -= x
                continue
            x = self.lookahead(cand, queens)
            if x:
                score += 8
                cand -= x
                continue
            return False, score
        return True, score


# ---------------------------------------------------------------- まとめる


def good_shape(n, reg):
    """見た目の釣り合い: 1 マスだけのエリアは 1 つまで、いちばん大きいエリアは盤の 3 割まで。"""
    size = [0] * n
    for g in reg:
        size[g] += 1
    return sum(1 for v in size if v == 1) <= 1 and max(size) <= n * n * 3 // 10


def make_one(n, rng, max_tries=20000):
    for _ in range(max_tries):
        sol = random_solution(n, rng)
        reg = grow_regions(n, sol, rng)
        reg = make_unique(n, sol, reg, rng)
        if reg is None or not good_shape(n, reg):
            continue
        ok, score = Logic(n, reg).solve()
        if not ok:
            continue
        return sol, reg, score
    raise RuntimeError(f"{n}x{n} のステージが作れませんでした")


def canonical(reg):
    """エリア番号の付け方によらない形（重複を見分けるため）。"""
    m = {}
    return tuple(m.setdefault(g, len(m)) for g in reg)


def pack(n, sol, reg, diff):
    out = bytearray(struct.pack("<BB", n, diff))
    out += bytes(sol)
    nib = list(reg) + ([0] if len(reg) % 2 else [])
    for a, b in zip(nib[0::2], nib[1::2]):
        out.append(a << 4 | b)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default=str(DEFAULT_OUT))
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--counts", default=DEFAULT_COUNTS, help="大きさ:数 をカンマ区切り（既定 %(default)s）")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    counts = [tuple(int(v) for v in s.split(":")) for s in args.counts.split(",")]
    records = []
    seen = set()
    for n, cnt in counts:
        if not 4 <= n <= 15:
            sys.exit(f"大きさは 4〜15: {n}")
        t0 = time.time()
        got = []
        while len(got) < cnt:
            sol, reg, score = make_one(n, rng)
            key = canonical(reg)
            if key in seen:
                continue
            seen.add(key)
            got.append((score, sol, reg))
        got.sort(key=lambda x: x[0])
        lo, hi = got[0][0], got[-1][0]
        for score, sol, reg in got:
            diff = 0 if hi == lo else round((score - lo) * 255 / (hi - lo))
            records.append(pack(n, sol, reg, diff))
        print(f"{n}x{n}: {cnt} 面（点数 {lo}〜{hi}、{time.time() - t0:.1f} 秒）")

    data = b"QNS1" + struct.pack("<H", len(records)) + b"".join(records)
    Path(args.out).write_bytes(data)
    print(f"{args.out}: {len(records)} 面、{len(data)} バイト")


if __name__ == "__main__":
    main()
