#!/usr/bin/env python3
"""不等号パズル（apps/futoshiki）のステージ（stages.txt）を作る。リポジトリのルートで実行する。

    python3 tools/make_futoshiki_stages.py [--counts 4:40,5:100,6:140,7:120] [--seed 1]

- 答え（各行・各列に 1〜n が 1 つずつ入った盤面）をランダムに作り、隣り合うマスの間すべてに不等号を置く。
  それだけで解けなければ、解けるまで数を見せるマスを足す。
- そこから、見せる数と不等号を 1 つずつ減らしていき、端末のヒントと同じソルバー
  （apps/futoshiki/logic.py）で推測なしに解けるうちは減らしたままにする。見せる数を先に減らすので、
  不等号が多めに残る。
- 最後に、総当たりで答えが 1 つしかないことを確かめる。
- 大きさの小さい順に並べ、同じ大きさの中は、やさしい（不等号の手までで解ける・手がかりが多い）→
  むずかしい（数の組を考える手が要る。後ろほど多い）の順にする。
"""

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "futoshiki"))

import logic  # noqa: E402


def random_latin(n, rng):
    """各行・各列に 1〜n が 1 つずつの盤面を、ランダムに戻りながら埋めて作る。"""
    grid = [0] * (n * n)

    def fill(i):
        if i == n * n:
            return True
        r, c = divmod(i, n)
        opts = list(range(1, n + 1))
        rng.shuffle(opts)
        for x in opts:
            if any(grid[r * n + k] == x for k in range(c)):
                continue
            if any(grid[k * n + c] == x for k in range(r)):
                continue
            grid[i] = x
            if fill(i + 1):
                return True
        grid[i] = 0
        return False

    fill(0)
    return grid


def count_solutions(n, board, h, v, limit=2):
    """総当たりで答えの数を数える（limit で打ち切る）。

    行・列と不等号で候補を絞り（推理の手のうち「数の組」は使わない）、残りは候補の少ないマスから
    全部の数を試す。推理だけで解けたかどうかとは別のやり方で、答えが 1 つかを確かめる。
    """
    lns = logic.lines(n)
    rs = logic.rels(n, h, v)
    peers = [[j for line in lns if i in line for j in line if j != i] for i in range(n * n)]
    out = [0]

    def rec(cands):
        # 候補が 1 つになったマスの数を、同じ行・列から除く（変わらなくなるまで）
        while True:
            changed = logic._ineq(cands, rs)
            for i in range(n * n):
                c = cands[i]
                if not c:
                    return
                if not (c & (c - 1)):
                    for j in peers[i]:
                        if cands[j] & c:
                            cands[j] &= ~c
                            changed = True
            if not changed:
                break
        best = -1
        for i in range(n * n):
            c = cands[i]
            if c & (c - 1) and (best < 0 or logic._bits(c) < logic._bits(cands[best])):
                best = i
        if best < 0:
            out[0] += 1
            return
        c = cands[best]
        for x in range(n):
            if c >> x & 1:
                nxt = list(cands)
                nxt[best] = 1 << x
                rec(nxt)
                if out[0] >= limit:
                    return

    full = (1 << n) - 1
    rec([(1 << (x - 1)) if x else full for x in board])
    return out[0]


def solvable(n, board, h, v, level):
    """推測なしで解けるか（端末のヒントと同じ手で）。

    logic.solve は 1 手ごとに候補を作り直すので遅い。ここでは候補を持ったまま絞っていく。
    どの手も「候補が減るほど多く除ける」ので、行き着く先は 1 手ずつ解いたときと同じになる
    （最後に logic.solve でも確かめる）。
    """
    lns = logic.lines(n)
    rs = logic.rels(n, h, v)
    b = list(board)
    cands = logic._cands_lines(n, b, lns)
    peers = [[j for line in lns if i in line for j in line if j != i] for i in range(n * n)]

    def place(i, x):
        b[i] = x
        cands[i] = 1 << (x - 1)
        for j in peers[i]:
            if not b[j]:
                cands[j] &= ~(1 << (x - 1))

    while 0 in b:
        if any(not c for c in cands):
            return False
        r = logic._single(n, b, cands, lns)
        if r:
            place(r[0], r[1])
            continue
        changed = False
        if level >= 2:
            changed = logic._ineq(cands, rs)
        if not changed and level >= 3:
            changed = logic._subsets(n, b, cands, lns)
        if not changed:
            return False
    return not logic.violations(n, b, h, v)[0]


def make(n, rng, level, extra):
    ans = random_latin(n, rng)
    cells = n * n
    h = [0] * cells
    v = [0] * cells
    for i in range(cells):
        if i % n < n - 1:
            h[i] = logic.LT if ans[i] < ans[i + 1] else logic.GT
        if i < cells - n:
            v[i] = logic.LT if ans[i] < ans[i + n] else logic.GT
    board = [0] * cells
    order = list(range(cells))
    rng.shuffle(order)
    for i in order:
        if solvable(n, board, h, v, level):
            break
        board[i] = ans[i]

    # 見せる数と不等号を減らす（推測なしで解けるうちだけ）
    givens = [("c", i) for i in range(cells) if board[i]]
    marks = [("h", i) for i in range(cells) if h[i]] + [("v", i) for i in range(cells) if v[i]]
    rng.shuffle(givens)
    rng.shuffle(marks)
    removed = []
    for kind, i in givens + marks:
        arr = {"c": board, "h": h, "v": v}[kind]
        old = arr[i]
        arr[i] = 0
        if solvable(n, board, h, v, level):
            if kind != "c":
                removed.append((arr, i, old))
        else:
            arr[i] = old
    # やさしくするときは、外した不等号を extra 個戻す（手がかりが増えても解けなくはならない）
    rng.shuffle(removed)
    for arr, i, old in removed[:extra]:
        arr[i] = old
    b, used = logic.solve(n, board, h, v, 3)
    if 0 in b:
        raise RuntimeError("速い判定と logic.solve が食い違う")
    left = sum(1 for x in board if x) + sum(1 for x in h if x) + sum(1 for x in v if x)
    if count_solutions(n, board, h, v) != 1:
        raise RuntimeError("答えが 1 つになっていない（ソルバーの誤り）")
    return {
        "line": logic.dump(n, board, h, v, ans),
        "used": used,
        "clues": left,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--counts", default="4:40,5:100,6:140,7:120", help="大きさ:面数 をカンマで並べる")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(ROOT / "apps" / "futoshiki" / "stages.txt"))
    args = ap.parse_args()
    rng = random.Random(args.seed)

    lines = []
    seen = set()
    for part in args.counts.split(","):
        n, count = (int(x) for x in part.split(":"))
        # やさしい（数の組の手なし・不等号を少し多めに残す）と、むずかしい（数の組の手が要る）に分ける
        # 4x4 は数の組の手が要るものが作れないので全部やさしい側に、5x5 も少なめにする
        n_easy = {4: count, 5: count * 7 // 10}.get(n, count * 4 // 10)
        bands = []
        for want, level, hard in ((n_easy, 2, False), (count - n_easy, 3, True)):
            got = []
            tries = 0
            while len(got) < want:
                tries += 1
                if tries > want * 200:
                    raise RuntimeError("%dx%d のステージが作れない" % (n, n))
                extra = rng.randint(n // 2, n) if not hard else 0
                p = make(n, rng, level, extra)
                if not p:
                    continue
                key = p["line"][: 1 + 49 + 84]
                if key in seen:
                    continue
                if hard != (p["used"][3] > 0):
                    continue
                seen.add(key)
                got.append(p)
            print("%dx%d: %s %d 面" % (n, n, "むずかしい" if hard else "やさしい", len(got)), file=sys.stderr)
            bands.append(got)
        # やさしい: 手がかりが多い順。むずかしい: 数の組の手が少ない順
        bands[0].sort(key=lambda p: (p["used"][2], -p["clues"]))
        if len(bands) > 1:
            bands[1].sort(key=lambda p: (p["used"][3], p["used"][2]))
        for band in bands:
            lines += [p["line"] for p in band]

    for line in lines:
        assert len(line) + 1 == logic.LINE_LEN
    Path(args.out).write_text("".join(line + "\n" for line in lines), encoding="ascii")
    print("wrote", args.out, len(lines), "stages", file=sys.stderr)


if __name__ == "__main__":
    main()
