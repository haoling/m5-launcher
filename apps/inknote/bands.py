# 段（見出しから次の見出しまでのまとまり）と、数で決める紙。決まりは haoling/ink-web の docs/bands.md、答え合わせは
# test/bands-cases.json。PC の web/bands.js と同じ計算にする（片方を変えたら、もう片方も合わせる）。画面のことは main.py。
#
# 段 = 見出しの行から、次の見出しのすぐ上まで。どの段のものかは、真ん中の高さで決まる（覚えない）ので、書いた線も貼った写真も、
# 何もしなくてもその段のものになる。段をずらすのは、紙の行の高さの整数倍だけ。段はページをまたがない。
#
# ここでは、段を {"r": 始まりの行, "c": 中身が届いている行の数, "min": 行の数の下限, "add": 足したときの行の数, "into": "top"|"bottom"}、
# ページを段の並び（上から順）、文書をページの並び（同じ紙でないページは None）で表し、中の r と、段のいるページを書き換える。
# n は、紙の行の数。入りきらないときは何も変えずに返す（押し出しは続けない。どうするかは人が決める）。

MM = 72 / 25.4
SLACK = 0.35  # 下の行へこれだけ（行の高さに対して）はみ出しても、届いたことにしない


class Paper:
    """紙「ruled:上,行の高さ,行の数,左,右,枠」（mm）。枠が 1 なら、上下に太い線と目盛り。中の値はポイント"""

    def __init__(self, kind):
        a = [float(v) for v in kind[6:].split(",")]
        if kind[:6] != "ruled:" or len(a) != 6 or not (a[0] >= 0 and 3 <= a[1] <= 100 and 1 <= a[2] <= 200 and 0 <= a[3] < a[4]):
            raise ValueError("paper")
        self.top, self.row, self.n, self.left, self.right, self.frame = a[0] * MM, a[1] * MM, int(a[2]), a[3] * MM, a[4] * MM, a[5] == 1

    def lines(self):
        """(細い横線の y の並び, 太い横線の y の並び, 目盛りの x の並び)。目盛りの長さは 1 mm で、上の線からは下へ、下の線からは上へ"""
        ys = [self.top + self.row * i for i in range(self.n + 1)]
        if not self.frame:
            return ys, [], []
        return ys[1:-1], [ys[0], ys[-1]], [self.left + (self.right - self.left) * k / 5 for k in range(6)]

    def row_of(self, y):
        """見出しの四角の上端 y の行"""
        return max(0, min(self.n - 1, int((y - self.top) / self.row + 0.4)))

    def owner(self, rows, y0, y1):
        """縦に y0〜y1 のものは、何番目の段のものか。rows は段の始まりの行の並び。いちばん上の段より上なら -1"""
        u = ((y0 + y1) / 2 - self.top) / self.row
        k = -1
        for i, r in enumerate(rows):
            if r <= u:
                k = i
        return k

    def reach(self, r, y1):
        """r 行目から始まる段の、下の端が y1 のものが届いている行の数"""
        v = (y1 - self.top) / self.row - r - SLACK
        k = int(v)
        return max(0, min(self.n - r, k + (v > k)))


def paper(kind):
    """紙の種類の文字列から Paper。数で決める紙でなければ None"""
    try:
        return Paper(kind) if kind and kind[:6] == "ruled:" else None
    except ValueError:
        return None


def used(b):
    return max(b["min"], b["c"])


def end(pg):
    """ページの最後の段が使っている所の、すぐ下の行"""
    return pg[-1]["r"] + used(pg[-1]) if pg else 0


def span(pg, k, n):
    """段 k の行の数。ページの最後の段は、下に空きがあっても、使っている分か add の大きい方"""
    if k + 1 < len(pg):
        return pg[k + 1]["r"] - pg[k]["r"]
    return max(used(pg[k]), min(n - pg[k]["r"], pg[k]["add"]))


def _shift(bands, d):
    for b in bands:
        b["r"] += d


def _under(pg, b, n):
    """ページの最後の段の下に b を置く行。最後の段の行は、b が入るかぎり add まで残す"""
    return max(end(pg), min(pg[-1]["r"] + span(pg, len(pg) - 1, n), n - used(b))) if pg else 0


def _blocked(pg, k, d, n):
    """段 k から後ろを d 行下げると入らなくなる、始めの段の番号。全部入るなら -1"""
    for j in range(k, len(pg)):
        if pg[j]["r"] + d + used(pg[j]) > n:
            return j
    return -1


def more(pages, i, k, n):
    """段 k を 1 行増やす。入りきらなければ何も変えず、入らない段の番号を返す。できたら -1"""
    j = _blocked(pages[i], k + 1, 1, n)
    if j < 0:
        _shift(pages[i][k + 1:], 1)
    return j


def can_less(pg, k, n):
    return k + 1 < len(pg) and span(pg, k, n) > used(pg[k])


def less(pages, i, k):
    _shift(pages[i][k + 1:], -1)


def grow(pages, i, n):
    """中身（写真）が次の段に掛かっていたら、後ろの段を下げる。c を書き換えてから呼ぶ。返すものは more と同じ"""
    pg = pages[i]
    to = [b["r"] for b in pg]
    for k in range(len(pg) - 1):
        d = to[k] + used(pg[k]) - to[k + 1]
        if d > 0:
            for j in range(k + 1, len(pg)):
                to[j] += d
    for k, b in enumerate(pg):
        if to[k] > b["r"] and to[k] + used(b) > n:
            return k
    for k, b in enumerate(pg):
        b["r"] = to[k]
    return -1


def push(pages, i, k, n, fresh=False):
    """ページ i の段 k を、次のページへ。into が top なら、k から後ろを全部、次のページの一番上へ。bottom なら、k だけを一番下へ。
    次が同じ紙のページでないか fresh なら、間に新しいページを足す。入りきらなければ何も変えず False"""
    pg = pages[i]
    top = pg[k]["into"] != "bottom"
    go = pg[k:] if top else [pg[k]]
    rest = [] if fresh or i + 1 >= len(pages) or pages[i + 1] is None else pages[i + 1]
    new = fresh or i + 1 >= len(pages) or pages[i + 1] is None
    if top:
        last = span(pg, len(pg) - 1, n)
        size = go[-1]["r"] - go[0]["r"] + last
        d = max(0, size - rest[0]["r"]) if rest else 0
        over = end(rest) + d - n
        if over > 0:  # 移す中の最後の段の、空いている行を詰める
            if over > d or over > last - used(go[-1]):
                return False
            d -= over
        _shift(rest, d)
        _shift(go, -go[0]["r"])
        pages[i] = pg[:k]
        rest = go + rest
    else:
        if end(rest) + used(go[0]) > n:
            return False
        r = _under(rest, go[0], n)
        if k + 1 < len(pg):
            _shift(pg[k + 1:], go[0]["r"] - pg[k + 1]["r"])
        go[0]["r"] = r
        pages[i] = pg[:k] + pg[k + 1:]
        rest = rest + go
    if new:
        pages.insert(i + 1, rest)
    else:
        pages[i + 1] = rest
    return True


def can_pull(pages, i, n):
    """ページ i の最初の段が、前のページの終わりに入るか"""
    return i > 0 and bool(pages[i]) and pages[i - 1] is not None and end(pages[i - 1]) + used(pages[i][0]) <= n


def pull(pages, i, n):
    """ページ i の最初の段を、前のページの一番下へ。残りは上へ詰める"""
    q, pg = pages[i - 1], pages[i]
    b, rest = pg[0], pg[1:]
    if rest:
        _shift(rest, b["r"] - rest[0]["r"])
    b["r"] = _under(q, b, n)
    pages[i - 1] = q + [b]
    pages[i] = rest


def drop(pages, i, k, n):
    """段 k を無くす。後ろの段は上へ詰める"""
    pg = pages[i]
    if k + 1 < len(pg):
        _shift(pg[k + 1:], -span(pg, k, n))
    pages[i] = pg[:k] + pg[k + 1:]


def add(pages, i, b, n, fresh=False):
    """ページ i の最後の段の下に、段 b を足す。下の空きが add の半分（min より少なければ min）より少ないか fresh なら、すぐ後ろに新しいページを
    足す。足したページの番号を返す"""
    pg = pages[i]
    b["r"] = pg[-1]["r"] + max(pg[-1]["add"], used(pg[-1])) if pg else 0
    if pg and (fresh or b["r"] + max(b["min"], (b["add"] + 1) // 2) > n):
        i += 1
        b["r"] = 0
        pages.insert(i, [])
    pages[i] = pages[i] + [b]
    return i
