# 触ると動く部品（チェック・数・文字・ボタン）の実行部。決まりはブラウザ版（haoling/ink-web）の docs/form-parts.md で、
# そちらの web/parts.js と同じ答えになるようにする。片方を変えたら、もう片方も合わせる。
#
# 部品 = 1 つのグループと、動きを書いた JSON（<metadata ink:role="part" ink:group="番号">）。JSON は、このアプリの中では
# グループの一員の、見えない 1 つの「線」として持つ（inksvg.py）。ここは JSON と値だけを扱い、画面は知らない。
#
# どの部品も名前と値を 1 つずつ持ち、部品どうしは式（「はじめの数 - 個数(薬)」のような文字列）でつなぐ。
import json
import math

LIMIT = 5000  # 1 回に計算してよい式の部分の数
DEEP = 20  # かっこの深さと、式が式を呼ぶ深さ
SELF = "自分"


class Stop(Exception):
    """「いいえ」か「やめる」"""


class Bad(Exception):
    """動かせない（読めない式、無い名前、ぐるぐる回る、など）"""


# ---------------------------------------------------------------- 値


def r2(x):
    """計算の結果。小数 2 桁に丸める。扱えない数は 0"""
    if not -1e9 <= x <= 1e9:
        return 0
    v = math.floor(x * 100 + 0.5)
    return v // 100 if v % 100 == 0 else v / 100


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _num(s):
    """数の形の文字なら数、違えば None"""
    s = s.strip()
    t = s[1:] if s[:1] in ("-", "+") else s
    a, _dot, b = t.partition(".")
    if not (a + b) or any(c not in "0123456789" for c in a + b):
        return None
    x = float((a or "0") + "." + (b or "0"))
    return r2(-x if s[0] == "-" else x)


def to_num(v):
    return r2(v) if _is_num(v) else _num(v) or 0


def show(v):
    """見せるときの文字"""
    if not _is_num(v):
        return v
    v = r2(v)
    return ("%.2f" % v).rstrip("0") if isinstance(v, float) else str(v)


def truthy(v):
    return v != "" if isinstance(v, str) else v != 0


# ---------------------------------------------------------------- 式を読む

_MAP = {"\u3000": " ", "\xa0": " ", "、": ",", "×": "*", "÷": "/", "−": "-", "“": '"', "”": '"', "≦": "≤", "≧": "≥"}
_OPS = "+-*/&=<>≤≥≠(),"


def _half(c):
    """全角の英数字・記号を半角にする"""
    return chr(ord(c) - 0xFEE0) if "\uff01" <= c <= "\uff5e" else _MAP.get(c, c)


def norm(s):
    """名前を比べる形: 全角の英数字は半角にし、前後の空白を取る"""
    return "".join([chr(ord(c) - 0xFEE0) if "\uff01" <= c <= "\uff5e" else " " if c in "\u3000\xa0" else c for c in s]).strip()


def _word(c):
    return c > "\x7f" and c not in "≤≥≠「」" or "a" <= c <= "z" or "A" <= c <= "Z" or "0" <= c <= "9" or c in "_."


def _tokens(s):
    """[(種類, 値)]。種類は n 数・s 文字・w 名前・q [名前]・o 記号"""
    if len(s) > 500:
        raise Bad("式が長すぎます")
    t = "".join([_half(c) for c in s])  # 1 字は 1 字のまま
    out = []
    i, n = 0, len(t)
    while i < n:
        c = t[i]
        if c in " \t\r\n":
            i += 1
        elif c == "ー":  # 名前は「ー」で始まらない。日本語の入力のまま打ったマイナス
            out.append(("o", "-"))
            i += 1
        elif c in '"「[':
            z = t.find({'"': '"', "「": "」", "[": "]"}[c], i + 1)
            if z < 0:
                raise Bad("%s が閉じていません" % c)
            out.append(("q", norm(s[i + 1:z])) if c == "[" else ("s", s[i + 1:z]))
            i = z + 1
        elif c in _OPS:
            two = t[i:i + 2]
            if two in ("<=", ">=", "<>"):
                out.append(("o", {"<=": "≤", ">=": "≥", "<>": "≠"}[two]))
                i += 2
            else:
                out.append(("o", c))
                i += 1
        elif "0" <= c <= "9" or c == ".":
            z = i
            while z < n and ("0" <= t[z] <= "9" or t[z] == "."):
                z += 1
            v = _num(t[i:z])
            if v is None or z < n and _word(t[z]) and t[z] != "ー":
                raise Bad("数の書き方が違います: %s" % t[i:z + 1])
            out.append(("n", v))
            i = z
        elif _word(c):
            z = i
            while z < n and _word(t[z]):
                z += 1
            out.append(("w", t[i:z]))
            i = z
        else:
            raise Bad("使えない字: %s" % c)
    return out


class _Reader:
    LEVELS = ("=≠<>≤≥", "&", "+-", "*/")

    def __init__(self, s):
        self.t, self.i, self.deep = _tokens(s), 0, 0

    def op(self, ops):
        if self.i < len(self.t):
            k, v = self.t[self.i]
            if k == "o" and v in ops:
                self.i += 1
                return v
        return None

    def all(self):
        e = self.level(0)
        if self.i < len(self.t):
            raise Bad("ここが読めません: %s" % show(self.t[self.i][1]))
        return e

    def level(self, k):
        if k == len(self.LEVELS):
            return self.unary()
        a = self.level(k + 1)
        while True:
            o = self.op(self.LEVELS[k])
            if not o:
                return a
            a = (o, a, self.level(k + 1))

    def unary(self):
        neg = False
        while True:
            o = self.op("+-")
            if not o:
                break
            neg = neg != (o == "-")
        e = self.prim()
        return ("-", ("n", 0), e) if neg else e

    def prim(self):
        if self.i >= len(self.t):
            raise Bad("式が途中で終わっています")
        k, v = self.t[self.i]
        self.i += 1
        if k in "ns":
            return (k, v)
        if k == "q":
            return ("w", v)
        if k == "w":
            e = ("w", v)
            if self.op("("):
                self.down()
                args = []
                if not self.op(")"):
                    while True:
                        args.append(self.level(0))
                        if self.op(")"):
                            break
                        if not self.op(","):
                            raise Bad("「)」がありません")
                f = v.upper()
                f = _ALIAS.get(f, f)
                if f not in _ARGS:
                    raise Bad("知らない関数: %s" % v)
                lo, hi = _ARGS[f]
                if not lo <= len(args) <= hi:
                    raise Bad("%s の ( ) の中の数が違います" % v)
                e = ("f", f, args)
                self.deep -= 1
        elif v == "(":
            self.down()
            e = self.level(0)
            if not self.op(")"):
                raise Bad("「)」がありません")
            self.deep -= 1
        else:
            raise Bad("ここが読めません: %s" % v)
        return e

    def down(self):
        self.deep += 1
        if self.deep > DEEP:
            raise Bad("かっこが深すぎます")


# 関数の名前と、( ) の中の数（少なくとも, 多くとも）
_ARGS = {"もし": (2, 3), "かつ": (1, 50), "または": (1, 50), "ではない": (1, 1),
         "合計": (1, 50), "個数": (1, 50), "件数": (1, 50), "平均": (1, 50), "最大": (1, 50), "最小": (1, 50),
         "丸め": (1, 2), "切り上げ": (1, 1), "切り捨て": (1, 1),
         "今": (0, 1), "今日": (0, 1), "時刻": (1, 2), "日数": (2, 2), "日後": (2, 2), "曜日": (1, 1), "名前": (0, 0)}
_ALIAS = {"IF": "もし", "AND": "かつ", "OR": "または", "NOT": "ではない", "SUM": "合計", "COUNT": "個数", "AVERAGE": "平均",
          "MAX": "最大", "MIN": "最小", "ROUND": "丸め", "NOW": "今", "TODAY": "今日"}


def parse(s):
    """式の文字列 → 木。読めなければ Bad"""
    if not isinstance(s, str):
        raise Bad("式の形ではありません")
    return _Reader(s).all()


# ---------------------------------------------------------------- 日付


def clock(f, now):
    out = ""
    i = 0
    keys = ("yyyy", "MM", "dd", "HH", "mm")
    while i < len(f):
        for k, v in zip(keys, now):
            if f[i:i + len(k)] == k:
                out += "%04d" % v if k == "yyyy" else "%02d" % v
                i += len(k)
                break
        else:
            out += f[i]
            i += 1
    return out


def _day(y, m, d):
    """西暦 1 年 1 月 1 日からの日数"""
    if m < 3:
        y, m = y - 1, m + 12
    return 365 * y + y // 4 - y // 100 + y // 400 + (153 * m - 457) // 5 + d - 306


def _ymd(n):
    y = n * 400 // 146097 + 1
    while _day(y, 1, 1) > n:
        y -= 1
    while _day(y + 1, 1, 1) <= n:
        y += 1
    m = 12
    while _day(y, m, 1) > n:
        m -= 1
    return y, m, n - _day(y, m, 1) + 1


def _date(v):
    """「2026/12/31」「2026-1-5 08:00」→ 通しの日数。日付でなければ None"""
    s = show(v).strip().replace("-", "/").split(" ")[0].split("/")
    if len(s) != 3 or len(s[0]) != 4 or not (0 < len(s[1]) < 3 and 0 < len(s[2]) < 3):
        return None
    if any(c not in "0123456789" for c in "".join(s)):
        return None
    y, m, d = [int(x) for x in s]
    if y < 1 or not 1 <= m <= 12:
        return None
    n = _day(y, m, d)
    return n if _ymd(n) == (y, m, d) else None


# ---------------------------------------------------------------- 動かす


def load(s):
    """JSON の文字列 → 部品。動かせないものなら None。v 3 は名前と値だけで、動きはページのプログラム（blockrun.py）にある"""
    try:
        p = json.loads(s)
    except ValueError:
        return None
    return p if isinstance(p, dict) and _is_num(p.get("v")) and p["v"] in (2, 3) else None


def _text(p, k):
    v = p.get(k)
    return v if isinstance(v, str) else ""


class Machine:
    """parts は同じページの全部の部品（load の結果）の並び。now は (年, 月, 日, 時, 分) を返す関数"""

    def __init__(self, parts, now):
        self.parts, self.now = parts, now
        self.names = [norm(_text(p, "name")) for p in parts]
        self.groups = [[g for g in norm(_text(p, "group")).replace("、", ",").replace(" ", ",").split(",") if g] for p in parts]
        self.value = [p.get("value", 0) for p in parts]
        self.value = [v if _is_num(v) or isinstance(v, str) else 0 for v in self.value]
        self.at = [_text(p, "at") for p in parts]
        self.changed = set()
        self.page = False  # 次のページを作るか
        self.trees = {}
        self.fresh()

    def fresh(self):
        """値が変わったので、式の答えを計算し直す"""
        self.memo, self.busy, self.steps = {}, [], 0

    # --- 名前

    def find(self, name, me):
        """名前が同じ部品。無ければ、まとまりが同じ部品"""
        if name == SELF:
            return [me]
        return [i for i, n in enumerate(self.names) if n == name] or [i for i, g in enumerate(self.groups) if name in g]

    def one(self, name, me):
        if name == SELF:
            return me
        r = [i for i, n in enumerate(self.names) if n == name]
        if len(r) != 1:
            raise Bad(("「%s」が 2 つ以上あります" if r else "「%s」がありません") % name)
        return r[0]

    def of(self, i):
        """部品 i の値。式の部品は計算する"""
        f = _text(self.parts[i], "formula")
        if not f:
            return self.value[i]
        if i not in self.memo:
            if i in self.busy or len(self.busy) >= DEEP:
                raise Bad("式がぐるぐる回っています")
            self.busy.append(i)
            self.memo[i] = self.calc(f, i)
            self.busy.pop()
        return self.memo[i]

    # --- 式

    def calc(self, s, me):
        if s not in self.trees:
            self.trees[s] = parse(s)
        return self.ev(self.trees[s], me)

    def ev(self, e, me):
        self.steps += 1
        if self.steps > LIMIT:
            raise Bad("計算が多すぎます")
        op = e[0]
        if op in "ns":
            return e[1]
        if op == "w":
            return self.of(self.one(e[1], me))
        if op == "f":
            return self.func(e[1], e[2], me)
        a, b = self.ev(e[1], me), self.ev(e[2], me)
        if op == "&":
            return show(a) + show(b)
        if op in "=≠":
            return int((show(a) == show(b)) == (op == "="))
        if op in "<>≤≥":
            if (isinstance(a, str) and a and _num(a) is None) or (isinstance(b, str) and b and _num(b) is None):
                a, b = show(a), show(b)  # 日付など
            else:
                a, b = to_num(a), to_num(b)
            return int(a < b if op == "<" else a > b if op == ">" else a <= b if op == "≤" else a >= b)
        a, b = to_num(a), to_num(b)
        if op == "+":
            return r2(a + b)
        if op == "-":
            return r2(a - b)
        if op == "*":
            return r2(a * b)
        return r2(a / b) if b else 0

    def func(self, f, args, me):
        if f == "もし":
            if truthy(self.ev(args[0], me)):
                return self.ev(args[1], me)
            return self.ev(args[2], me) if len(args) > 2 else ""
        if f in ("合計", "個数", "件数", "平均", "最大", "最小"):
            v = []
            for a in args:
                if a[0] == "w":
                    v += [self.of(i) for i in self.find(a[1], me)]
                else:
                    v.append(self.ev(a, me))
            if f == "件数":
                return len(v)
            if f == "個数":
                return len([x for x in v if truthy(x)])
            n = [to_num(x) for x in v if x != ""]
            if not n:
                return 0
            if f in ("最大", "最小"):
                return max(n) if f == "最大" else min(n)
            t = 0
            for x in n:
                t = r2(t + x)
            return t if f == "合計" else r2(t / len(n))
        if f == "時刻":
            if args[0][0] != "w":
                raise Bad("時刻( ) の中は、部品の名前です")
            i = self.one(args[0][1], me)
            a = self.at[i]
            form = show(self.ev(args[1], me)) if len(args) > 1 else "HH:mm"
            if len(a) != 16 or not truthy(self.of(i)):
                return ""
            return clock(form, [_num(x) or 0 for x in (a[:4], a[5:7], a[8:10], a[11:13], a[14:])])
        if f == "名前":
            return _text(self.parts[me], "name")
        v = [self.ev(a, me) for a in args]
        if f in ("今", "今日"):
            return clock(show(v[0]) if v else "yyyy/MM/dd" if f == "今日" else "HH:mm", self.now())
        if f == "かつ":
            return int(all([truthy(x) for x in v]))
        if f == "または":
            return int(any([truthy(x) for x in v]))
        if f == "ではない":
            return int(not truthy(v[0]))
        if f in ("丸め", "切り上げ", "切り捨て"):
            x = to_num(v[0])
            if f == "切り捨て":
                return math.floor(x)
            if f == "切り上げ":
                return -math.floor(-x)
            k = to_num(v[1]) if len(v) > 1 else 0
            k = 1 if k <= 0 else 10 if k < 2 else 100
            return r2(math.floor(r2(x * k) + 0.5) / k)
        d = _date(v[0])
        if d is None:
            return ""
        if f == "曜日":
            return "日月火水木金土"[d % 7]
        if f == "日数":
            z = _date(v[1])
            return "" if z is None else z - d
        d += math.floor(to_num(v[1]))  # 日後
        return clock("yyyy/MM/dd", _ymd(d)) if 1 <= d <= 3652059 else ""

    # --- 命令

    def put(self, i, v):
        if _text(self.parts[i], "formula"):
            raise Bad("式で決まる値は変えられません")
        self.value[i] = v
        self.at[i] = clock("yyyy/MM/dd HH:mm", self.now())
        self.changed.add(i)

    def run(self, cmds, me, ui):
        for x in cmds:
            self.fresh()
            op, a = x[0], list(x[1:])
            n = {"set": 2, "ask": 2, "pick": 3, "confirm": 1, "page": 0}.get(op)
            if n is None or not n <= len(a) <= n + 1:
                raise Bad("知らない命令: %s" % op)
            if len(a) > n and not truthy(self.calc(a[n], me)):  # 最後の 1 つは、するときの条件
                continue
            if op == "page":
                self.page = True
            elif op == "confirm":
                if not ui.confirm(show(self.calc(a[0], me))):
                    raise Stop()
            elif op == "set":
                to = self.find(norm(a[0]), me)
                if not to:
                    raise Bad("「%s」がありません" % a[0])
                v = self.calc(a[1], me)
                for i in to:
                    self.put(i, v)
            else:
                i = self.one(norm(a[0]), me)
                if op == "ask":
                    v = ui.ask(show(self.calc(a[1], me)), to_num(self.of(i)))
                    v = v if v is None else to_num(v)
                else:
                    c = [w.strip() for w in show(self.calc(a[1], me)).replace("，", ",").replace("、", ",").split(",")]
                    c = [w for w in c if w]
                    if not 0 < len(c) <= 8:
                        raise Bad("選べるものは 1〜8 個です")
                    v = ui.pick(show(self.calc(a[2], me)), c)
                if v is None:
                    raise Stop()
                self.put(i, v)
        self.fresh()


_ERRORS = (AttributeError, TypeError, ValueError, IndexError, KeyError, RuntimeError)


def views(parts, now):
    """部品ごとの (見せるか {ink:id: 真か偽}, 文字 {ink:id: 文字})。計算に失敗した部品は None（見た目を変えない）"""
    out = []
    for i, p in enumerate(parts):
        m = Machine(parts, now)
        try:
            out.append(({k: truthy(m.calc(e, i)) for k, e in (p.get("show") or {}).items()},
                        {k: " ".join(_lines(show(m.calc(e, i)))) for k, e in (p.get("text") or {}).items()}))
        except (Bad,) + _ERRORS as e:
            print("inknote: part", repr(e))
            out.append(None)
    return out


def changes(old, new):
    """部品の並び old と new の、違う値（tap の返事と同じ形。無くなった鍵は None）"""
    return {i: d for i, d in enumerate([{k: q.get(k) for k in ("value", "at", "view", "tint") if q.get(k) != p.get(k)}
                                        for p, q in zip(old, new)]) if d}


def _lines(s):
    """空白の続きで分ける（前と後ろの空白も 1 つ残る）"""
    out = [""]
    gap = False
    for c in s:
        if c in " \t\r\n\x0b\x0c\u3000\xa0":
            if not gap:
                out.append("")
            gap = True
        else:
            out[-1] += c
            gap = False
    return out


def tap(parts, i, ui, now):
    """部品 i を触ったあとの ({部品の番目: {変わった鍵: 値}}, 次のページを作るか)。何も起きない・やめたときは None。
    動かせなければ Bad"""
    if not parts[i].get("tap"):
        return None
    m = Machine(parts, now)
    try:
        m.run(parts[i]["tap"], i, ui)
    except Stop:
        return None
    except _ERRORS as e:
        print("inknote: part", repr(e))
        raise Bad("動きの書き方が違います")
    return {k: {"value": m.value[k], "at": m.at[k]} for k in m.changed}, m.page


def next_values(parts, now):
    """次のページへ写したときに変わる値（tap と同じ形）。式は、どの部品でも元のページの値で計算する。動かせなければ Bad"""
    m = Machine(parts, now)
    try:
        return {i: {"value": m.calc(p["next"], i), "at": ""} for i, p in enumerate(parts) if _text(p, "next")}
    except _ERRORS as e:
        print("inknote: part", repr(e))
        raise Bad("動きの書き方が違います")


# ---------------------------------------------------------------- JSON の書き直し
#
# MicroPython の辞書は順番を覚えないので、読んだ JSON を組み立て直すと並びが変わる。変えた値の所だけを書き換える


def _skip(s, i):
    """i から始まる値の終わり"""
    depth = 0
    while True:
        c = s[i]
        if c == '"':
            i += 1
            while s[i] != '"':
                i += 2 if s[i] == "\\" else 1
        elif c in "[{":
            depth += 1
        elif c in "]}":
            if depth == 0:
                return i
            depth -= 1
        elif depth == 0 and c in ", \t\r\n:":
            return i
        i += 1
        if depth == 0 and c in '"]}':
            return i


def _members(s, i):
    """i の '{' の中の {名前: (値の始まり, 終わり)} と、'}' の位置"""
    out = {}
    i += 1
    while True:
        while s[i] in " \t\r\n,":
            i += 1
        if s[i] == "}":
            return out, i
        z = _skip(s, i)
        k = json.loads(s[i:z])
        i = z
        while s[i] in " \t\r\n:":
            i += 1
        z = _skip(s, i)
        out[k] = (i, z)
        i = z


def with_values(s, new):
    """JSON の文字列 s の、いちばん外の {鍵: 値} を new に変える。値が None の鍵は消す"""
    at, end = _members(s, s.find("{"))
    edits = []
    add = ""
    for k in sorted(new):
        v = json.dumps(new[k])
        if new[k] is None:
            if k in at:  # 前の「,」から消す。いちばん前の鍵なら、後ろの「,」まで
                x, y = s.rfind(json.dumps(k), 0, at[k][0]), at[k][1]
                b, f = s[:x].rstrip(), s[y:].lstrip()
                x, y = (len(b) - 1, y) if b[-1] == "," else (x, len(s) - len(f) + (f[0] == ","))
                edits.append((x, y, ""))
        elif k not in at:
            if new[k] != "" or k == "view":
                add += "," + json.dumps(k) + ":" + v
        elif s[at[k][0]:at[k][1]] != v and json.loads(s[at[k][0]:at[k][1]]) != new[k]:
            edits.append((at[k][0], at[k][1], v))
    if add:
        edits.append((end, end, add))
    for x, y, v in sorted(edits, reverse=True):
        s = s[:x] + v + s[y:]
    return s
