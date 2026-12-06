# スリザーリンク: 盤面の状態とルール（画面は触らない。PC の Python でも動く）
#
# R×C マスの盤に (R+1)×(C+1) の点が並ぶ。辺の番号は、横の辺（点の行 r=0..R、列 c=0..C-1）が
# r*C+c、続けて縦の辺（行 r=0..R-1、点の列 c=0..C）が (R+1)*C + r*(C+1)+c。
# 点の番号は r*(C+1)+c、マスの番号は r*C+c。辺の状態は EMPTY / LINE / CROSS。

EMPTY = 0
LINE = 1
CROSS = 2


class Game:
    def __init__(self, rows, cols, clues, sol, edges=None):
        self.rows = rows
        self.cols = cols
        self.clues = clues  # マスごとの数字（None は数字なし）
        self.sol = sol  # 辺ごとに 1（答えの輪が通る）/ 0
        nh = (rows + 1) * cols
        self.nh = nh
        self.ne = nh + rows * (cols + 1)
        self.ndots = (rows + 1) * (cols + 1)
        self.edges = list(edges) if edges else [EMPTY] * self.ne
        self.history = []  # 元に戻す: [[(辺, 前の状態), ...], ...]

        d1 = cols + 1
        self.cell_edges = []
        for r in range(rows):
            for c in range(cols):
                self.cell_edges.append((r * cols + c, (r + 1) * cols + c, nh + r * d1 + c, nh + r * d1 + c + 1))
        self.edge_dots = []
        for r in range(rows + 1):
            for c in range(cols):
                self.edge_dots.append((r * d1 + c, r * d1 + c + 1))
        for r in range(rows):
            for c in range(cols + 1):
                self.edge_dots.append((r * d1 + c, (r + 1) * d1 + c))
        self.edge_cells = [[] for _ in range(self.ne)]
        for i, es in enumerate(self.cell_edges):
            for e in es:
                self.edge_cells[e].append(i)
        self.dot_edges = [[] for _ in range(self.ndots)]
        for e, (a, b) in enumerate(self.edge_dots):
            self.dot_edges[a].append(e)
            self.dot_edges[b].append(e)

    # ------------------------------------------------------------ 位置

    def h_edge(self, r, c):
        return r * self.cols + c

    def v_edge(self, r, c):
        return self.nh + r * (self.cols + 1) + c

    def edge_pos(self, e):
        """("h" / "v", 行, 列)。"""
        if e < self.nh:
            r, c = divmod(e, self.cols)
            return "h", r, c
        r, c = divmod(e - self.nh, self.cols + 1)
        return "v", r, c

    def edge_between(self, a, b):
        """点 a と点 b を結ぶ辺（隣り合っていなければ None）。"""
        for e in self.dot_edges[a]:
            if b in self.edge_dots[e]:
                return e
        return None

    # ------------------------------------------------------------ 変える

    def _push(self, undo):
        if undo:
            self.history.append(undo)
            if len(self.history) > 300:
                del self.history[0]

    def change(self, changes):
        """[(辺, 新しい状態), ...] をまとめて 1 手として変える。変わったら True。"""
        undo = []
        for e, s in changes:
            if self.edges[e] != s:
                undo.append((e, self.edges[e]))
                self.edges[e] = s
        self._push(undo)
        return bool(undo)

    def tap(self, e):
        """触った: 空 → 線 → × → 空。"""
        return self.change([(e, (self.edges[e] + 1) % 3)])

    def cross_cell(self, i):
        """マス i の 4 辺を全部×にする（1 手）。変わったら True。"""
        return self.change([(e, CROSS) for e in self.cell_edges[i]])

    def cross_rest(self, i):
        """マス i の線を引いていない辺を全部×にする（1 手）。変わったら True。"""
        return self.change([(e, CROSS) for e in self.cell_edges[i] if self.edges[e] == EMPTY])

    def put(self, e, s, undo):
        """なぞって線を引く・消す。まとめて 1 手にするため、元の状態を undo に足す。"""
        if self.edges[e] == s:
            return False
        undo.append((e, self.edges[e]))
        self.edges[e] = s
        return True

    def commit(self, undo):
        """put() でためた変更を 1 手として残す。"""
        self._push(undo)

    def undo(self):
        if not self.history:
            return False
        for e, s in reversed(self.history.pop()):
            self.edges[e] = s
        return True

    def reset(self):
        return self.change([(e, EMPTY) for e in range(self.ne)])

    # ------------------------------------------------------------ 調べる

    def lines(self):
        return sum(1 for s in self.edges if s == LINE)

    def cell_count(self, i):
        """マス i の (線の数, 空きの数)。"""
        on = unk = 0
        for e in self.cell_edges[i]:
            s = self.edges[e]
            if s == LINE:
                on += 1
            elif s == EMPTY:
                unk += 1
        return on, unk

    def cell_state(self, i):
        """0 まだ / 1 ちょうど合っている / 2 もう合わない（線が多すぎる・引ける辺が足りない）。"""
        k = self.clues[i]
        if k is None:
            return 0
        on, unk = self.cell_count(i)
        if on > k or on + unk < k:
            return 2
        return 1 if on == k else 0

    def dot_count(self, d):
        on = unk = 0
        for e in self.dot_edges[d]:
            s = self.edges[e]
            if s == LINE:
                on += 1
            elif s == EMPTY:
                unk += 1
        return on, unk

    def bad_dot(self, d):
        """枝分かれ（線が 3 本以上）か、行き止まり（線が 1 本で、ほかが全部×か盤の端）。"""
        on, unk = self.dot_count(d)
        return on > 2 or (on == 1 and unk == 0)

    def is_loop(self):
        """引いた線が、ちょうど 1 本の閉じた輪になっているか。"""
        deg = [0] * self.ndots
        total = 0
        for e, s in enumerate(self.edges):
            if s == LINE:
                a, b = self.edge_dots[e]
                deg[a] += 1
                deg[b] += 1
                total += 1
        if not total:
            return False
        for v in deg:
            if v and v != 2:
                return False
        # 線をたどって 1 周したとき、全部の線を通るか
        start = 0
        while not deg[start]:
            start += 1
        prev = None
        cur = start
        n = 0
        while True:
            nxt = None
            for e in self.dot_edges[cur]:
                if e != prev and self.edges[e] == LINE:
                    nxt = e
                    break
            a, b = self.edge_dots[nxt]
            cur = b if a == cur else a
            prev = nxt
            n += 1
            if cur == start:
                break
        return n == total

    def clues_ok(self):
        for i, k in enumerate(self.clues):
            if k is not None and self.cell_count(i)[0] != k:
                return False
        return True

    def solved(self):
        return self.clues_ok() and self.is_loop()

    def hint(self):
        """(辺, 種類)。種類は "line"（答えに無い線）/ "cross"（答えの辺に×）/
        "here"（ここに線が入る）。もう解けていれば None。"""
        ed = self.edges
        sol = self.sol
        for e in range(self.ne):
            if ed[e] == LINE and not sol[e]:
                return e, "line"
        for e in range(self.ne):
            if ed[e] == CROSS and sol[e]:
                return e, "cross"
        # まだ引いていない答えの辺のうち、引いた線の続き → 数字の大きいマスの辺 → 最初の辺
        best = None
        for e in range(self.ne):
            if ed[e] == LINE or not sol[e]:
                continue
            key = 0
            for d in self.edge_dots[e]:
                if self.dot_count(d)[0] == 1:
                    key += 10
            for i in self.edge_cells[e]:
                k = self.clues[i]
                if k is not None:
                    key += 1 + k
            if best is None or key > best[0]:
                best = (key, e)
        return (best[1], "here") if best else None

    def encode(self):
        return "".join(str(s) for s in self.edges)

    @staticmethod
    def decode(s, ne):
        if not s or len(s) != ne:
            return None
        try:
            return [int(ch) % 3 for ch in s]
        except ValueError:
            return None
