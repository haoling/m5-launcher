#!/usr/bin/env python3
"""ひるよる（apps/hiruyoru）のステージ（stages.txt）を作る。リポジトリのルートで実行する。

    python3 tools/make_hiruyoru_stages.py [--count 400] [--seed 1]

- 答えの盤面をランダムに作り、最初はすべてのマスを見せておく。
- そこから、見せるマスと記号（= / ×）を 1 つずつ減らしていき、端末のヒントと同じソルバー
  （apps/hiruyoru/logic.py）で推測なしに解けるうちは減らしたままにする。
- 最後に、総当たりで答えが 1 つしかないことを確かめる。
- やさしい（見てすぐ分かる手だけ）→ ふつう → むずかしい（行・列の入り方を考える手が要る）の順に並べる。
"""

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "hiruyoru"))

import logic  # noqa: E402

N = logic.N
CELLS = logic.CELLS


def random_answer(rng):
    """3 連続なし・各行各列 3 つずつの盤面を作る。"""
    pats = logic.PATTERNS

    def ok_cols(rows):
        for c in range(N):
            col = [r[c] for r in rows]
            for p in (1, 2):
                if col.count(p) > N // 2:
                    return False
            for k in range(len(col) - 2):
                if col[k] == col[k + 1] == col[k + 2]:
                    return False
        return True

    def rec(rows):
        if len(rows) == N:
            return rows
        order = pats[:]
        rng.shuffle(order)
        for p in order:
            nxt = rows + [p]
            if ok_cols(nxt):
                r = rec(nxt)
                if r:
                    return r
        return None

    rows = rec([])
    return [x for r in rows for x in r]


def count_solutions(board, h, v, limit=2):
    """総当たり（行ごとに 14 通り）で答えの数を数える。limit で打ち切る。"""
    pats = logic.PATTERNS
    links = logic.links(h, v)
    out = [0]

    def fits_row(r, p, rows):
        for c in range(N):
            g = board[r * N + c]
            if g and g != p[c]:
                return False
        cand = rows + [p]
        for a, b, rel in links:
            ra, rb = a // N, b // N
            if ra < len(cand) and rb < len(cand):
                x = cand[ra][a % N]
                y = cand[rb][b % N]
                if (rel == logic.SAME) != (x == y):
                    return False
        for c in range(N):
            col = [q[c] for q in cand]
            for q in (1, 2):
                if col.count(q) > N // 2:
                    return False
            for k in range(len(col) - 2):
                if col[k] == col[k + 1] == col[k + 2]:
                    return False
        return True

    def rec(rows):
        if out[0] >= limit:
            return
        if len(rows) == N:
            out[0] += 1
            return
        for p in pats:
            if fits_row(len(rows), p, rows):
                rec(rows + [p])

    rec([])
    return out[0]


def solvable(board, h, v, level):
    b, hard = logic.solve(board, h, v, level)
    return (0 not in b), hard


def make(rng, level, n_links, keep):
    ans = random_answer(rng)
    h = [0] * CELLS
    v = [0] * CELLS
    # 記号を置ける場所から、いくつか選んで答えどおりの記号を置く
    spots = [("h", i) for i in range(CELLS) if i % N < N - 1] + [("v", i) for i in range(CELLS - N)]
    rng.shuffle(spots)
    for kind, i in spots[:n_links]:
        j = i + 1 if kind == "h" else i + N
        rel = logic.SAME if ans[i] == ans[j] else logic.DIFF
        (h if kind == "h" else v)[i] = rel
    board = list(ans)

    # 見せるマスと記号を減らす（推測なしで解けるうちだけ）
    # 記号を残しやすいよう、先にマスを減らしてから記号を減らす。手がかりが keep 個になったらやめる
    cells = [("c", i) for i in range(CELLS)]
    marks = [("h", i) for i in range(CELLS) if h[i]] + [("v", i) for i in range(CELLS) if v[i]]
    rng.shuffle(cells)
    rng.shuffle(marks)
    left = CELLS + len(marks)
    for kind, i in cells + marks:
        if left <= keep:
            break
        arr = {"c": board, "h": h, "v": v}[kind]
        old = arr[i]
        arr[i] = 0
        ok, _ = solvable(board, h, v, level)
        if not ok:
            arr[i] = old
        else:
            left -= 1
    ok, hard = solvable(board, h, v, 2)
    if not ok:
        return None
    if count_solutions(board, h, v) != 1:
        raise RuntimeError("答えが 1 つになっていない（ソルバーの誤り）")
    givens = sum(1 for x in board if x)
    nl = sum(1 for x in h if x) + sum(1 for x in v if x)
    return {"line": logic.dump(board, h, v, ans), "hard": hard, "givens": givens, "links": nl}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=400)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=str(ROOT / "apps" / "hiruyoru" / "stages.txt"))
    args = ap.parse_args()
    rng = random.Random(args.seed)

    n_easy = args.count * 15 // 100
    n_mid = args.count * 35 // 100
    n_hard = args.count - n_easy - n_mid
    seen = set()
    bands = []
    for want, level, hard_needed, links_range, keep_range in (
        (n_easy, 1, False, (8, 14), (16, 20)),
        (n_mid, 1, False, (6, 12), (0, 12)),
        (n_hard, 2, True, (4, 12), (0, 0)),
    ):
        got = []
        while len(got) < want:
            p = make(rng, level, rng.randint(*links_range), rng.randint(*keep_range))
            if not p or p["line"][:96] in seen:
                continue
            if hard_needed and p["hard"] == 0:
                continue
            if level == 1 and p["hard"]:
                continue
            seen.add(p["line"][:96])
            got.append(p)
        bands.append(got)

    # やさしい: 見せるマスが多い順。ふつう: 少ないほど後ろ。むずかしい: 考える手が多いほど後ろ
    bands[0].sort(key=lambda p: (-p["givens"] - p["links"]))
    bands[1].sort(key=lambda p: (-p["givens"] - p["links"]))
    bands[2].sort(key=lambda p: (p["hard"], -p["givens"] - p["links"]))
    lines = [p["line"] for band in bands for p in band]
    for line in lines:
        assert len(line) + 1 == logic.LINE_LEN
    Path(args.out).write_text("".join(line + "\n" for line in lines), encoding="ascii")
    print("wrote", args.out, len(lines), "stages", file=sys.stderr)


if __name__ == "__main__":
    main()
