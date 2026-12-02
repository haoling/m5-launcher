# 橋かけ: パズルの決まりと、理由つきで 1 手ずつ解くソルバー
#
# 端末（MicroPython）とステージを作るツール（tools/make_hashi_stages.py）の両方で使う。
#
# 盤は W x H のマス。マスの番号は i = 行 * W + 列。島のあるマスには数字（1〜8）が書いてある。
# 「辺」は、横か縦に向かい合っていて、間に島が無い 2 つの島の組。辺ごとに橋の本数（0〜2）を持つ。
#
# 決まり:
#   - 島どうしを縦か横にまっすぐな橋でつなぐ。1 つの組の間にかけられる橋は 2 本まで
#   - 橋はほかの橋や島をまたげない（交差しない）
#   - 島から出る橋の本数は、島の数字と同じにする
#   - すべての島が橋でひとつながりになる
#
# ステージの 1 行（stages.txt）は LINE_LEN 文字（改行を含む）:
#   幅 2 桁 + 高さ 2 桁 + 盤 W*H 文字（. / 1〜8）+ 答え（辺の順に 0〜2）+ 空白で埋める
# 辺の順は make_edges() が決める（島を番号順に見て、右、下の順）。

LINE_LEN = 256


class Puzzle:
    def __init__(self, w, h, grid, ans=None):
        self.w = w
        self.h = h
        self.grid = grid  # マスごとの数字（0 = 島なし）
        self.isl = [i for i in range(w * h) if grid[i]]  # 島のマス
        self.num = [grid[i] for i in self.isl]  # 島ごとの数字
        self.at = {}  # マス → 島の番号
        for k, i in enumerate(self.isl):
            self.at[i] = k
        self.make_edges()
        self.ans = ans

    def make_edges(self):
        w, h = self.w, self.h
        # edges[e] = (島 a, 島 b, 横なら True, 間のマスの並び)
        self.edges = []
        self.inc = [[] for _ in self.isl]  # 島ごとの辺
        for k, i in enumerate(self.isl):
            r, c = divmod(i, w)
            for dr, dc, horiz in ((0, 1, True), (1, 0, False)):
                cells = []
                rr, cc = r + dr, c + dc
                while rr < h and cc < w:
                    j = rr * w + cc
                    if self.grid[j]:
                        e = len(self.edges)
                        self.edges.append((k, self.at[j], horiz, cells))
                        self.inc[k].append(e)
                        self.inc[self.at[j]].append(e)
                        break
                    cells.append(j)
                    rr += dr
                    cc += dc
        # 交差する辺（横の辺と縦の辺が同じマスを通る）
        by_cell = {}
        for e, (_, _, horiz, cells) in enumerate(self.edges):
            for j in cells:
                by_cell.setdefault(j, []).append(e)
        self.cross = [[] for _ in self.edges]
        for lst in by_cell.values():
            for e in lst:
                for f in lst:
                    if e != f and f not in self.cross[e]:
                        self.cross[e].append(f)
        # 辺の両端から、相手の島
        self.ends = [(a, b) for a, b, _, _ in self.edges]

    def other(self, e, k):
        a, b = self.ends[e]
        return b if a == k else a

    def blocked(self, br, e):
        """辺 e にかけようとすると、ほかの橋と交差するか。"""
        for f in self.cross[e]:
            if br[f]:
                return True
        return False


def parse(line):
    """stages.txt の 1 行から Puzzle を作る（答えつき）。"""
    w = int(line[0:2])
    h = int(line[2:4])
    n = w * h
    grid = [0 if ch == "." else int(ch) for ch in line[4 : 4 + n]]
    p = Puzzle(w, h, grid)
    s = line[4 + n : 4 + n + len(p.edges)]
    p.ans = [int(ch) for ch in s]
    return p


def dump(p, ans):
    s = "%02d%02d" % (p.w, p.h)
    s += "".join("." if x == 0 else str(x) for x in p.grid)
    s += "".join(str(x) for x in ans)
    if len(s) > LINE_LEN - 1:
        raise ValueError("ステージが長すぎる")
    return s + " " * (LINE_LEN - 1 - len(s))


def degrees(p, br):
    d = [0] * len(p.isl)
    for e, (a, b) in enumerate(p.ends):
        d[a] += br[e]
        d[b] += br[e]
    return d


def connected(p, br):
    """橋で全部の島がつながっているか。"""
    n = len(p.isl)
    if n == 0:
        return True
    seen = [False] * n
    seen[0] = True
    todo = [0]
    cnt = 1
    while todo:
        k = todo.pop()
        for e in p.inc[k]:
            if br[e]:
                j = p.other(e, k)
                if not seen[j]:
                    seen[j] = True
                    cnt += 1
                    todo.append(j)
    return cnt == n


def violations(p, br):
    """本数が多すぎる島の集合と、その説明（1 つ）。無ければ (set(), None)。"""
    d = degrees(p, br)
    bad = set(k for k in range(len(p.isl)) if d[k] > p.num[k])
    if bad:
        return bad, "島の数字より橋が多い島があります"
    return bad, None


def solved(p, br):
    d = degrees(p, br)
    for k in range(len(p.isl)):
        if d[k] != p.num[k]:
            return False
    return connected(p, br)


def status(p, br):
    """("ok" | "bad" | "split" | "", 説明)。split は数字は全部合っているがつながっていない。"""
    bad, msg = violations(p, br)
    if bad:
        return "bad", msg
    d = degrees(p, br)
    for k in range(len(p.isl)):
        if d[k] != p.num[k]:
            return "", None
    if connected(p, br):
        return "ok", None
    return "split", "数字は合っていますが、島がひとつながりになっていません"


# ---------------------------------------------------------------- 1 手ずつ解く
#
# step() は、今の橋から確実に決まる橋を 1 つ見つけ、(辺, 本数, 島, 理由, 難しさ) を返す。
# 見つからなければ None。盤面に間違いがあると、間違った手を返すことがある
# （ヒントでは先に答えと比べて、間違いを知らせる）。
#
# 考え方: 島ごとに、それぞれの向きにあと何本までかけられるか（上限）を出す。
# ほかの向きに上限まで全部かけても数字に届かないなら、その足りない分はこの向きに要る。
# 上限は、交差する橋・相手の島の残り・2 本まで、のほかに
#   「1 と 1 をつなぐと、その 2 つだけで閉じてしまう」「2 と 2 を 2 本でつなぐと閉じてしまう」
#   「つなぐと、ほかに橋をかけられなくなった島のかたまりができて閉じてしまう」
# も考える（島が全部つながらなくなるので）。


def _limits(p, br, d, k, deep):
    """島 k の辺ごとの上限本数と、つながりの決まりで減らしたか。"""
    n = len(p.isl)
    out = []
    iso = False
    rem_k = p.num[k] - d[k]
    for e in p.inc[k]:
        cur = br[e]
        j = p.other(e, k)
        if cur == 0 and p.blocked(br, e):
            out.append((e, 0))
            continue
        m = cur + min(rem_k, p.num[j] - d[j])
        if m > 2:
            m = 2
        if n > 2:
            if p.num[k] == 1 and p.num[j] == 1 and m > 0:
                m = 0
                iso = True
            elif p.num[k] == 2 and p.num[j] == 2 and m > 1:
                m = 1
                iso = True
            elif deep and m > cur:
                # 1 本足すと閉じたかたまりになるなら、足せない
                br[e] += 1
                d[k] += 1
                d[j] += 1
                closed = _closed_part(p, br, d, k)
                br[e] -= 1
                d[k] -= 1
                d[j] -= 1
                if closed:
                    m = cur
                    iso = True
        out.append((e, m))
    return out, iso


def _closed_part(p, br, d, k):
    """島 k を含む、橋でつながったかたまりが、全部の数字を満たして閉じていて、全体ではないか。"""
    n = len(p.isl)
    seen = {k}
    todo = [k]
    while todo:
        x = todo.pop()
        if d[x] != p.num[x]:
            return False
        for e in p.inc[x]:
            if br[e]:
                y = p.other(e, x)
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
    return len(seen) < n


def _try(p, br, d, deep):
    for k in range(len(p.isl)):
        rem = p.num[k] - d[k]
        if rem <= 0:
            continue
        lim, iso = _limits(p, br, d, k, deep)
        total = 0
        for e, m in lim:
            total += m
        for e, m in lim:
            need = p.num[k] - (total - m)
            if need > br[e]:
                if total == p.num[k]:
                    why = "この島（%d）は、かけられる橋を全部かけてちょうど%d本" % (p.num[k], p.num[k])
                else:
                    why = "この島（%d）は、ほかの向きだけでは足りないので、この向きにも橋が要る" % p.num[k]
                if iso:
                    why += "（島が孤立しないように考えると）"
                level = 1
                if total != p.num[k]:
                    level = 2
                if iso:
                    level = 3 if deep else 2
                return e, br[e] + 1, k, why, level
    return None


def step(p, br):
    d = degrees(p, br)
    r = _try(p, br, d, False)
    if r:
        return r
    return _try(p, br, d, True)


def solve(p, br=None):
    """step を繰り返して解く。(橋, 難しさの合計, いちばん難しい手) を返す。解ききれなければ途中まで。"""
    br = list(br) if br else [0] * len(p.edges)
    score = 0
    top = 0
    while True:
        r = step(p, br)
        if not r:
            break
        e, v, _, _, level = r
        br[e] = v
        score += level
        if level > top:
            top = level
        if violations(p, br)[0]:
            break
    return br, score, top
