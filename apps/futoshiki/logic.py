# 不等号パズル: 決まりと、理由つきで 1 手ずつ解くソルバー
#
# 端末（MicroPython）とステージを作るツール（tools/make_futoshiki_stages.py）の両方で使う。
#
# 盤面は n x n（4〜7）。マスの番号は i = 行 * n + 列。
#   board[i]: 0 = 空き、1〜n = 数
#   h[i]: マス i と右隣（i + 1）の間の記号。0 = なし、1 = 「<」（左が小さい）、2 = 「>」（左が大きい）
#   v[i]: マス i と下隣（i + n）の間の記号。0 = なし、1 = 「∧」（上が小さい）、2 = 「∨」（上が大きい）
#
# 決まり:
#   - 各行・各列に 1〜n を 1 つずつ入れる
#   - 不等号の開いている側（大きい側）のマスに、大きい数を入れる
#
# ステージの 1 行（stages.txt）は 7x7 の大きさに合わせた次の 183 文字（と改行）。n が小さいときは余りを「.」で埋める:
#   大きさ 1 文字（4〜7）
#   + 最初から見せる数 49 文字（n*n 文字を使う。. / 1〜n）
#   + 横の記号 42 文字（行ごとに n-1 個を n 行。. / < / >）
#   + 縦の記号 42 文字（上から n-1 段、各 n 個。. / ^（上が小さい）/ v（上が大きい））
#   + 答え 49 文字（n*n 文字を使う）

MAX_N = 7
LINE_LEN = 184  # 改行を含む 1 ステージの長さ
_G = 1  # 最初から見せる数の位置
_H = _G + 49
_V = _H + 42
_A = _V + 42

LT = 1  # 左（上）が小さい
GT = 2  # 左（上）が大きい


def parse(line):
    """stages.txt の 1 行から (n, board, h, v, answer) を作る。"""
    n = int(line[0])
    cells = n * n
    board = [0] * cells
    h = [0] * cells
    v = [0] * cells
    ans = [0] * cells
    for i in range(cells):
        ch = line[_G + i]
        board[i] = 0 if ch == "." else int(ch)
        ans[i] = int(line[_A + i])
    for r in range(n):
        for c in range(n - 1):
            ch = line[_H + r * (n - 1) + c]
            h[r * n + c] = LT if ch == "<" else (GT if ch == ">" else 0)
    for r in range(n - 1):
        for c in range(n):
            ch = line[_V + r * n + c]
            v[r * n + c] = LT if ch == "^" else (GT if ch == "v" else 0)
    return n, board, h, v, ans


def dump(n, board, h, v, ans):
    """parse の逆。改行は含まない（ツール用。MicroPython には str.ljust が無い）。"""
    cells = n * n
    s = str(n)
    s += "".join("." if x == 0 else str(x) for x in board).ljust(49, ".")
    hs = ""
    for r in range(n):
        for c in range(n - 1):
            hs += ".<>"[h[r * n + c]]
    s += hs.ljust(42, ".")
    vs = ""
    for r in range(n - 1):
        for c in range(n):
            vs += ".^v"[v[r * n + c]]
    s += vs.ljust(42, ".")
    s += "".join(str(ans[i]) for i in range(cells)).ljust(49, ".")
    return s


def rels(n, h, v):
    """不等号の一覧。(小さい方のマス, 大きい方のマス) の組。"""
    out = []
    for i in range(n * n):
        if h[i]:
            out.append((i, i + 1) if h[i] == LT else (i + 1, i))
        if v[i]:
            out.append((i, i + n) if v[i] == LT else (i + n, i))
    return out


def lines(n):
    """行・列（マスの番号の並び）。前の n 個が行、後ろの n 個が列。"""
    rows = [[r * n + c for c in range(n)] for r in range(n)]
    cols = [[r * n + c for r in range(n)] for c in range(n)]
    return rows + cols


def line_name(n, k):
    if k < n:
        return "上から%d行目" % (k + 1)
    return "左から%d列目" % (k - n + 1)


# ---------------------------------------------------------------- 違反


def violations(n, board, h, v):
    """決まりに反しているマスの集合と、その説明（1 つ）を返す。無ければ (set(), None)。"""
    bad = set()
    msg = None
    for k, line in enumerate(lines(n)):
        seen = {}
        for i in line:
            x = board[i]
            if not x:
                continue
            if x in seen:
                bad.add(i)
                bad.add(seen[x])
                msg = msg or ("同じ行に同じ数があります" if k < n else "同じ列に同じ数があります")
            else:
                seen[x] = i
    for a, b in rels(n, h, v):
        if board[a] and board[b] and board[a] >= board[b]:
            bad.add(a)
            bad.add(b)
            msg = msg or "不等号の向きに合っていません"
    return bad, msg


def solved(board, ans):
    for i in range(len(ans)):
        if board[i] != ans[i]:
            return False
    return True


# ---------------------------------------------------------------- 1 手ずつ解く
#
# 候補は数ごとのビット（1 なら bit 0、n なら bit n-1）で持つ。
# step() は、今の盤面から確実に決まるマスを 1 つ見つけ、(マス, 数, 理由, 難しさ) を返す。
#   難しさ 1: 行・列に出ている数だけで決まる
#   難しさ 2: 不等号も考えて決まる（不等号の向こうのマスに入れられる数から、入れられない数を除く）
#   難しさ 3: 数の組も考えて決まる（2 つのマスに入るのが同じ 2 つの数なら、その行の他のマスには入らない、など）
# 見つからなければ None。盤面に間違いがあると、間違った手を返すことがある
# （ヒントでは先に答えと比べて、間違いを知らせる）。


def _bits(m):
    k = 0
    while m:
        m &= m - 1
        k += 1
    return k


def _low(m):
    """いちばん小さい数（m が 0 なら 0）。"""
    v = 1
    while m:
        if m & 1:
            return v
        m >>= 1
        v += 1
    return 0


def _high(m):
    v = 0
    while m:
        m >>= 1
        v += 1
    return v


def _value(m):
    """ビットが 1 つだけのときの数。"""
    return _high(m)


def _cands_lines(n, board, lns):
    full = (1 << n) - 1
    cands = []
    for i in range(n * n):
        cands.append((1 << (board[i] - 1)) if board[i] else full)
    for line in lns:
        used = 0
        for i in line:
            if board[i]:
                used |= 1 << (board[i] - 1)
        for i in line:
            if not board[i]:
                cands[i] &= ~used
    return cands


def _ineq(cands, rs):
    """不等号で候補を絞る（変わらなくなるまで）。変わったら True。"""
    changed = False
    again = True
    while again:
        again = False
        for a, b in rs:
            hb = _high(cands[b])
            la = _low(cands[a])
            na = cands[a] & ((1 << (hb - 1)) - 1 if hb else 0)  # b の最大より小さい数だけ
            nb = cands[b] & ~((1 << la) - 1) if la else 0  # a の最小より大きい数だけ
            if na != cands[a] or nb != cands[b]:
                cands[a] = na
                cands[b] = nb
                again = True
                changed = True
    return changed


def _subsets(n, board, cands, lns):
    """数の組で候補を絞る。k 個のマスに入る数を合わせて k 個なら、その行・列の他のマスから除く。変わったら True。"""
    changed = False
    for line in lns:
        free = [i for i in line if not board[i]]
        m = len(free)
        if m < 3:
            continue
        # 空きマスの組を全部試す（7 マスでも 2^7 通り）
        for sel in range(1, (1 << m) - 1):
            k = _bits(sel)
            if k < 2:  # 1 マスだけの組は「候補が 1 つ」で拾う
                continue
            union = 0
            for j in range(m):
                if sel >> j & 1:
                    union |= cands[free[j]]
            if _bits(union) != k:
                continue
            for j in range(m):
                if not (sel >> j & 1):
                    i = free[j]
                    if cands[i] & union:
                        cands[i] &= ~union
                        changed = True
    return changed


def _single(n, board, cands, lns):
    """候補が 1 つのマス、行・列で 1 か所にしか入らない数を探す。(マス, 数, 行・列の番号か -1)。"""
    for i in range(n * n):
        if not board[i] and cands[i] and not (cands[i] & (cands[i] - 1)):
            return i, _value(cands[i]), -1
    for k, line in enumerate(lns):
        for x in range(1, n + 1):
            bit = 1 << (x - 1)
            at = -1
            cnt = 0
            placed = False
            for i in line:
                if board[i] == x:
                    placed = True
                    break
                if not board[i] and cands[i] & bit:
                    cnt += 1
                    at = i
            if not placed and cnt == 1:
                return at, x, k
    return None


_WHY = {
    1: ("縦と横にある数を除くと、ここには %d しか入らない", "%sで %d が入るのはここだけ（縦横にある数から）"),
    2: ("不等号から考えると、ここには %d しか入らない", "不等号から考えると、%sで %d が入るのはここだけ"),
    3: ("入る数の組も考えると、ここには %d しか入らない", "入る数の組も考えると、%sで %d が入るのはここだけ"),
}


def _why(n, level, x, k):
    a, b = _WHY[level]
    if k < 0:
        return a % x
    return b % (line_name(n, k), x)


def step(n, board, h, v, max_level=3):
    lns = lines(n)
    cands = _cands_lines(n, board, lns)
    r = _single(n, board, cands, lns)
    if r:
        return r[0], r[1], _why(n, 1, r[1], r[2]), 1
    if max_level < 2:
        return None
    rs = rels(n, h, v)
    _ineq(cands, rs)
    r = _single(n, board, cands, lns)
    if r:
        return r[0], r[1], _why(n, 2, r[1], r[2]), 2
    if max_level < 3:
        return None
    while True:
        changed = _subsets(n, board, cands, lns)
        changed = _ineq(cands, rs) or changed
        r = _single(n, board, cands, lns)
        if r:
            return r[0], r[1], _why(n, 3, r[1], r[2]), 3
        if not changed:
            return None


def solve(n, board, h, v, max_level=3):
    """step を繰り返して解く。(盤面, 難しさごとの手の数 [_, 1, 2, 3]) を返す。解ききれなければ盤面に 0 が残る。"""
    b = list(board)
    used = [0, 0, 0, 0]
    while 0 in b:
        r = step(n, b, h, v, max_level)
        if not r:
            break
        i, x, _, level = r
        b[i] = x
        used[level] += 1
        if violations(n, b, h, v)[0]:
            break
    return b, used
