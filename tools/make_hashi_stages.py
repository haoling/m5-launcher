#!/usr/bin/env python3
"""橋かけ（apps/hashi）のステージ（stages.txt）を作る。リポジトリのルートで実行する。

    python3 tools/make_hashi_stages.py [--counts 7x7:100,8x10:150,10x12:150] [--seed 1]

- 島を 1 つ置き、そこから縦か横にまっすぐ橋を伸ばして次の島を置く、を繰り返して答えを作る
  （ときどき、既にある島どうしにも橋をかけて輪を作る）。島の数字は答えの橋の本数。
- 端末のヒントと同じソルバー（apps/hashi/logic.py）で、推測なしに最後まで解けるものだけを残す。
  ソルバーの手はどれも「そうでなければ決まりに反する」ものなので、解けたら答えは 1 つだけ。
  念のため、解いた結果が作った答えと同じことも確かめる。
- 大きさごとに、やさしい順（ソルバーの手の難しさの合計が小さい順）に並べる。
"""

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "hashi"))

import logic  # noqa: E402

DIRS = ((0, 1), (1, 0), (0, -1), (-1, 0))


def grow(rng, w, h, target):
    """答えを作る。(grid, bridges{(島マス a, 島マス b): 本数}) を返す。"""
    isl = set()
    # 橋の通っているマス → "h" / "v"
    used = {}
    bridges = {}

    def near_island(r, c, skip):
        for dr, dc in DIRS:
            rr, cc = r + dr, c + dc
            if 0 <= rr < h and 0 <= cc < w and rr * w + cc in isl and rr * w + cc != skip:
                return True
        return False

    start = rng.randrange(h) * w + rng.randrange(w)
    isl.add(start)
    tries = 0
    while len(isl) < target and tries < target * 60:
        tries += 1
        a = rng.choice(sorted(isl))
        r, c = divmod(a, w)
        dr, dc = rng.choice(DIRS)
        length = rng.randint(2, max(2, max(w, h) // 2))
        path = []
        ok = True
        hit = None
        for s in range(1, length + 1):
            rr, cc = r + dr * s, c + dc * s
            if not (0 <= rr < h and 0 <= cc < w):
                ok = False
                break
            j = rr * w + cc
            if j in isl:
                hit = j
                break
            if j in used:
                ok = False
                break
            path.append(j)
        if not ok:
            continue
        if hit is not None:
            # 既にある島に当たった: 間が空いていて、まだ橋が無ければ輪を作る
            key = (min(a, hit), max(a, hit))
            if not path or key in bridges or rng.random() > 0.35:
                continue
            bridges[key] = rng.choice((1, 1, 2))
            for j in path:
                used[j] = "h" if dr == 0 else "v"
            continue
        b = path.pop()
        br, bc = divmod(b, w)
        if not path or near_island(br, bc, a):
            continue
        isl.add(b)
        bridges[(min(a, b), max(a, b))] = rng.choice((1, 1, 2))
        for j in path:
            used[j] = "h" if dr == 0 else "v"
    if len(isl) < target:
        return None
    grid = [0] * (w * h)
    for (a, b), n in bridges.items():
        grid[a] += n
        grid[b] += n
    if any(grid[i] > 8 for i in isl):
        return None
    return grid, bridges


def make(rng, w, h, target):
    g = grow(rng, w, h, target)
    if not g:
        return None
    grid, bridges = g
    p = logic.Puzzle(w, h, grid)
    ans = [0] * len(p.edges)
    for e, (a, b) in enumerate(p.ends):
        key = (p.isl[a], p.isl[b])
        ans[e] = bridges.get(key, 0)
    if sum(ans) != sum(bridges.values()):
        return None  # 答えの橋が辺になっていない（途中に島が入った）
    if not logic.solved(p, ans):
        return None
    br, score, top = logic.solve(p)
    if not logic.solved(p, br):
        return None
    if br != ans:
        raise RuntimeError("ソルバーの答えが作った答えと違う（ソルバーの誤り）")
    return {"line": logic.dump(p, ans), "score": score, "top": top, "islands": len(p.isl)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--counts", default="7x7:100,8x10:150,10x12:150")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(ROOT / "apps" / "hashi" / "stages.txt"))
    args = ap.parse_args()
    rng = random.Random(args.seed)
    lines = []
    for part in args.counts.split(","):
        size, cnt = part.split(":")
        w, h = (int(x) for x in size.split("x"))
        cnt = int(cnt)
        cells = w * h
        lo, hi = cells // 5, cells // 4 + 2
        got = []
        seen = set()
        attempts = 0
        while len(got) < cnt:
            attempts += 1
            r = make(rng, w, h, rng.randint(lo, hi))
            if r and r["line"] not in seen:
                seen.add(r["line"])
                got.append(r)
        got.sort(key=lambda x: (x["top"] >= 3, x["score"] + x["islands"]))
        hard = sum(1 for x in got if x["top"] >= 3)
        print("%dx%d: %d 面（%d 回試行、つながりを考える手が要るもの %d 面）" % (w, h, cnt, attempts, hard))
        lines += [x["line"] for x in got]
    with open(args.out, "w", newline="\n") as f:
        for s in lines:
            f.write(s + "\n")
    print("書きました:", args.out, len(lines), "面")


if __name__ == "__main__":
    main()
