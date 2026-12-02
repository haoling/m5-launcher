# クイーン置き: 盤面の状態とルール（画面は触らない。PC の Python でも動く）
#
# マスの番号は 左上から行ごとに 0, 1, ..., N*N-1。マスの状態は EMPTY / CROSS / QUEEN。

EMPTY = 0
CROSS = 1
QUEEN = 2


class Game:
    def __init__(self, n, reg, sol, cells=None):
        self.n = n
        self.reg = reg
        self.sol = sol  # 行ごとのクイーンの列
        self.cells = list(cells) if cells else [EMPTY] * (n * n)
        self.history = []  # 元に戻す: [[(マス, 前の状態), ...], ...]
        # マスごとに、そこにクイーンがあると置けなくなるマス（同じ行・列・エリアと周り 8 マス）
        self.peers = []
        for i in range(n * n):
            r, c = divmod(i, n)
            p = []
            for j in range(n * n):
                if j == i:
                    continue
                rr, cc = divmod(j, n)
                if rr == r or cc == c or reg[j] == reg[i] or (-1 <= rr - r <= 1 and -1 <= cc - c <= 1):
                    p.append(j)
            self.peers.append(p)

    # ------------------------------------------------------------ 変える

    def change(self, changes):
        """[(マス, 新しい状態), ...] をまとめて 1 手として変える。変わったら True。"""
        undo = []
        for i, s in changes:
            if self.cells[i] != s:
                undo.append((i, self.cells[i]))
                self.cells[i] = s
        if undo:
            self.history.append(undo)
            if len(self.history) > 200:
                del self.history[0]
        return bool(undo)

    def tap(self, i):
        """触った: 空 → ✕ → クイーン → 空。"""
        return self.change([(i, (self.cells[i] + 1) % 3)])

    def mark(self, i, undo):
        """なぞって✕を付ける（空きマスだけ）。まとめて 1 手にするため、元の状態を undo に足す。"""
        if self.cells[i] != EMPTY:
            return False
        undo.append((i, EMPTY))
        self.cells[i] = CROSS
        return True

    def commit(self, undo):
        """mark() でためた変更を 1 手として残す。"""
        if undo:
            self.history.append(undo)
            if len(self.history) > 200:
                del self.history[0]

    def undo(self):
        if not self.history:
            return False
        for i, s in reversed(self.history.pop()):
            self.cells[i] = s
        return True

    def reset(self):
        return self.change([(i, EMPTY) for i in range(self.n * self.n)])

    # ------------------------------------------------------------ 調べる

    def queens(self):
        return [i for i, s in enumerate(self.cells) if s == QUEEN]

    def conflicts(self):
        """ルールに反しているクイーンのマスの集合。"""
        qs = self.queens()
        bad = set()
        for k, a in enumerate(qs):
            pa = self.peers[a]
            for b in qs[k + 1 :]:
                if b in pa:
                    bad.add(a)
                    bad.add(b)
        return bad

    def blocked(self):
        """置いたクイーンのせいで、もうクイーンを置けない空きマスの集合（おたすけの点）。"""
        out = set()
        for q in self.queens():
            for j in self.peers[q]:
                if self.cells[j] == EMPTY:
                    out.add(j)
        return out

    def solved(self):
        qs = self.queens()
        return len(qs) == self.n and not self.conflicts()

    def is_answer(self, i):
        r, c = divmod(i, self.n)
        return self.sol[r] == c

    def hint(self):
        """(マス, 種類)。種類は "wrong"（間違ったクイーン）/ "cross"（答えのマスに✕）/
        "here"（ここにクイーン）。もう解けていれば None。"""
        n = self.n
        for i in self.queens():
            if not self.is_answer(i):
                return i, "wrong"
        for r in range(n):
            i = r * n + self.sol[r]
            if self.cells[i] == CROSS:
                return i, "cross"
        # まだクイーンの無い答えのマスのうち、エリアの小さいものから
        size = {}
        for g in self.reg:
            size[g] = size.get(g, 0) + 1
        best = None
        for r in range(n):
            i = r * n + self.sol[r]
            if self.cells[i] != QUEEN:
                key = size[self.reg[i]]
                if best is None or key < best[0]:
                    best = (key, i)
        return (best[1], "here") if best else None

    def encode(self):
        return "".join(str(s) for s in self.cells)

    @staticmethod
    def decode(s, n):
        if not s or len(s) != n * n:
            return None
        try:
            return [int(ch) % 3 for ch in s]
        except ValueError:
            return None


def region_colors(n, reg, kinds):
    """隣り合うエリアが同じ塗りにならないように、エリアごとの塗りの番号を決める。

    使う塗りはなるべく少なく（若い番号から）する。kinds は使える塗りの数。
    """
    adj = [set() for _ in range(n)]
    for i in range(n * n):
        r, c = divmod(i, n)
        for j in ((i + 1) if c + 1 < n else -1, (i + n) if r + 1 < n else -1):
            if j >= 0 and reg[j] != reg[i]:
                adj[reg[i]].add(reg[j])
                adj[reg[j]].add(reg[i])
    order = sorted(range(n), key=lambda g: -len(adj[g]))
    for k in range(1, kinds + 1):
        col = [-1] * n

        def rec(t):
            if t == len(order):
                return True
            g = order[t]
            for c in range(k):
                if all(col[h] != c for h in adj[g]):
                    col[g] = c
                    if rec(t + 1):
                        return True
            col[g] = -1
            return False

        if rec(0):
            return col
    return [g % kinds for g in range(n)]
