# 部品の動き（ブロックからできた Python）を動かす所。決まりは docs/form-parts.md。
# PC（ink-web、MicroPython の WebAssembly 版）と Kindle（m5-launcher の手書きノート）が、このファイルをそのまま使う。直すのは ink-web の側。
#
#   await press(code, parts, 番目, ui) → (前のページの部品の並び, 新しいページの部品の並びか None)。やめたら None
#   await added(code, parts, 段, ui, 前) → 部品の並び。段を足したとき。やめたら None（段を足さない）
#   recount(code, parts, ui)           → 部品の並び。値を直したときに、「変わるたびに」だけを動かす
#   check(code)                        → 検査だけ
#   parts = {"name","group","kind","value","at","band",…} の並び（ページの順）。band は上から何番目の段のものか（段の部品は自分の番号、段の外なら None か無し）。
#   press と added の最後の「前」は、前のページの parts（無ければ省く）。渡したものは変えない。動かせなければ Trouble を投げる
#   ui = now() → (年, 月, 日, 時, 分)、confirm(文)・number(文, 今の数)・pick(文, 選択肢の並び)・date(文, "yyyy/MM/dd") → "yyyy/MM/dd" は await できること。やめたら None
# 時間切れの KeyboardInterrupt は、ここでは捕まえない。

MAX_LOOP = 10000  # 1 回押す間に、繰り返しが回れる数
MAX_NUM = 10 ** 9
MAX_TEXT = 2000
MAX_CODE = 60000
WEEK = "日月火水木金土"


class Trouble(Exception):  # 動かせない。文はそのまま画面に出す
    pass


class Quit(Exception):  # 「やめる」。変えたものを全部捨てる
    pass


# ---------------------------------------------------------------- 動かす前の検査
# 1 行に 1 つの文だけ、呼べるのは下の関数だけ、「.」と「[ ]」は使えない。だから、部品の値を変えることと聞くことしかできない。

SYNC = ("値", "入れる", "見せる", "チェックの数", "合計", "押した時刻", "今", "日数", "日後", "つなぐ", "四捨五入", "切り上げ", "切り捨て", "整数", "余り", "やめる", "range",
        "色", "休日", "日付の形", "前の段", "最初の段")
ASKS = ("聞く", "数を聞く", "選ぶ", "日付を聞く")
SHOWS = ("見せる", "色")  # 「変わるたびに」だけ
LIVE = ASKS + ("次のページ", "前の段")  # 押されたときと、段が足されたときだけ
EVENTS = ("押されたとき", "段が足されたとき", "段ごとに")  # 後ろに ("名前") が付くきっかけ
WORDS = ("and", "or", "not", "if", "else", "True", "False", "None", "await")
OPS2 = ("==", "!=", "<=", ">=", "//")
OPS1 = "+-*/<>(),"  # % は、文字に使うと書式になって止まらなくなるので、通さない
HEADS = ("if", "elif", "else", "while", "for")


def _word(c):
    return c.isalpha() or c.isdigit() or c == "_" or ord(c) > 127


def tokens(s):
    """1 行を [(種類, 文字)] に。種類は n 数・s 文字・w 名前・o 記号"""
    out = []
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == " ":
            i += 1
        elif c == "#":
            break
        elif c == '"' or c == "'":
            j = i + 1
            while j < n and s[j] != c:
                j += 2 if s[j] == "\\" else 1
            if j >= n:
                raise Trouble("文字が閉じていません")
            if s[i:i + 3] == c * 3 or (out and out[-1][0] != "o" and out[-1][1] not in WORDS):
                raise Trouble("この書き方の文字は使えません")
            out.append(("s", s[i:j + 1]))
            i = j + 1
        elif "0" <= c <= "9":
            j = i
            while j < n and ("0" <= s[j] <= "9" or s[j] == "."):
                j += 1
            if j < n and _word(s[j]) or j - i > 15:
                raise Trouble("「" + s[i:j + 1] + "」は使えない数です")
            out.append(("n", s[i:j]))
            i = j
        elif _word(c):
            j = i
            while j < n and _word(s[j]):
                j += 1
            out.append(("w", s[i:j]))
            i = j
        else:
            t = s[i:i + 2]
            if t == "**" or (t not in OPS2 and c not in OPS1 + "=:@"):
                raise Trouble("「" + (t if t == "**" else c) + "」は使えません")
            t = t if t in OPS2 else c
            out.append(("o", t))
            i += len(t)
    return out


def _expr(ts, names, live):
    """式の中を見る。names は変数、live は聞いてもよい所（押されたとき）か"""
    if not ts:
        raise Trouble("式がありません")
    deep = 0
    for k in range(len(ts)):
        kind, t = ts[k]
        call = k + 1 < len(ts) and ts[k + 1][1] == "(" and ts[k + 1][0] == "o"
        if t == "(" and kind == "o":
            deep += 1
            if deep > 30:
                raise Trouble("かっこが深すぎます")
        elif t == ")" and kind == "o":
            deep -= 1
            if deep < 0:
                raise Trouble("かっこの数が合いません")
        elif kind == "o" and t in "=:@":
            raise Trouble("「" + t + "」は、ここでは使えません")
        if kind == "w" and t not in WORDS:
            if t in ASKS or t in SYNC or t == "次のページ":
                if not call:
                    raise Trouble("「" + t + "」の後ろに ( がありません")
                if t in ASKS and (k == 0 or ts[k - 1][1] != "await"):
                    raise Trouble("「" + t + "」の前に await がありません")
                if t in SHOWS and live:
                    raise Trouble("「" + t + "」は、「何かが変わるたびに」の中で使います")
                if t in LIVE and not live:
                    raise Trouble("「" + t + "」は、「何かが変わるたびに」の中では使えません")
            elif call or t not in names:
                raise Trouble("「" + t + "」は使えません")
        elif call and (kind != "w" or t in ("True", "False", "None")) and kind != "o":
            raise Trouble("「" + t + "」は呼べません")
        elif call and kind == "o" and t == ")":
            raise Trouble("「)(」は使えません")
        if t == "await" and kind == "w" and not (k + 1 < len(ts) and ts[k + 1][1] in ASKS):
            raise Trouble("await は、聞くときだけ使えます")
    if deep:
        raise Trouble("かっこの数が合いません")


def _name(t):
    return t[0] == "w" and t[1][0] != "_" and t[1] not in WORDS + SYNC + ASKS + HEADS + EVENTS + ("次のページ", "変わるたびに", "def", "async", "in", "return", "pass", "break", "continue")


def check(code):
    """通してよいプログラムなら、繰り返しの数と値の大きさを見る印を足したものを返す。だめなら Trouble"""
    if len(code) > MAX_CODE:
        raise Trouble("プログラムが長すぎます")
    if "\r" in code or "\t" in code:
        raise Trouble("タブは使えません")
    lines = []
    for s in code.split("\n"):
        ts = tokens(s)
        if ts:
            lines.append((len(s) - len(s.lstrip(" ")), ts, s))
    out = []
    names = ()
    live = False
    deco = None
    for k in range(len(lines)):
        ind, ts, s = lines[k]
        t = [x[1] for x in ts]
        w = t[0] if ts[0][0] == "w" else ""
        body = s[ind:]
        if len(s) > 2000 or ind > 60:
            raise Trouble("長すぎる行があります")
        if ind == 0:
            if t[0] == "@" and deco is None:
                if not (t == ["@", "変わるたびに"] or (len(t) == 5 and t[1] in EVENTS and t[2] == "(" and ts[3][0] == "s" and t[4] == ")")):
                    raise Trouble("「" + s + "」は使えません")
                deco = t[1]
                out.append(s)
                continue
            tap = deco == "押されたとき"
            live = tap or deco == "段が足されたとき"
            if tap and not (len(t) == 7 and t[:2] == ["async", "def"] and _name(ts[2]) and t[3:] == ["(", "押した部品", ")", ":"]):
                raise Trouble("「押されたとき」の後ろの形が違います")
            if deco == "段が足されたとき" and not (len(t) == 6 and t[:2] == ["async", "def"] and _name(ts[2]) and t[3:] == ["(", ")", ":"]):
                raise Trouble("「段が足されたとき」の後ろの形が違います")
            if not live and not (deco and len(t) == 5 and w == "def" and _name(ts[1]) and t[2:] == ["(", ")", ":"]):
                raise Trouble("「" + s + "」は、きっかけの外には書けません")
            deco = None
            names = ["押した部品"] if tap else []
            for j in range(k + 1, len(lines)):  # この動きの中の変数
                if lines[j][0] == 0:
                    break
                u = lines[j][1]
                if len(u) > 2 and u[1] == ("o", "="):
                    v = u[0]
                elif u[0] == ("w", "for") and len(u) > 1:
                    v = u[1]
                else:
                    continue
                if not _name(v):
                    raise Trouble("「" + v[1] + "」という名前の変数は使えません")
                names.append(v[1])
            out.append(s)
            continue
        if deco:
            raise Trouble("きっかけの後ろの形が違います")
        pad = s[:ind]
        loop = False
        if w in HEADS:
            if t[-1] != ":":
                raise Trouble("1 行に書けるのは 1 つだけです")
            loop = w in ("for", "while")
            if w == "else":
                if len(t) != 2:
                    raise Trouble("else の後ろに余計なものがあります")
            elif w == "for":
                if len(t) < 8 or t[2:5] != ["in", "range", "("] or t[-2] != ")":
                    raise Trouble("for は range だけで使えます")
                _expr(ts[3:-1], names, live)
            else:
                _expr(ts[1:-1], names, live)
            out.append(s)
        elif w in ("return", "pass", "break", "continue"):
            if len(t) != 1:
                raise Trouble("「" + w + "」の後ろに余計なものがあります")
            out.append(s)
        elif len(t) > 1 and ts[1] == ("o", "="):
            _expr(ts[2:], names, live)
            out.append(pad + t[0] + " = _値(" + _join(ts[2:]) + ")")
        else:
            _expr(ts, names, live)
            out.append(pad + _join(ts))
        if loop:
            if k + 1 >= len(lines) or lines[k + 1][0] <= ind:
                raise Trouble("繰り返しの中身がありません")
            out.append(" " * lines[k + 1][0] + "_回()")
    if deco:
        raise Trouble("きっかけの後ろに何もありません")
    return "\n".join(out) + "\n"


_done = [None, None]


def checked(code):
    """同じプログラムを、続けて 2 回は検査しない"""
    if _done[0] != code:
        _done[1] = check(code)
        _done[0] = code
    return _done[1]


def _join(ts):
    return " ".join([t for _, t in ts])


# ---------------------------------------------------------------- 値


def show(v):
    """画面に出す文字"""
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    v = tidy(v)
    if isinstance(v, int):
        return str(v)
    s = "%.2f" % v
    while s[-1] == "0":
        s = s[:-1]
    return s


def _floor(x):
    n = int(x)
    return n - 1 if n > x else n


def tidy(v):
    """部品と変数に入れられる値にする。数は小数 2 桁まで"""
    if v is True or v is False:
        return 1 if v else 0
    if v is None:
        return ""
    if isinstance(v, str):
        if len(v) > MAX_TEXT:
            raise Trouble("文字が長すぎます")
        return v
    if not isinstance(v, (int, float)):
        raise Trouble("入れられない値です")
    if not -MAX_NUM <= v <= MAX_NUM:
        raise Trouble("数が大きすぎます")
    if isinstance(v, int):
        return v
    n = _floor(v * 100 + 0.5)
    return n // 100 if n % 100 == 0 else n / 100


def num(v):
    """文字も数として読む。読めなければ 0"""
    if isinstance(v, str):
        s = v.strip()
        t = s[1:] if s[:1] == "-" else s
        if not t or t.count(".") > 1 or t == "." or [c for c in t if not ("0" <= c <= "9" or c == ".")]:
            return 0
        v = float(s) if "." in t else int(s)
    return tidy(v)


def groups(p):
    """部品のまとまり。、か , か空白で区切れば、いくつでも"""
    g = p.get("group") or ""
    for c in "、,，\u3000":
        g = g.replace(c, " ")
    return [x for x in g.split(" ") if x]


def text_of(p):
    """数と文字の部品が見せる文字（ink:id が v のもの）。値が空なら、前と後ろの言葉の代わりに empty を出す"""
    if p.get("view") is not None:  # 「見せる」で決めた文字
        return " ".join(show(p["view"]).split("\n"))
    s = show(p.get("value", 0))
    s = (p.get("pre") or "") + s + (p.get("post") or "") if s else p.get("empty") or ""
    return " ".join(s.split("\n"))


COLORS = {"黒": "#000000", "赤": "#e5243f", "橙": "#ff8a00", "黄": "#ffd400", "緑": "#1fa84a", "青": "#1b74e4", "桃": "#ff3e8a", "白": "#ffffff"}


def color_of(p):
    """見せる文字（ink:id が v と label のもの）の色。None なら、いまの色のまま"""
    return COLORS.get(p.get("tint")) or p.get("color")


def label_of(p):
    """チェックとボタンの、横や中の文字（ink:id が label のもの）"""
    return " ".join((p.get("label") or p.get("name") or "").split("\n"))


def _days(y, m, d):  # 日付 → 通し番号
    y -= m <= 2
    e = y // 400
    f = y - e * 400
    g = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    return e * 146097 + f * 365 + f // 4 - f // 100 + g


def _date(z):
    e = z // 146097
    f = z - e * 146097
    y = (f - f // 1460 + f // 36524 - f // 146096) // 365
    g = f - (365 * y + y // 4 - y // 100)
    m = (5 * g + 2) // 153
    return (y + e * 400 + (m >= 10), m + (3 if m < 10 else -9), g - (153 * m + 2) // 5 + 1)


def _read(v):
    """「2026/12/31（木）」「2027-1-5 08:00」の始めの日付を、通し番号に。日付でなければ None"""
    n = [""]
    for c in show(v).strip():
        if "0" <= c <= "9":
            n[-1] += c
        elif c in "/-" and len(n) < 3:
            n.append("")
        else:
            break
    if len(n) != 3 or not (len(n[0]) == 4 and 1 <= len(n[1]) <= 2 and 1 <= len(n[2]) <= 2):
        return None
    d = tuple([int(x) for x in n])
    if not 1 <= d[1] <= 12:
        return None
    z = _days(d[0], d[1], d[2])
    return z if _date(z) == d else None


def _form(form, n):
    y, m, d, hh, mm = n
    s = form.replace("曜", WEEK[(_days(y, m, d) + 3) % 7])
    for k, v in (("yyyy", "%04d" % y), ("MM", "%02d" % m), ("dd", "%02d" % d), ("HH", "%02d" % hh), ("mm", "%02d" % mm), ("M", str(m)), ("d", str(d))):
        s = s.replace(k, v)
    return int(s) if form in ("yyyy", "MM", "dd", "HH", "mm", "M", "d") else s


def _named(z):
    """法律が名前を付けた祝日か（振替休日と、はさまれた日は red で）。2007 年から"""
    y, m, d = _date(z)
    k = m * 100 + d
    if y == 2019 and k in (501, 1022):
        return True
    if y == 2020 and m in (7, 8, 10):
        return k in (723, 724, 810)
    if y == 2021 and m in (7, 8, 10):
        return k in (722, 723, 808)
    if k in (101, 211, 429, 503, 504, 505, 1103, 1123):
        return True
    if k == 811:
        return y >= 2016
    if k == 223:
        return y >= 2020
    if k == 1223:
        return y <= 2018
    if (z + 3) % 7 == 1 and (m, (d + 6) // 7) in ((1, 2), (7, 3), (9, 3), (10, 2)):
        return True
    if m == 3 or m == 9:
        return d == int((20.8431 if m == 3 else 23.2488) + 0.242194 * (y - 1980)) - (y - 1980) // 4
    return False


def red(z):
    """通し番号 z の日が、土・日・祝日か"""
    if (z + 3) % 7 in (0, 6) or _named(z) or _named(z - 1) and _named(z + 1):
        return True
    while _named(z - 1):  # 日曜の祝日の後の、初めての祝日でない日
        z -= 1
        if (z + 3) % 7 == 0:
            return True
    return False


# ---------------------------------------------------------------- 動かす


STILL = ("area", "band")  # 値が無く、押しても動かない部品


class Form:
    def __init__(self, code, parts, ui, before=None):
        self.parts = [dict(p) for p in parts]
        self.ui = ui
        self.now = tuple(ui.now())
        self.left = MAX_LOOP
        self.old = None  # 次のページを作った後は、前のページの部品
        self.before = before or []
        self.here = None  # いま動いている段の番号。段の外なら None
        self.taps = []
        self.each = []  # (段の名前か None, 動き)
        self.adds = []
        self.code = checked(code)
        env = {
            "押されたとき": self._on(self.taps), "段が足されたとき": self._on(self.adds), "段ごとに": self._on(self.each), "変わるたびに": self._on(self.each)(None), "_値": tidy, "_回": self._turn,
            "値": self.get, "入れる": self.put, "見せる": self.view, "チェックの数": self.count, "合計": self.total, "押した時刻": self.time,
            "今": self.today, "日数": self.span, "日後": self.after, "つなぐ": self.join, "四捨五入": self.round,
            "切り上げ": lambda x: tidy(-_floor(-num(x))), "切り捨て": lambda x: tidy(_floor(num(x))), "整数": lambda x: tidy(_floor(num(x))),
            "余り": lambda a, b: tidy(num(a) % num(b)), "やめる": self.quit, "聞く": self.confirm, "数を聞く": self.number, "選ぶ": self.pick, "日付を聞く": self.date, "次のページ": self.page,
            "色": self.tint, "休日": self.off, "日付の形": self.dress, "前の段": self.prev, "最初の段": self.first,
        }
        self._try(lambda: exec(self.code, env))

    def _on(self, to):
        def on(key):
            def put(f):
                to.append((key, f))
                return f
            return put
        return on

    def _try(self, f):
        try:
            return f()
        except Exception as e:
            raise self._why(e)

    def _why(self, e):
        if isinstance(e, (Trouble, Quit)):
            return e
        if isinstance(e, ZeroDivisionError):
            return Trouble("0 で割っています")
        if isinstance(e, TypeError):
            return Trouble("文字と数を、そのまま計算したり比べたりしています")
        if isinstance(e, NameError):
            return Trouble("まだ値の入っていない変数を使っています")
        if isinstance(e, MemoryError) or isinstance(e, OverflowError):
            return Trouble("値が大きすぎます")
        if isinstance(e, SyntaxError):
            return Trouble("プログラムの形が正しくありません")
        return Trouble("動かせませんでした（" + str(e) + "）")

    def handlers(self, i):
        """i 番目の部品を押したときの動き。名前に付けたものが先、まとまりに付けたものが後"""
        p = self.parts[i]
        if not p.get("name") or p.get("kind") in STILL:
            return []
        out = [f for k, f in self.taps if k == p["name"]]
        for g in groups(p):
            out += [f for k, f in self.taps if k == "まとまり:" + g]
        return out

    async def press(self, i):
        fs = self.handlers(i)
        if not fs or not await self._live(fs, self.parts[i].get("band"), self.parts[i]["name"]):
            return None
        return (self.old, self.parts) if self.old else (self.parts, None)

    async def _live(self, fs, here, *a):
        """聞いてもよい動き。やめたら False"""
        self.here = here
        try:
            for f in fs:
                await f(*a)
            self._each()
        except Quit:
            return False
        except Exception as e:
            raise self._why(e)
        return True

    async def added(self, k):
        """上から k 番目の段を足したとき"""
        name = [p.get("name") for p in self.parts if p.get("kind") == "band" and p.get("band") == k][0]
        return self.parts if await self._live([f for n, f in self.adds if n == name], k) else None

    def calc(self):
        try:
            self._try(self._each)
        except Quit:
            raise Trouble("「やめる」は、「押されたとき」の中で使います")
        return self.parts

    def _each(self):
        for p in self.parts:
            p.pop("view", None)
            p.pop("tint", None)
        here = self.here
        for name, f in self.each:
            for k in [None] if name is None else self._bands(self.parts, name):
                self.here = k
                f()
        self.here = here

    def _bands(self, parts, name):
        """その名前の段の番号（上から）"""
        return sorted([p["band"] for p in parts if p.get("kind") == "band" and p.get("name") == name])

    def _turn(self):
        self.left -= 1
        if self.left < 0:
            raise Trouble("繰り返しが多すぎます")

    # --- 部品を操作する関数
    def find(self, name):
        """いま動いている段の中を先に探し、無ければ段の外"""
        every = [p for p in self.parts if p.get("name") == name and p.get("kind") not in STILL]
        l = self._near(every)
        if len(l) != 1:
            if every and not l:
                raise Trouble("「" + show(name) + "」は、" + ("ほかの" if self.here is not None else "") + "段の中にあるので、ここからは使えません")
            raise Trouble("「" + show(name) + "」という名前の部品が" + ("、ほかにもあります" if l else "ありません"))
        return l[0]

    def _near(self, l):
        return self.here is not None and [p for p in l if p.get("band") == self.here] or [p for p in l if p.get("band") is None]

    def get(self, name):
        return self._value(self.find(name))

    def _value(self, p):
        v = p.get("value", 0)
        if v == "" and p.get("kind") == "number":
            return 0  # まだ入れていない数
        return v if isinstance(v, str) else tidy(v)

    def put(self, name, v):
        v = tidy(v)
        for p in self._in(name[5:]) if name[:5] == "まとまり:" else [self.find(name)]:
            w = num(v) if p.get("kind") == "number" and v != "" else v
            if p.get("value") != w or isinstance(p.get("value"), str) != isinstance(w, str):
                p["value"] = w
                p["at"] = _form("yyyy/MM/dd HH:mm", self.now)

    def view(self, name, v):
        self.find(name)["view"] = show(tidy(v))

    def tint(self, name, color):
        if color not in COLORS:
            raise Trouble("「" + show(color) + "」という色はありません")
        self.find(name)["tint"] = color

    def _of(self, parts, k, name):
        """k 番目の段の中の、その名前の部品の値。無ければ "" """
        l = [p for p in parts if p.get("band") == k and p.get("name") == name and p.get("kind") not in STILL]
        if len(l) > 1:
            raise Trouble("「" + show(name) + "」という名前の部品が、ほかにもあります")
        return self._value(l[0]) if l else ""

    def _mine(self):
        """いま動いている段の名前"""
        return [p.get("name") for p in self.parts if p.get("kind") == "band" and p.get("band") == self.here][0]

    def prev(self, name):
        """同じ名前の段のうち、1 つ上のもの。ページの最初の段なら、前のページの最後のもの"""
        if self.here is None:
            raise Trouble("「前の段」は、段の中の部品で使います")
        up = [k for k in self._bands(self.parts, self._mine()) if k < self.here]
        if up:
            return self._of(self.parts, up[-1], name)
        up = self._bands(self.before, self._mine())
        return self._of(self.before, up[-1], name) if up else ""

    def first(self, name):
        """同じ名前の段のうち、ページで一番上のもの。段の外からなら、その部品のある一番上の段"""
        if self.here is not None:
            return self._of(self.parts, self._bands(self.parts, self._mine())[0], name)
        l = [p["band"] for p in self.parts if p.get("name") == name and p.get("band") is not None and p.get("kind") not in STILL]
        return self._of(self.parts, min(l), name) if l else ""

    def _in(self, g):
        """まとまり。段の中からなら、その段の中（無ければ段の外）だけ。段の外からなら、ページの全部"""
        l = [p for p in self.parts if g in groups(p) and p.get("kind") not in STILL]
        if self.here is not None:
            l = self._near(l)
        if not l:
            raise Trouble("「" + show(g) + "」というまとまりの部品がありません")
        return l

    def count(self, g):
        return len([p for p in self._in(g) if p.get("value", 0) not in (0, "")])

    def total(self, g):
        n = 0
        for p in self._in(g):
            n += num(p.get("value", 0))
        return tidy(n)

    def time(self, name, form="HH:mm"):
        p = self.find(name)
        a = p.get("at") or ""
        d = _read(a)
        if p.get("value", 0) in (0, "") or d is None or len(a) < 16:
            return ""
        return _form(form, _date(d) + (int(a[-5:-3]), int(a[-2:])))

    def today(self, form="yyyy/MM/dd"):
        return _form(form, self.now)

    def span(self, a, b):
        a, b = _read(a), _read(b)
        return "" if a is None or b is None else b - a

    def after(self, a, n):
        a = _read(a)
        n = num(n)
        return "" if a is None or not -99999 < n < 99999 else _form("yyyy/MM/dd", _date(a + _floor(n)) + (0, 0))

    def dress(self, a, form):
        a = _read(a)
        return "" if a is None else _form(form, _date(a) + (0, 0))

    def off(self, a):
        a = _read(a)
        return a is not None and red(a)

    def join(self, *a):
        return tidy("".join([show(x) for x in a]))

    def round(self, x, n=0):
        k = 10 ** max(0, min(2, int(n)))
        return tidy(_floor(num(x) * k + 0.5) / k)

    def quit(self):
        raise Quit()

    def page(self):
        if [p for p in self.parts if p.get("kind") == "band"]:
            raise Trouble("段のあるページでは、「次のページを作る」は使えません")
        if self.old:
            raise Trouble("1 回に作れるページは 1 枚です")
        self._each()
        self.old = self.parts
        self.parts = [dict(p) for p in self.old]

    # --- 聞く
    async def confirm(self, text):
        return bool(await self.ui.confirm(show(text)))

    async def number(self, text, now=0):
        v = await self.ui.number(show(text), num(now))
        if v is None:
            raise Quit()
        return num(v)

    async def pick(self, text, choices):
        l = [c.strip() for c in show(choices).replace(",", "、").replace("，", "、").split("、")]
        l = [c for c in l if c]
        if not 1 <= len(l) <= 8:
            raise Trouble("選べるものは 1〜8 個です")
        v = await self.ui.pick(show(text), l)
        if v is None:
            raise Quit()
        return v


    async def date(self, text, now=""):
        a = _read(now)
        v = await self.ui.date(show(text), _form("yyyy/MM/dd", self.now if a is None else _date(a) + (0, 0)))
        if v is None:
            raise Quit()
        v = _read(v)
        if v is None:
            raise Trouble("日付ではありません")
        return _form("yyyy/MM/dd", _date(v) + (0, 0))


async def press(code, parts, i, ui, before=None):
    return await Form(code, parts, ui, before).press(i)


async def added(code, parts, k, ui, before=None):
    return await Form(code, parts, ui, before).added(k)


def recount(code, parts, ui):
    return Form(code, parts, ui).calc()
