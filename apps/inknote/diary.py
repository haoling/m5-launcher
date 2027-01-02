# 日記の紙（バイブルサイズのリフィル）と、日ごとのまとまり。決まりは haoling/ink-web の docs/diary.md、答え合わせは
# test/diary-cases.json。PC の web/diary.js と同じ計算にする（片方を変えたら、もう片方も合わせる）。画面のことは main.py。
#
# 日 = 日付の行から、次の日付のすぐ上まで。どの日のものかは、真ん中の高さで決まる（覚えない）ので、書いた線も貼った写真も、
# 何もしなくてもその日のものになる。行を増やす・移すは、日をまるごと 1 行（6.5 mm）単位でずらすこと。
#
# ここでは、日を {"d": "2027-01-02", "r": 始まりの行（0〜23）, "c": 中身が届いている行の数} 、ページを日の並び（上から順）、
# 文書をページの並び（日記でないページは None）で表し、中の r と、日のいるページを書き換える。

MM = 72 / 25.4
W, H = 95 * MM, 170 * MM  # 紙（ポイント）
TOP, ROW, ROWS = 5.7 * MM, 6.5 * MM, 24  # 上の太い線、行の高さ、行の数
LEFT, RIGHT = 5 * MM, 86 * MM  # 罫線の端
COL = 15.5 * MM  # 日付の欄の右端
CX = 10 * MM  # 日付の真ん中
SPAN = 6  # 足した日の行の数
LEAST = 2  # 1 日の行の数の下限（日付と曜日）
ROOM = 3  # 下にこれだけ行が残っていなければ、次の日は次のページに
SLACK = 0.35  # 下の行へこれだけ（行の高さに対して）はみ出しても、届いたことにしない
RED, INK = "#e5243f", "#222222"
WEEK = "月火水木金土日"


# ---------------------------------------------------------------- 日付と休日


def to_n(d):
    """"2027-01-02" → 1 年 1 月 1 日を 1 とする通し番号"""
    y, m, dd = [int(v) for v in d.split("-")]
    return _n(y, m, dd)


def _n(y, m, d):
    if m < 3:
        y, m = y - 1, m + 12
    return 365 * y + y // 4 - y // 100 + y // 400 + (153 * m - 457) // 5 + d - 306


def ymd(n):
    y = (n * 400) // 146097 + 1
    while _n(y, 1, 1) > n:
        y -= 1
    m = 12
    while _n(y, m, 1) > n:
        m -= 1
    return y, m, n - _n(y, m, 1) + 1


def to_d(n):
    return "%04d-%02d-%02d" % ymd(n)


def weekday(n):
    """月 = 0 … 日 = 6"""
    return (n - 1) % 7


def _base(n):
    """法律が名前を付けた祝日か（振替休日と、はさまれた日は holiday で）。2007 年から"""
    y, m, d = ymd(n)
    if y == 2019 and (m, d) in ((5, 1), (10, 22)):
        return True
    if y == 2020 and m in (7, 8, 10):
        return (m, d) in ((7, 23), (7, 24), (8, 10))
    if y == 2021 and m in (7, 8, 10):
        return (m, d) in ((7, 22), (7, 23), (8, 8))
    if (m, d) in ((1, 1), (2, 11), (4, 29), (5, 3), (5, 4), (5, 5), (11, 3), (11, 23)):
        return True
    if (m, d) == (8, 11):
        return y >= 2016
    if (m, d) == (2, 23):
        return y >= 2020
    if (m, d) == (12, 23):
        return y <= 2018
    if weekday(n) == 0 and (m, (d + 6) // 7) in ((1, 2), (7, 3), (9, 3), (10, 2)):
        return True
    if m == 3 or m == 9:
        return d == int((20.8431 if m == 3 else 23.2488) + 0.242194 * (y - 1980)) - (y - 1980) // 4
    return False


def holiday(n):
    if _base(n) or _base(n - 1) and _base(n + 1):
        return True
    while _base(n - 1):  # 日曜の祝日の後の、初めての祝日でない日
        n -= 1
        if weekday(n) == 6:
            return True
    return False


def red(n):
    return weekday(n) > 4 or holiday(n)


def label(d):
    """1月2日（土）"""
    n = to_n(d)
    return "%d月%d日（%s）" % (ymd(n)[1:] + (WEEK[weekday(n)],))


def texts(d, r):
    """日 d を r 行目に置くときの文字 [(ink:id, 文字, 左端 x, 字の足 y, 大きさ, 色)]（ポイント）"""
    n = to_n(d)
    _y, m, dd = ymd(n)
    c = RED if red(n) else INK
    s, y = "%d/%d" % (m, dd), TOP + ROW * r
    return [("day:" + d, s, CX - 3.8 * MM * (0.63 * (len(s) - 1) + 0.49) / 2, y + 4.8 * MM, 3.8 * MM, c),
            ("week:" + d, WEEK[weekday(n)], CX - 1.6 * MM, y + 11.1 * MM, 3.2 * MM, c)]


def year_text(d):
    return ("year", d[:4], LEFT + MM, TOP - 1.3 * MM, 3.9 * MM, INK)


def lines():
    """紙の模様。(細い横線の y の並び, 太い横線の y の並び, 目盛りの x の並び, 目盛りの長さ（上は下へ、下は上へ）)"""
    bot = TOP + ROW * ROWS
    return [TOP + ROW * i for i in range(1, ROWS)], [TOP, bot], [LEFT + (RIGHT - LEFT) * k / 5 for k in range(6)], MM


# ---------------------------------------------------------------- 日のまとまり


def row_of(y):
    """日付の文字の上端 y（ポイント）の行"""
    return max(0, min(ROWS - 1, int((y - TOP) / ROW + 0.4)))


def owner(rows, y0, y1):
    """縦に y0〜y1 のものは、何番目の日のものか。rows は日の始まりの行の並び。いちばん上の日より上なら -1"""
    u = ((y0 + y1) / 2 - TOP) / ROW
    k = -1
    for i, r in enumerate(rows):
        if r <= u:
            k = i
    return k


def reach(r, y1):
    """r 行目から始まる日の、下の端が y1 のものが届いている行の数"""
    v = (y1 - TOP) / ROW - r - SLACK
    k = int(v)
    return max(0, min(ROWS - r, k + (v > k)))


def used(day):
    return max(LEAST, day["c"])


def span(pg, k):
    """日 k の行の数。ページの最後の日は、下に空きがあっても、使っている分か SPAN の大きい方"""
    if k + 1 < len(pg):
        return pg[k + 1]["r"] - pg[k]["r"]
    return max(used(pg[k]), min(ROWS - pg[k]["r"], SPAN))


def _shift(days, n):
    for d in days:
        d["r"] += n


def _fix(pages, i):
    """ページ i に入りきらない日から後ろを、次のページへ"""
    for k, d in enumerate(pages[i]):
        if d["r"] + used(d) > ROWS:
            return push(pages, i, k)


def push(pages, i, k):
    """ページ i の日 k から後ろを、次のページの始めへ移す。次が日記のページでなければ、間に新しいページを足す"""
    pg = pages[i]
    go = pg[k:]
    total = go[-1]["r"] - go[0]["r"] + span(pg, len(pg) - 1)
    _shift(go, -go[0]["r"])
    if i + 1 >= len(pages) or pages[i + 1] is None:
        pages.insert(i + 1, [])
    rest = pages[i + 1]
    if rest and rest[0]["r"] < total:
        _shift(rest, total - rest[0]["r"])
    pages[i] = pg[:k]
    pages[i + 1] = go + rest
    _fix(pages, i + 1)


def can_pull(pages, i):
    """ページ i の最初の日が、前のページの終わりに入るか"""
    if i < 1 or not pages[i] or pages[i - 1] is None:
        return False
    q = pages[i - 1]
    return (q[-1]["r"] + used(q[-1]) if q else 0) + used(pages[i][0]) <= ROWS


def pull(pages, i):
    """ページ i の最初の日を、前のページの終わりへ。残りは上へ詰める"""
    q, pg = pages[i - 1], pages[i]
    d, rest = pg[0], pg[1:]
    if rest:
        _shift(rest, d["r"] - rest[0]["r"])
    # 前の最後の日の行は、入るかぎり SPAN まで残す
    d["r"] = max(q[-1]["r"] + used(q[-1]), min(q[-1]["r"] + span(q, len(q) - 1), ROWS - used(d))) if q else 0
    pages[i - 1] = q + [d]
    pages[i] = rest


def can_less(pg, k):
    return k + 1 < len(pg) and span(pg, k) > used(pg[k])


def more(pages, i, k):
    """日 k を 1 行増やす（後ろの日が 1 行ずつ下がり、入らなければ次のページへ）"""
    _shift(pages[i][k + 1:], 1)
    _fix(pages, i)


def less(pages, i, k):
    _shift(pages[i][k + 1:], -1)


def grow(pages, i):
    """中身（写真）が次の日に掛かっていたら、後ろの日を下げる。c を書き換えてから呼ぶ"""
    pg = pages[i]
    for k in range(len(pg) - 1):
        over = pg[k]["r"] + used(pg[k]) - pg[k + 1]["r"]
        if over > 0:
            _shift(pg[k + 1:], over)
    _fix(pages, i)


def drop(pages, i, k):
    """日 k を無くす。後ろの日は上へ詰める"""
    pg = pages[i]
    if k + 1 < len(pg):
        _shift(pg[k + 1:], -span(pg, k))
    pages[i] = pg[:k] + pg[k + 1:]


def add(pages, i, d, fresh=False):
    """ページ i の最後の日の後ろに、日 d を足す。下に空きが無いか fresh なら、すぐ後ろに新しいページを足す。足したページの番号を返す"""
    pg = pages[i]
    r = pg[-1]["r"] + max(SPAN, used(pg[-1])) if pg else 0
    if pg and (fresh or r + ROOM > ROWS):
        i, r = i + 1, 0
        pages.insert(i, [])
    pages[i] = pages[i] + [{"d": d, "r": r, "c": 0}]
    return i
