# cslither: 画面に関わらない部分（問題・盤面・解き手とヒント・記録）
#
# CPython でも読み込める（tests/test_cslither.py のため）。
#
# どのマスも「輪の内か外か」のどちらか。2 マスの関係（同じ側 = 0 / 反対側 = 1）だけを積み上げて考える。
# 線は「隣り合う 2 マスが反対側」、バツは「同じ側」。盤の外は 1 つの大きなマス（番号 n*n）とみなす。

import json
import os

SAVE = "/sd/config/cslither.json"

# 辺の状態
EMPTY, LINE, CROSS = 0, 1, 2
# 書き込みの色: 1〜3 は問題と同じ色、ANTI は「その色の反対側」（1 色の問題だけで使う）
ANTI = 9

# 色の番号 → (名前, 塗る色, その上に書く字の色)。Colorsoft で見分けやすい色
COLORS = {
    1: ("赤", 0xE00010, 0xFFFFFF),
    2: ("青", 0x0028D0, 0xFFFFFF),
    3: ("黄", 0xFFD000, 0x000000),
    ANTI: ("反対", 0x909090, 0x000000),
}
MERGES = ((3, 1), (3, 2), (2, 1))  # 3 色の問題で選べる「色を変える」（もと, 変えた後）
NUM = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
DIR = ("", "上", "右", "下", "左")

_POP = [bin(t).count("1") for t in range(32)]
# 自分のマス（ビット 0）を 0 としたときの、上右下左（ビット 1〜4）の内外の組。数字ごと
_CLUE = [[t for t in range(0, 32, 2) if _POP[t] == k] for k in range(5)]
# 点のまわりの 4 マス（時計回り）の組。市松模様（線が 4 本集まる）だけが不可
_CORNER = [t for t in range(0, 16, 2) if t != 10]


# ---------------------------------------------------------------- 問題


class Stage:
    """stages.txt の 1 行: 大きさ 色数 難しさ 数字（. は無し） 色（0 は無し） 内側（1 が内） [絵の名前]"""

    def __init__(self, line):
        p = line.split()
        self.n, self.k, self.level = int(p[0]), int(p[1]), int(p[2])
        self.raw = p[3:6]
        self.name = p[6] if len(p) > 6 else ""

    def clues(self):
        return [-1 if ch == "." else int(ch) for ch in self.raw[0]]

    def colors(self):
        return [int(ch) for ch in self.raw[1]]

    def inside(self):
        return [int(ch) for ch in self.raw[2]]


def load_stages(path):
    with open(path) as f:
        return [Stage(line) for line in f if line.strip()]


# ---------------------------------------------------------------- 解き手


class Rel:
    """マスどうしの、分かっている関係（偶奇つきの union-find）。"""

    def __init__(self, n, src=None):
        self.p = list(src.p) if src else list(range(n))
        self.q = list(src.q) if src else [0] * n
        self.bad = src.bad if src else False

    def find(self, a):
        x, p, q = 0, self.p, self.q
        while p[a] != a:
            x ^= q[a]
            a = p[a]
        return a, x

    def rel(self, a, b):
        """0 同じ側 / 1 反対側 / -1 まだ分からない"""
        a, x = self.find(a)
        b, y = self.find(b)
        return x ^ y if a == b else -1

    def join(self, a, b, d):
        """新しく分かったら True。食い違ったら bad を立てる。"""
        a, x = self.find(a)
        b, y = self.find(b)
        d ^= x ^ y
        if a == b:
            if d:
                self.bad = True
            return False
        self.p[a] = b
        self.q[a] = d
        return True


class Solver:
    def __init__(self, n, clues, colors):
        self.n, self.clues, self.colors = n, clues, colors
        self.out = o = n * n
        w = n + 1

        def cell(r, c):
            return r * n + c if 0 <= r < n and 0 <= c < n else o

        # 辺 (両側のマス a, b, 両端の点 u, v)。横の辺 n*(n+1) 本、続けて縦の辺
        self.edges = [(cell(r - 1, c), cell(r, c), r * w + c, r * w + c + 1) for r in range(w) for c in range(n)]
        self.edges += [(cell(r, c - 1), cell(r, c), r * w + c, r * w + c + w) for r in range(n) for c in range(w)]
        # マスの自分・上・右・下・左と、その辺
        self.around = [(r * n + c, cell(r - 1, c), cell(r, c + 1), cell(r + 1, c), cell(r, c - 1))
                       for r in range(n) for c in range(n)]
        h = n * w
        self.sides = [(-1, r * n + c, h + r * w + c + 1, r * n + n + c, h + r * w + c)
                      for r in range(n) for c in range(n)]
        self.corners = [(cell(r - 1, c - 1), cell(r - 1, c), cell(r, c), cell(r, c - 1))
                        for r in range(w) for c in range(w)]

    def edge_at(self, a, b):
        """隣り合う点 a, b の間の辺の番号。"""
        if a > b:
            a, b = b, a
        w = self.n + 1
        return a // w * self.n + a % w if b == a + 1 else self.n * w + a

    def start(self, st=None):
        """色と、盤面 st（辺の状態）から分かる関係。"""
        s = Rel(self.out + 1)
        first = {}
        for i, k in enumerate(self.colors):
            if k:
                if k in first:
                    s.join(first[k], i, 0)
                else:
                    first[k] = i
        self.reps = first
        if len(first) == 2:  # ルール: 2 色なら必ず反対側
            a, b = first.values()
            s.join(a, b, 1)
        if st:
            for i, (a, b, _, _) in enumerate(self.edges):
                if st[i]:
                    s.join(a, b, 1 if st[i] == LINE else 0)
        return s

    def _local(self, s, cells, masks):
        """数マスの内外の組 masks のうち、ありえるもので、いつも同じになる関係 [(a, b, d)]。None なら矛盾。"""
        m = len(cells)
        fs = [s.find(c) for c in cells]
        ties = []  # 分かっている関係 (i, j, 偶奇)
        for j in range(1, m):
            for i in range(j):
                if fs[i][0] == fs[j][0]:
                    ties.append((i, j, fs[i][1] ^ fs[j][1]))
                    break
        if len(ties) == m - 1:  # もう全部分かっている。合うかだけ見る
            pass
        ok = []
        for t in masks:
            for i, j, d in ties:
                if (t >> i ^ t >> j) & 1 != d:
                    break
            else:
                ok.append(t)
        if not ok:
            return None
        if len(ties) == m - 1:
            return ()
        t0 = ok[0]
        out = []
        for j in range(1, m):
            for i in range(j):
                if fs[i][0] == fs[j][0]:
                    continue
                for t in ok:
                    t ^= t0
                    if (t >> i ^ t >> j) & 1:
                        break
                else:
                    out.append((cells[i], cells[j], (t0 >> i ^ t0 >> j) & 1))
        return out

    def clue_facts(self, s, i):
        return self._local(s, self.around[i], _CLUE[self.clues[i]])

    def corner_facts(self, s, i):
        return self._local(s, self.corners[i], _CORNER)

    def loop_facts(self, s):
        """途中で閉じる輪を禁止する。None なら矛盾。"""
        g = list(range((self.n + 1) * (self.n + 1)))

        def f(x):
            while g[x] != x:
                g[x] = g[g[x]]
                x = g[x]
            return x

        roots = [s.find(i) for i in range(self.out + 1)]
        st = []
        for a, b, _, _ in self.edges:
            (ra, xa), (rb, xb) = roots[a], roots[b]
            st.append(xa ^ xb if ra == rb else -1)
        lines, closed = 0, -1
        for i, (_, _, u, v) in enumerate(self.edges):
            if st[i] == 1:
                lines += 1
                u, v = f(u), f(v)
                if u == v:
                    closed = u
                else:
                    g[u] = v
        cnt = {}
        for i, (_, _, u, _) in enumerate(self.edges):
            if st[i] == 1:
                u = f(u)
                cnt[u] = cnt.get(u, 0) + 1

        def fits(x):  # 今の線（と x）だけで、全部の数字が合うか
            num = [0] * (self.out + 1)
            for i, (a, b, _, _) in enumerate(self.edges):
                if st[i] == 1 or i == x:
                    num[a] += 1
                    num[b] += 1
            return all(k < 0 or num[i] == k for i, k in enumerate(self.clues))

        if closed >= 0:
            if cnt[f(closed)] != lines or not fits(-1):
                return None
            return [(a, b, 0) for i, (a, b, _, _) in enumerate(self.edges) if st[i] < 0]
        out = []
        for i, (a, b, u, v) in enumerate(self.edges):
            if st[i] < 0 and f(u) == f(v) and not (cnt.get(f(u)) == lines and fits(i)):
                out.append((a, b, 0))
        return out

    def _third(self, s):
        """ルール: 3 色なら、同じ側なのは 2 色だけ（残りの 1 色は反対側）。"""
        if len(self.reps) != 3:
            return ()
        r = list(self.reps.values())
        return [(r[a], r[c], 1) for a, b, c in ((0, 1, 2), (0, 2, 1), (1, 2, 0)) if s.rel(r[a], r[b]) == 0]

    def propagate(self, s, sweeps=999):
        go = True
        while go and not s.bad and sweeps > 0:
            sweeps -= 1
            go = False
            for a, b, d in self._third(s):
                go = s.join(a, b, d) or go
            jobs = [(self.clue_facts, i) for i, k in enumerate(self.clues) if k >= 0]
            jobs += [(self.corner_facts, i) for i in range(len(self.corners))]
            for fn, i in jobs:
                facts = fn(s, i)
                if facts is None:
                    s.bad = True
                    return s
                for a, b, d in facts:
                    go = s.join(a, b, d) or go
            facts = self.loop_facts(s)
            if facts is None:
                s.bad = True
                return s
            for a, b, d in facts:
                go = s.join(a, b, d) or go
        return s

    def solve(self):
        """推理だけで全部決まれば、マスの内外（1 が内）。決まらなければ None。"""
        s = self.propagate(self.start())
        ans = [s.rel(i, self.out) for i in range(self.out)]
        return None if s.bad or -1 in ans else ans


# ---------------------------------------------------------------- 遊んでいる盤面


class Game:
    def __init__(self, stage, saved=None):
        self.stage = stage
        self.n = n = stage.n
        self.clues, self.base, self.inside = stage.clues(), stage.colors(), stage.inside()
        self.sv = Solver(n, self.clues, self.base)
        self.edges = self.sv.edges
        self.ks = sorted(set(self.base) - {0})  # 問題の色
        ins = self.inside + [0]
        self.sol = [LINE if ins[a] != ins[b] else CROSS for a, b, _, _ in self.edges]
        self.e = [0] * len(self.edges)  # 線とバツ
        self.c = [0] * (n * n)  # 書き込みの色
        self.o = 0  # 盤の外の書き込みの色
        self.m = 0  # 変えた色 (もと, 変えた後)。無ければ 0
        self.hist = []
        self._tap = -1  # 直前に触った辺（同じ辺を続けて触ったら 1 手にまとめる）
        if saved:
            self._decode(saved)

    # ---- 記録

    def encode(self):
        if not (any(self.e) or any(self.c) or self.o or self.m):
            return None
        return "%s|%s|%d|%s" % ("".join(map(str, self.e)), "".join(map(str, self.c)), self.o,
                                "%d%d" % self.m if self.m else "")

    def _decode(self, t):
        try:
            e, c, o, m = t.split("|")
            e, c = [int(ch) for ch in e], [int(ch) for ch in c]
            o, m = int(o), (int(m[0]), int(m[1])) if m else 0
        except (ValueError, AttributeError, IndexError):
            return
        ok = set(self.ks + [0, ANTI])
        if (len(e) == len(self.e) and len(c) == len(self.c) and max(e) <= CROSS and set(c) <= ok and o in ok
                and (not m or len(self.ks) == 3 and m in MERGES)):
            self.e, self.c, self.o, self.m = e, c, o, m

    # ---- 色

    def eff(self, k):
        """「色を変える」を反映した色。"""
        return self.m[1] if self.m and k == self.m[0] else k

    def color(self, i):
        return self.eff(self.base[i])

    def inks(self):
        """今の盤にある色。"""
        return sorted({self.eff(k) for k in self.ks})

    def pens(self):
        """書き込みに使える色。"""
        ks = self.inks()
        return ks + [ANTI] if len(self.ks) == 1 else ks

    def side(self, k):
        """色 k の本当の側（1 が内）。"""
        if k == ANTI:
            return 1 - self.side(self.ks[0])
        return self.inside[self.base.index(k)]

    # ---- 操作

    def _snap(self):
        self._tap = -1
        self.hist.append((self.e[:], self.c[:], self.o, self.m))
        del self.hist[:-300]

    def tap_edge(self, i, to=None):
        """辺を 空 → 線 → バツ → 空 と変える（to があればその状態に）。同じ辺を続けて触る間は 1 手。"""
        if self._tap != i or not self.hist:
            self._snap()
            self._tap = i
        self.e[i] = (self.e[i] + 1) % 3 if to is None else to
        if self.e[i] == self.hist[-1][0][i]:  # ひと回りして元に戻ったら、手として残さない
            self.hist.pop()
            self._tap = -1

    def cross_rest(self, c):
        """線の数が数字と合っているマス c の、まだ何も付けていない辺を全部バツにする（1 手）。変えた辺を返す。"""
        ids = self.sv.sides[c][1:]
        if sum(1 for i in ids if self.e[i] == LINE) != self.clues[c]:
            return []
        ids = [i for i in ids if self.e[i] == EMPTY]
        if ids:
            self._snap()
            for i in ids:
                self.e[i] = CROSS
        return ids

    def begin(self):
        """なぞって続けて変える操作の始め（ここまでを 1 手にする）。"""
        self._snap()

    def undo(self):
        if not self.hist:
            return False
        self._tap = -1
        self.e, self.c, self.o, self.m = self.hist.pop()
        return True

    def reset(self):
        if self.encode():
            self._snap()
            self.e, self.c, self.o, self.m = [0] * len(self.e), [0] * len(self.c), 0, 0

    def next_outside(self):
        ks = [0] + self.pens()
        self._snap()
        self.o = ks[(ks.index(self.eff(self.o)) + 1) % len(ks)]

    def set_merge(self, m):
        self._snap()
        self.m = 0 if self.m == m else m

    def solved(self):
        return all((a == LINE) == (b == LINE) for a, b in zip(self.e, self.sol))

    # ---- まちがい

    def wrong(self):
        """(まちがった辺, まちがった書き込みのマス, 盤の外がまちがいか, 色の変え方がまちがいか)"""
        ins = self.inside
        return ([i for i, v in enumerate(self.e) if v and v != self.sol[i]],
                [i for i, k in enumerate(self.c) if k and ins[i] != self.side(k)],
                bool(self.o) and self.side(self.o) != 0,
                bool(self.m) and self.side(self.m[0]) != self.side(self.m[1]))

    def merge_error(self):
        return "色の変更がまちがっています。%sと%sは反対側です。" % (COLORS[self.m[0]][0], COLORS[self.m[1]][0])

    # ---- ヒント（まちがいが無いときに呼ぶ）

    def hint(self):
        """次に決まる所を 1 つ。{"e": 辺, "d": 1 線 / 0 バツ, "t": 文, "cells": [], "path": [], "lv": 難しさ}。

        色をまとめられるときは "e" の代わりに "m": (もと, 変えた後)。見つからなければ None。
        """
        sv, o = self.sv, self.sv.out
        col = [self.color(i) for i in range(o)] + [0]
        sv.colors = col[:o]  # 正しい「色の変更」は手がかりとして使う
        s = sv.start(self.e)
        self._col = col
        self._go = None
        todo = [i for i, v in enumerate(self.e) if not v]
        if not todo:
            return None
        where = {}
        for i in todo:
            a, b = self.edges[i][:2]
            where[(a, b)] = where[(b, a)] = i
        deep = False
        while True:
            r = self._known(s, todo, deep)
            if r and r["lv"] <= 2:
                return r
            facts = []
            hard = None
            for i, k in enumerate(self.clues):
                if k >= 0:
                    for f in sv.clue_facts(s, i) or ():
                        facts.append((f, 0, i))
            for i in range(len(sv.corners)):
                for f in sv.corner_facts(s, i) or ():
                    facts.append((f, 1, i))
            for f in sv.loop_facts(s) or ():
                facts.append((f, 2, 0))
            # 見ただけで分かるもの → 番号の道でたどれるもの → 色をまとめる → 数字と道の組み合わせ、の順
            for f, kind, i in facts:
                e = where.get((f[0], f[1]))
                if e is None:
                    continue
                if kind == 0:
                    if e not in sv.sides[i]:
                        q = None
                        if hard is None:
                            q = self._pair(s, i, e, f[2])
                    else:
                        q = self._count(i, e, f[2])
                        if q is None and hard is None:
                            q = self._pair(s, i, e, f[2])
                elif kind == 1:
                    q = self._corner(i, e, f[2], deep)
                else:
                    q = {"e": e, "d": 0, "cells": [], "lv": 1,
                         "t": "ここに線を引くと、途中で小さな輪が閉じてしまいます。だから×です。"}
                if q and q["lv"] <= 1:
                    return q
                hard = hard or q
            if r and r["lv"] < 9:
                return r
            m = self._merge(s, deep)
            if m:
                return m
            if r or hard:
                return r or hard
            if not facts:
                return None
            deep = True
            for f, _, _ in facts:
                s.join(*f)

    def _steps(self, c):
        """盤に見えている手がかり（線・バツ・色）で、マス c から行けるマス [(マス, 行き方)]。"""
        if self._go is None:
            go = self._go = [[] for _ in range(self.sv.out + 1)]
            for i, v in enumerate(self.e):
                if v:
                    a, b = self.edges[i][:2]
                    go[a].append((b, v))
                    go[b].append((a, v))
            self._by = {}
            for i, k in enumerate(self._col):
                if k:
                    self._by.setdefault(k, []).append(i)
        k = self._col[c]
        for x in self._go[c]:
            yield x
        if k:
            for j in self._by[k]:
                if j != c:
                    yield j, 3  # 同じ色
            if len(self._by) == 2:
                for q in self._by:
                    if q != k:
                        for j in self._by[q]:
                            yield j, 4  # 2 色の盤の、違う色

    def _tree(self, a):
        """a からの一番短い道（幅優先）。{マス: (前のマス, 行き方)}"""
        t = {a: None}
        q = [a]
        for c in q:
            for j, how in self._steps(c):
                if j not in t:
                    t[j] = (c, how)
                    q.append(j)
        return t

    def _route(self, a, b, tree=None):
        """a から b への道 [(前のマス, マス, 行き方)]。無ければ None。"""
        t = tree or self._tree(a)
        if b not in t:
            return None
        r = []
        while t[b]:
            r.insert(0, (t[b][0], b, t[b][1]))
            b = t[b][0]
        return r

    def _name(self, c, j):
        return "盤の外" if c == self.sv.out else NUM[j]

    def _walk(self, r):
        """道 r の説明。"""
        o, nm = self.sv.out, self._name
        if len(r) > 3:
            walls = sum(1 for x in r if x[2] in (LINE, 4))
            return "%sから%sまで番号順にたどると、%s。だから、" % (
                nm(r[0][0], 0), nm(r[-1][1], len(r)),
                "線や色の違いで、内と外が%d回入れ替わります" % walls if walls else "線を1回もまたがず、色も変わりません")
        out = ""
        for j, (x, y, how) in enumerate(r):
            cx, cy = COLORS.get(self._col[x], "?")[0], COLORS.get(self._col[y], "?")[0]
            why = {3: "同じ%sなので同じ側" % cx, 4: "%sと%sなので反対側" % (cx, cy), LINE: "間が線なので反対側",
                   CROSS: "間が×なので、どちらも輪の外" if o in (x, y) else "間が×なので同じ側"}[how]
            out += "%sと%sは%s。" % (nm(x, j), nm(y, j + 1), why)
        return out + ("つまり、" if len(r) > 1 else "だから、")

    def _known(self, s, todo, deep):
        """もう関係が分かっているのに、まだ印の無い辺のうち、道が一番短いもの。"""
        best = None
        o = self.sv.out
        for i in todo:
            a, b = self.edges[i][:2]
            d = s.rel(a, b)
            if d < 0:
                continue
            if a == o:
                a, b = b, a
            r = self._route(a, b)
            if r is None or len(r) > 19:
                if best is None:
                    best = (99, i, d, None, [x for x in (a, b) if x < o])
            elif best is None or len(r) < best[0]:
                best = (len(r), i, d, r, [])
                if len(r) == 1:
                    break
        if best is None:
            return None
        ln, i, d, r, cells = best
        if r is None:
            return {"e": i, "d": d, "cells": cells, "lv": 9,
                    "t": "少し難しい所です。数字や角のまわりの「内と外」をつないで考えると、両側のマスは%sです。"
                         % ("反対側なので線" if d else "同じ側なので×")}
        t = self._walk(r) + "%sと%sは%sです。" % (self._name(r[0][0], 0), self._name(r[-1][1], ln),
                                             "反対側で、間は線" if d else "同じ側で、間は×")
        return {"e": i, "d": d, "t": t, "cells": [], "path": [r[0][0]] + [x[1] for x in r],
                "lv": 1 if ln == 1 else 2 if ln == 2 else 3 if ln == 3 else 4}

    def _merge(self, s, deep):
        """3 色のうち、同じ側の 2 色が分かったら、まとめるようにすすめる。"""
        if len(self._by if self._go else set(self._col) - {0}) != 3:
            return None
        rep = self.sv.reps
        for m in MERGES:
            d = s.rel(rep[m[0]], rep[m[1]])
            x = [k for k in rep if k not in m][0]
            if d < 0 and s.rel(rep[m[0]], rep[x]) == 1 and s.rel(rep[m[1]], rep[x]) == 1:
                d = 0
            if d != 0:
                continue
            a, b = COLORS[m[0]][0], COLORS[m[1]][0]
            best = None
            for c in self._by[m[0]] if self._go else ():
                t = self._tree(c)
                for j in self._by[m[1]]:
                    r = self._route(c, j, t)
                    if r and (best is None or len(r) < len(best)):
                        best = r
                break  # 同じ色はどこからでも 1 歩なので、1 マスから調べれば足りる
            t = self._walk(best) if best and len(best) <= 19 else "数字や角のまわりも合わせて考えると、"
            return {"m": m, "cells": [], "path": [best[0][0]] + [x[1] for x in best] if best else [], "lv": 4,
                    "t": t + "%sと%sは同じ側です。「%s→%s」で色をまとめられます。" % (a, b, a, b)}
        return None

    def _count(self, i, e, d):
        """数字のまわりの線とバツを数えるだけで分かるヒント。"""
        k = self.clues[i]
        st = [self.e[x] for x in self.sv.sides[i][1:]]
        n, free = st.count(LINE), st.count(EMPTY)
        if n == k:
            t = "数字%dのまわりには、もう線が%d本あります。残りは×です。" % (k, k) if k else "数字0のまわりには線を引けないので、全部×です。"
        elif n + free == k:
            t = "数字%dのまわりは、×でない所がちょうど%dか所です。だから残りは全部線です。" % (k, k)
        else:
            return None
        return {"e": e, "d": d, "t": t, "cells": [i], "lv": 1}

    def _pair(self, s, i, e, d):
        """「隣の 2 マスの関係」を使う数字のヒント。逆にすると本数が合わない、と示す。"""
        sv, o, k = self.sv, self.sv.out, self.clues[i]
        ar, sd = sv.around[i], sv.sides[i]
        free = [j for j in (1, 2, 3, 4) if not self.e[sd[j]]]
        fixed = sum(1 << j for j in (1, 2, 3, 4) if self.e[sd[j]] == LINE)
        fm = sum(1 << j for j in free)
        masks = [t for t in range(0, 32, 2) if t & ~fm == fixed]
        ps = []
        for x in range(len(free)):
            for y in range(x + 1, len(free)):
                a, b = ar[free[x]], ar[free[y]]
                r = s.rel(a, b)
                if r >= 0:
                    way = [] if a == b else self._route(a, b)
                    ps.append((len(way) if way is not None else 99, free[x], free[y], a, b, r, way))
        ps.sort(key=lambda p: p[0])
        at = sd.index(e) if e in sd else 0
        if not at:  # 印を付ける所が、数字のマスの辺ではなく、隣のマスと盤の外の間
            a, b = self.edges[e][:2]
            if a not in ar[1:] or b not in ar[1:]:
                return None
            ja, jb = ar.index(a, 1), ar.index(b, 1)

        def rest(use):
            return [t for t in masks if all((t >> p[1] ^ t >> p[2]) & 1 == p[5] for p in use)]

        def enough(use):
            if at:
                return all(_POP[t] != k for t in rest(use) if t >> at & 1 != d)
            return all((t >> ja ^ t >> jb) & 1 == d for t in rest(use) if _POP[t] == k)

        one = [p for p in ps if enough([p])][:1]
        use = one or ps
        mark = "線" if d else "×"
        if not enough(use):
            return {"e": e, "d": d, "cells": [i], "lv": 9,
                    "t": "少し難しい所です。離れたマスの「内と外」も使うと、数字%dに合わせるには、枠の所を%sにするしかありません。" % (k, mark)}
        t, path = "", []
        js = sorted({p[1] for p in use} | {p[2] for p in use})
        cols = {self._col[ar[j]] if ar[j] != o else -1 for j in js}
        if not one and len(js) >= 3 and len(cols) == 1 and 0 not in cols:
            c = cols.pop()
            t = "%sのマスは、どれも%sなので同じ側です。だから%dつの辺は「全部線」か「全部×」。" % (
                "・".join(DIR[j] for j in js), COLORS[c][0] if c > 0 else "盤の外", len(js))
            use_text = []
        else:
            use_text = use
        for ln, x, y, a, b, r, way in use_text:
            u = "%sと%s" % (DIR[x], DIR[y])
            if a == b:
                t += "%sのマスはどちらも盤の外なので同じ側です。" % u
            elif ln == 1 and way[0][2] == 3:
                t += "%sのマスはどちらも%sなので同じ側です。" % (u, COLORS[self._col[a]][0])
            elif ln == 1 and way[0][2] == 4:
                t += "%sのマスは%sと%sなので反対側です。" % (u, COLORS[self._col[a]][0], COLORS[self._col[b]][0])
            elif way and not path and ln <= 19:
                path = [a] + [w[1] for w in way]
                t += "%sのマスは、番号の道をたどると%sです。" % (u, "反対側" if r else "同じ側")
            else:
                t += "%sのマスは%sです。" % (u, "反対側" if r else "同じ側")
            t += "だから%sの辺は%s。" % (u, "「片方だけ線」" if r else "「両方線」か「両方×」")
        if at:
            c = sorted({_POP[m] for m in rest(use) if m >> at & 1 != d})
            w = "×" if d else "線"
            if not c:
                t += "枠の所は%sしかありません。" % mark
            elif c[0] > k:
                t += "もし枠の所が%sだと、数字%dのまわりの線が%d本以上になって多すぎます。だから%sです。" % (w, k, c[0], mark)
            elif c[-1] < k:
                t += "もし枠の所が%sだと、数字%dのまわりの線が最大でも%d本で足りません。だから%sです。" % (w, k, c[-1], mark)
            else:
                t += "もし枠の所が%sだと、数字%dのまわりの線は%s本になって、%d本にできません。だから%sです。" % (
                    w, k, "本か".join(map(str, c)), k, mark)
        else:
            j = jb if ar[ja] == o else ja
            t += "数字%dに合わせると、どの引き方でも%sのマスは盤の外と%sになります。だから間の枠の所は%sです。" % (
                k, DIR[j], "反対側" if d else "同じ側", mark)
        return {"e": e, "d": d, "t": t, "cells": [i], "path": path, "lv": 5}

    def _corner(self, i, e, d, deep):
        near = [j for j, x in enumerate(self.edges) if i in x[2:]]
        n = sum(1 for j in near if self.e[j] == LINE)
        free = sum(1 for j in near if not self.e[j])
        cells, lv = [], 1
        if n == 2:
            t = "枠の端の点には、もう線が2本来ています。枝分かれはできないので、残りは×です。"
        elif free == 1:
            t = ("枠の端の点に来た線は、行き先がここしか残っていません。だから線です。" if n else
                 "枠の端の点は、ほかが全部×です。線を引くと行き止まりになるので、×です。")
        else:
            cells, lv = [c for c in self.sv.corners[i] if c < self.sv.out], 9 if deep or d else 6
            t = ("1つの点に集まる線は0本か2本だけです。まわりの4マスの内と外から、枠の所は線です。" if d else
                 "もし枠の所に線を引くと、まわりの4マスの内と外が市松模様になり、1つの点に線が4本集まってしまいます。だから×です。")
        return {"e": e, "d": d, "t": t, "cells": cells, "lv": lv}


# ---------------------------------------------------------------- 記録


class Store:
    """クリアの記録と途中の盤面。

    {"clear": [0, 3, ...], "play": {"3": Game.encode()}, "last": 最後に遊んだ問題, "v": 1}   番号は 0 から
    """

    def __init__(self, path=None):
        self.path = path or SAVE
        self.clear, self.play, self.last = set(), {}, 0
        d = None
        for p in (self.path, self.path + ".tmp"):  # 書き替えの途中で切れたときは .tmp に残っている
            try:
                with open(p) as f:
                    d = json.load(f)
                break
            except (OSError, ValueError):
                pass
        if not isinstance(d, dict):
            return
        try:
            self.clear = set(int(v) for v in d.get("clear") or [])
            self.play = dict(d.get("play") or {})
            self.last = int(d.get("last", 0))
        except (TypeError, ValueError) as e:
            print("cslither: bad save", e)

    def set_play(self, i, text):
        if text:
            self.play[str(i)] = text
        else:
            self.play.pop(str(i), None)

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump({"clear": sorted(self.clear), "play": self.play, "last": self.last, "v": 1}, f)
            try:
                os.remove(self.path)
            except OSError:
                pass
            os.rename(tmp, self.path)
        except OSError as e:
            print("cslither: save failed", e)
