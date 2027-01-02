#!/usr/bin/env python3
"""cslither の問題 apps/cslither/stages.txt を作り直す（要 node。1 分ほど）。リポジトリのルートで実行する。

候補を多めに作り（tools/cslither/gen.js）、端末と同じヒントだけで最後まで解いて難しさを測り、易しい順に並べて間引く。
番号は記録（/sd/config/cslither.json）で使うので、配った後に作り直すときは Store の版を上げて途中の盤面を捨てること。
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "apps", "cslither"))
import sdata  # noqa: E402

OUT = os.path.join(ROOT, "apps", "cslither", "stages.txt")
SETS = ((5, 1, 5), (5, 2, 15), (7, 2, 25), (7, 3, 25), (10, 2, 20), (10, 3, 30))  # 大きさ、色数、問題数
POOL = 3  # 候補を問題数の何倍作るか
# 解くと出る絵（10x10、3 色の 30 問のうち 10 問）。# が輪の内側。穴は作れない
PICTURES = {
    "ねこ": ".#......#. .##....##. .########. .########. .########. ..######.. ...####..# ..######.# ..######## ..#######.",
    "ハート": ".......... .###..###. ########## ########## ########## .########. ..######.. ...####... ....##.... ..........",
    "さかな": ".......... ...####... ..######.# .######### ########## ########## .######### ..######.# ...####... ..........",
    "おうち": "....##.... ...####... ..######.. .########. ########## .########. .###..###. .###..###. .###..###. .###..###.",
    "あひる": "..####.... .#####.... ######.... ..####...# ..####..## .######### ########## ########## .########. ..######..",
    "きのこ": "...####... ..######.. .########. ########## ########## .########. ...####... ...####... ...####... ..######..",
    "くじら": ".......... .......#.# .......### ...###..#. .########. #########. #########. .#######.. ..#####... ..........",
    "かさ": "....##.... ..######.. .########. ########## ##.####.## ....##.... ....##.... ....##.... .#..##.... .#####....",
    "うさぎ": "..##..##.. ..##..##.. ..##..##.. ..######.. .########. .########. .########. ..######.. .########. .########.",
    "ツリー": "....##.... ...####... ..######.. ...####... ..######.. .########. ..######.. .########. ########## ....##....",
}


def level(st):
    """ヒントだけで解いたときの手間。考える手（数字と道の組み合わせ）ほど重く、数字が少ないほど手がかりを探しにくい。解けなければ None。"""
    g, score = sdata.Game(st), 4 * (st.n * st.n // 2 - sum(1 for c in st.clues() if c >= 0))
    while not g.solved():
        h = g.hint()
        if not h:
            return None
        score += {1: 0, 2: 1, 3: 3, 4: 5, 5: 15, 6: 20}.get(h["lv"], 40)
        if "m" in h:
            g.set_merge(h["m"])
        else:
            g.tap_edge(h["e"], sdata.LINE if h["d"] else sdata.CROSS)
    return score


def make(n, k, count, seed, pics=()):
    args = ["node", os.path.join(ROOT, "tools", "cslither", "gen.js"), str(n), str(k), str(count), str(seed),
            json.dumps([{"name": a, "cells": b.replace(" ", "").replace("#", "1").replace(".", "0")} for a, b in pics])]
    out = []
    for o in map(json.loads, subprocess.run(args, check=True, capture_output=True, text=True).stdout.splitlines()):
        line = "%d %d %%d %s %s %s %s" % (n, k, "".join("." if c < 0 else str(c) for c in o["clues"]),
                                          "".join(map(str, o["colors"])), "".join(map(str, o["inside"])), o["name"])
        st = sdata.Stage(line % 0)
        assert sdata.Solver(n, st.clues(), st.colors()).solve() == st.inside(), line
        lv = level(st)
        if lv is not None:
            out.append((lv, (line % lv).strip()))
    return out


def main():
    jobs = []
    with ProcessPoolExecutor(os.cpu_count()) as ex:
        for s, (n, k, count) in enumerate(SETS):
            pics = list(PICTURES.items()) if (n, k) == (10, 3) else []
            jobs.append((count - len(pics), [ex.submit(make, n, k, count, 1000 * s + j) for j in range(POOL)],
                         ex.submit(make, n, k, len(pics), 7, pics) if pics else None))
        lines = []
        for count, fs, extra in jobs:
            pool = sorted({x for f in fs for x in f.result()})
            pick = [pool[i * (len(pool) - 1) // (count - 1)] for i in range(count)]
            lines += [x for _, x in sorted(pick + (extra.result() if extra else []))]
    with open(OUT, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(len(lines), "stages")


if __name__ == "__main__":
    main()
