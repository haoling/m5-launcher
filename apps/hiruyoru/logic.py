# ひるよる: パズルの決まりと、理由つきで 1 手ずつ解くソルバー
#
# 端末（MicroPython）とステージを作るツール（tools/make_hiruyoru_stages.py）の両方で使う。
#
# 盤面は 6x6。マスの番号は i = 行 * 6 + 列。
#   board[i]: 0 = 空き、1 = 駒 A（既定は太陽）、2 = 駒 B（既定は月）
#   h[i]: マス i と右隣（i + 1）の間の記号。0 = なし、1 = 「=」（同じ）、2 = 「×」（反対）
#   v[i]: マス i と下隣（i + 6）の間の記号。同上
#
# 決まり:
#   - 縦にも横にも、同じ駒を 3 つ以上並べない
#   - 各行・各列に A と B を 3 つずつ
#   - 「=」でつながったマスは同じ駒、「×」でつながったマスは反対の駒
#
# ステージの 1 行（stages.txt）は次の 132 文字（と改行）:
#   盤面 36 文字（. / 1 / 2）+ 横の記号 30 文字（行ごとに 5 つ。. / = / x）
#   + 縦の記号 30 文字（上から 5 段、各 6 つ）+ 答え 36 文字（1 / 2）

N = 6
HALF = N // 2
CELLS = N * N
LINE_LEN = 133  # 改行を含む 1 ステージの長さ

SAME = 1
DIFF = 2

# 行・列（マスの番号の並び）
ROWS = [[r * N + c for c in range(N)] for r in range(N)]
COLS = [[r * N + c for r in range(N)] for c in range(N)]
LINES = ROWS + COLS


def line_name(k):
    """LINES[k] の名前（「上から 2 行目」など）。"""
    if k < N:
        return "上から%d行目" % (k + 1)
    return "左から%d列目" % (k - N + 1)


def _patterns():
    """1 行に入れられる並び（A・B 3 つずつで 3 連続なし）。6 マスなら 14 通り。"""
    out = []
    for bits in range(1 << N):
        p = [1 + ((bits >> k) & 1) for k in range(N)]
        if p.count(1) != HALF:
            continue
        ok = True
        for k in range(N - 2):
            if p[k] == p[k + 1] == p[k + 2]:
                ok = False
                break
        if ok:
            out.append(p)
    return out


PATTERNS = _patterns()


def parse(line):
    """stages.txt の 1 行から (board, h, v, answer) を作る。"""
    board = [0] * CELLS
    h = [0] * CELLS
    v = [0] * CELLS
    ans = [0] * CELLS
    sym = {".": 0, "=": SAME, "x": DIFF}
    for i in range(CELLS):
        ch = line[i]
        board[i] = 0 if ch == "." else int(ch)
        ans[i] = int(line[96 + i])
    for r in range(N):
        for c in range(N - 1):
            h[r * N + c] = sym[line[36 + r * (N - 1) + c]]
    for r in range(N - 1):
        for c in range(N):
            v[r * N + c] = sym[line[66 + r * N + c]]
    return board, h, v, ans


def dump(board, h, v, ans):
    """parse の逆。改行は含まない。"""
    sym = ".=x"
    s = "".join("." if x == 0 else str(x) for x in board)
    for r in range(N):
        for c in range(N - 1):
            s += sym[h[r * N + c]]
    for r in range(N - 1):
        for c in range(N):
            s += sym[v[r * N + c]]
    s += "".join(str(x) for x in ans)
    return s


def links(h, v):
    """記号でつながったマスの組 (a, b, 種類) の一覧。"""
    out = []
    for i in range(CELLS):
        if h[i]:
            out.append((i, i + 1, h[i]))
        if v[i]:
            out.append((i, i + N, v[i]))
    return out


def _line_links(line, h, v):
    """行・列の中の記号を (位置, 位置 + 1, 種類) で返す。"""
    out = []
    horiz = line[1] - line[0] == 1
    for k in range(N - 1):
        rel = (h if horiz else v)[line[k]]
        if rel:
            out.append((k, k + 1, rel))
    return out


# ---------------------------------------------------------------- 違反

def violations(board, h, v):
    """決まりに反しているマスの集合と、その説明（1 つ）を返す。無ければ (set(), None)。"""
    bad = set()
    msg = None
    for line in LINES:
        vals = [board[i] for i in line]
        for k in range(N - 2):
            if vals[k] and vals[k] == vals[k + 1] == vals[k + 2]:
                bad.update(line[k : k + 3])
                msg = msg or "同じ駒が3つ並んでいます"
        for p in (1, 2):
            if vals.count(p) > HALF:
                bad.update(i for i in line if board[i] == p)
                msg = msg or "1列に同じ駒は3つまでです"
    for a, b, rel in links(h, v):
        if board[a] and board[b]:
            if (rel == SAME) != (board[a] == board[b]):
                bad.add(a)
                bad.add(b)
                msg = msg or ("「=」の両側は同じ駒にします" if rel == SAME else "「×」の両側は反対の駒にします")
    return bad, msg


def solved(board, ans):
    for i in range(CELLS):
        if board[i] != ans[i]:
            return False
    return True


# ---------------------------------------------------------------- 1 手ずつ解く
#
# step() は、今の盤面から確実に決まるマスを 1 つ以上見つけ、({マス: 駒}, 理由, 難しさ) を返す。
# 難しさ 1 は見てすぐ分かる手、2 は行・列の入り方を全部考えて分かる手。
# 見つからなければ None。盤面に間違いがあると、間違った手を返すことがある
# （ヒントでは先に答えと比べて、間違いを知らせる）。


def _other(p):
    return 3 - p


def _step1(board, h, v):
    # 記号の片側が決まっている
    for a, b, rel in links(h, v):
        for x, y in ((a, b), (b, a)):
            if board[x] and not board[y]:
                p = board[x] if rel == SAME else _other(board[x])
                why = "「=」でつながったマスは同じ駒" if rel == SAME else "「×」でつながったマスは反対の駒"
                return {y: p}, why
    for line in LINES:
        vals = [board[i] for i in line]
        for k in range(N - 1):
            # 2 つ並んでいたら、その両端は反対
            if vals[k] and vals[k] == vals[k + 1]:
                for j in (k - 1, k + 2):
                    if 0 <= j < N and not vals[j]:
                        return {line[j]: _other(vals[k])}, "同じ駒が2つ並んだら、その隣は反対の駒"
        for k in range(N - 2):
            # 1 つあけて挟まれていたら、間は反対
            if vals[k] and vals[k] == vals[k + 2] and not vals[k + 1]:
                return {line[k + 1]: _other(vals[k])}, "同じ駒に挟まれたマスは反対の駒"
    for line in LINES:
        vals = [board[i] for i in line]
        if 0 not in vals:
            continue
        for p in (1, 2):
            if vals.count(p) == HALF:
                return {i: _other(p) for i in line if not board[i]}, "1列に同じ駒は3つまで（残りは反対の駒）"
    return None


def _step2(board, h, v):
    # 行・列に入る並びを全部考え、どれでも同じになるマスを決める
    for k, line in enumerate(LINES):
        vals = [board[i] for i in line]
        if 0 not in vals:
            continue
        inner = _line_links(line, h, v)
        fits = []
        for p in PATTERNS:
            ok = True
            for j in range(N):
                if vals[j] and vals[j] != p[j]:
                    ok = False
                    break
            if ok:
                for a, b, rel in inner:
                    if (rel == SAME) != (p[a] == p[b]):
                        ok = False
                        break
            if ok:
                fits.append(p)
        if not fits:
            continue
        found = {}
        for j in range(N):
            if vals[j]:
                continue
            x = fits[0][j]
            for p in fits:
                if p[j] != x:
                    x = 0
                    break
            if x:
                found[line[j]] = x
        if found:
            return found, "%sに入れられる並びを考えると決まる" % line_name(k)
    return None


def step(board, h, v, max_level=2):
    r = _step1(board, h, v)
    if r:
        return r[0], r[1], 1
    if max_level >= 2:
        r = _step2(board, h, v)
        if r:
            return r[0], r[1], 2
    return None


def solve(board, h, v, max_level=2):
    """step を繰り返して解く。(盤面, 難しさ 2 の手の数) を返す。解ききれなければ盤面に 0 が残る。"""
    b = list(board)
    hard = 0
    while 0 in b:
        r = step(b, h, v, max_level)
        if not r:
            break
        cells, _, level = r
        for i in cells:
            b[i] = cells[i]
        if level >= 2:
            hard += 1
        if violations(b, h, v)[0]:
            break
    return b, hard
