"""apps/cslither/sdata.py・stages.txt のテスト: python3 -m unittest tests.test_cslither"""

import itertools
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
APP = os.path.join(ROOT, "apps", "cslither")
sys.path.insert(0, APP)
import sdata  # noqa: E402
from sdata import CROSS, EMPTY, LINE, Game, Solver  # noqa: E402

STAGES = sdata.load_stages(os.path.join(APP, "stages.txt"))


def first(**kw):
    return next(s for s in STAGES if all(getattr(s, k) == v for k, v in kw.items()))


def brute(n, clues, colors):
    """5x5 を総当たりに近い形で解く（解き手とは別の数え方）。答えの内側の一覧。"""
    out = []
    g = [0] * (n * n)
    ks = sorted(set(colors) - {0})

    def at(r, c):
        return g[r * n + c] if 0 <= r < n and 0 <= c < n else 0

    def one_loop():
        seen = set()
        parts = []
        for s in itertools.product(range(-1, n + 1), repeat=2):
            if s in seen:
                continue
            q = [s]
            seen.add(s)
            for r, c in q:
                for p in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                    if -1 <= min(p) and max(p) <= n and p not in seen and at(*p) == at(r, c):
                        seen.add(p)
                        q.append(p)
            parts.append(at(*s))
        return sorted(parts) == [0, 1]

    def go(i, side):
        if i == n * n:
            if len(ks) > 1 and len({side[k] for k in ks}) == 1:
                return
            if all(k < 0 or k == sum(at(r + a, c + b) != at(r, c) for a, b in ((0, 1), (1, 0), (0, -1), (-1, 0)))
                   for j, k in enumerate(clues) for r, c in [divmod(j, n)]) and one_loop():
                out.append(g[:])
            return
        r, c = divmod(i, n)
        for v in (0, 1):
            k = colors[i]
            if k and side.get(k, v) != v:
                continue
            g[i] = v
            if r and c and at(r - 1, c - 1) == v != at(r - 1, c) == at(r, c - 1):
                continue
            up = clues[i - n] if r else -1  # 上のマスのまわりは、ここで全部決まる
            if up >= 0 and up != sum(at(r - 1 + a, c + b) != at(r - 1, c) for a, b in ((0, 1), (1, 0), (0, -1), (-1, 0))):
                continue
            go(i + 1, {**side, k: v} if k else side)
        g[i] = 0

    go(0, {})
    return out




class StagesTest(unittest.TestCase):
    def test_list(self):
        self.assertEqual([s.n for s in STAGES], [5] * 20 + [7] * 50 + [10] * 50)
        self.assertEqual(len({s.raw[0] + s.raw[1] for s in STAGES}), 120, "同じ問題が無い")
        self.assertEqual(len({s.name for s in STAGES if s.name}), 10)
        for _, g in itertools.groupby(STAGES, lambda s: (s.n, s.k)):
            lv = [s.level for s in g]
            self.assertEqual(lv, sorted(lv), "易しい順")

    def test_every_stage_has_one_answer(self):
        for i, s in enumerate(STAGES):
            self.assertEqual(Solver(s.n, s.clues(), s.colors()).solve(), s.inside(), i)
            self.assertEqual(sorted(set(s.colors()) - {0}), list(range(1, s.k + 1)))
            g = Game(s)
            if s.k > 1:
                self.assertEqual(len({g.side(k) for k in g.ks}), 2, "全部の色が同じ側にはならない")

    def test_small_stages_by_brute_force(self):
        for s in STAGES[:20:4]:
            self.assertEqual(brute(s.n, s.clues(), s.colors()), [s.inside()])

    def test_hints_alone_solve_every_stage(self):
        for i, s in enumerate(STAGES):
            g = Game(s)
            while not g.solved():
                h = g.hint()
                self.assertIsNotNone(h, i)
                self.assertTrue(h["t"].endswith("。"))
                if "m" in h:
                    g.set_merge(h["m"])
                    self.assertFalse(g.wrong()[3], h)
                else:
                    to = LINE if h["d"] else CROSS
                    self.assertEqual((g.e[h["e"]], g.sol[h["e"]]), (EMPTY, to), h)
                    g.tap_edge(h["e"], to)


class GameTest(unittest.TestCase):
    def test_line_then_cross_is_one_step(self):
        g = Game(STAGES[0])
        g.tap_edge(3)
        g.tap_edge(3)
        self.assertEqual((g.e[3], len(g.hist)), (CROSS, 1))
        g.tap_edge(4)
        g.tap_edge(3)  # 間に別の辺を触ったら別の手。バツ → 空
        self.assertEqual((g.e[3], len(g.hist)), (EMPTY, 3))
        for _ in range(3):
            self.assertTrue(g.undo())
        self.assertFalse(any(g.e))
        self.assertFalse(g.undo())
        for _ in range(3):
            g.tap_edge(5)
        self.assertEqual(g.hist, [], "ひと回りしたら手に残らない")

    def test_merge_and_inks(self):
        g = Game(first(k=3))
        self.assertEqual(g.inks(), [1, 2, 3])
        g.set_merge((3, 1))
        self.assertEqual((g.inks(), g.eff(3)), ([1, 2], 1))
        g.set_merge((3, 2))
        self.assertEqual(g.eff(3), 2)
        g.set_merge((3, 2))
        self.assertEqual(g.m, 0)
        self.assertEqual(sum(1 for a, b in sdata.MERGES if g.side(a) == g.side(b)), 1, "まとめられる組は 1 つだけ")

    def test_two_or_three_colors(self):
        """1 色の問題は無い（2 色は必ず反対側なので、色は 2 つから）。"""
        for st in STAGES:
            self.assertIn(st.k, (2, 3))
            self.assertEqual(len(set(st.colors()) - {0}), st.k)

    def test_wrong(self):
        g = Game(first(k=2))
        g.e[0] = LINE if g.sol[0] == CROSS else CROSS
        g.e[1] = g.sol[1]
        g.c[0] = next(k for k in g.ks if g.side(k) != g.inside[0])
        g.o = next(k for k in g.ks if g.side(k))
        self.assertEqual(g.wrong(), ([0], [0], True, False))

    def test_saved_board(self):
        g = Game(first(k=3))
        self.assertIsNone(g.encode())
        g.tap_edge(2)
        g.set_merge((2, 1))
        g.next_outside()
        g.c[0] = 3
        h = Game(g.stage, g.encode())
        self.assertEqual((h.e, h.c, h.o, h.m), (g.e, g.c, g.o, g.m))
        for bad in ("", "x", "1|2|3", g.encode()[1:], g.encode().replace("|21", "|99")):
            self.assertIsNone(Game(g.stage, bad).encode())
        g.reset()
        self.assertIsNone(g.encode())

    def test_store(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            s = sdata.Store(p)
            s.clear.add(3)
            s.set_play(4, "x")
            s.last = 4
            s.save()
            t = sdata.Store(p)
            self.assertEqual((t.clear, t.play, t.last), ({3}, {"4": "x"}, 4))
            for old in ([1], {"clear": [1], "play": {}, "last": 1, "v": 1}):  # 壊れた記録と、前の番号の記録は使わない
                with open(p, "w") as f:
                    json.dump(old, f)
                self.assertEqual(sdata.Store(p).clear, set())

    def test_cross_rest(self):
        """線の数が合った数字の残りの辺だけが、1 手でバツになる。"""
        g = Game(next(s for s in STAGES if 2 in s.clues()))
        c = g.clues.index(2)
        ids = g.sv.sides[c][1:]
        g.tap_edge(ids[0], LINE)
        self.assertEqual(g.cross_rest(c), [])  # まだ 1 本
        g.tap_edge(ids[1], LINE)
        before = g.e[:]
        self.assertEqual(sorted(g.cross_rest(c)), sorted(ids[2:]))
        self.assertEqual([g.e[i] for i in ids], [LINE, LINE, CROSS, CROSS])
        self.assertEqual(g.cross_rest(c), [])  # もう残っていない
        g.undo()
        self.assertEqual(g.e, before)


if __name__ == "__main__":
    unittest.main()
