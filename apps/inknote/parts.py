# 触ると動く部品（チェック・時刻・残りの数など）の実行部。決まりはブラウザ版（haoling/ink-web）の docs/form-parts.md で、
# そちらの web/parts.js と同じ答えになるようにする。片方を変えたら、もう片方も合わせる。
#
# 部品 = 1 つのグループと、動きを書いた JSON（<metadata ink:role="part" ink:group="番号">）。JSON は、このアプリの中では
# グループの一員の、見えない 1 つの「線」として持つ（inksvg.py）。ここは JSON と値だけを扱い、画面は知らない。
import json
import math

LIMIT = 1000  # 動かしてよい命令と式の数


class Stop(Exception):
    """「いいえ」か「やめる」"""


class Bad(Exception):
    """動かせない（知らない命令・式、多すぎる、など）"""


def r2(x):
    """計算の結果。小数 2 桁に丸める。扱えない数は 0"""
    if not -1e9 <= x <= 1e9:
        return 0
    v = math.floor(x * 100 + 0.5)
    return v // 100 if v % 100 == 0 else v / 100


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def to_num(v):
    if _is_num(v):
        return r2(v)
    s = v.strip()
    t = s[1:] if s[:1] in ("-", "+") else s
    a, _dot, b = t.partition(".")
    if not (a + b) or any(c not in "0123456789" for c in a + b):
        return 0
    x = float((a or "0") + "." + (b or "0"))
    return r2(-x if s[0] == "-" else x)


def show(v):
    """見せるときの文字"""
    if not _is_num(v):
        return v
    v = r2(v)
    return ("%.2f" % v).rstrip("0") if isinstance(v, float) else str(v)


def truthy(v):
    return v != "" if isinstance(v, str) else v != 0


def _own(d, k):
    v = d.get(k, 0)
    if _is_num(v) or isinstance(v, str):
        return v
    return json.dumps(v)  # true・null など。決まりに無い値


def load(s):
    """JSON の文字列 → {"v", "vars", "tap", "show", "text"}。動かせないものなら None"""
    try:
        p = json.loads(s)
    except ValueError:
        return None
    ok = isinstance(p, dict) and _is_num(p.get("v")) and p["v"] == 1 and isinstance(p.get("vars"), dict)
    return p if ok else None


class Machine:
    """parts は同じページの全部の部品（load の結果）の並び。now は (年, 月, 日, 時, 分) を返す関数"""

    def __init__(self, parts, now):
        self.parts, self.now, self.steps = parts, now, 0
        self.page = False  # 次のページを作るか

    def tick(self):
        self.steps += 1
        if self.steps > LIMIT:
            raise Bad("命令が多すぎます")

    def ev(self, e, vars):
        self.tick()
        if _is_num(e) or isinstance(e, str):
            return e
        if not isinstance(e, list) or not e:
            raise Bad("式の形ではありません")
        op = e[0]
        a, b, c = (e[1:4] + [None] * 3)[:3]

        def n(x):
            return to_num(self.ev(x, vars))

        if op == "get":
            return _own(vars, a)
        if op == "sum":
            name = show(self.ev(a, vars))
            t = 0
            for p in self.parts:
                v = p["vars"]
                if "name" in v and show(_own(v, "name")) == name:
                    t = r2(t + to_num(_own(v, b)))
            return t
        if op == "+":
            return r2(n(a) + n(b))
        if op == "-":
            return r2(n(a) - n(b))
        if op == "*":
            return r2(n(a) * n(b))
        if op == "/":
            x, y = n(a), n(b)
            return r2(x / y) if y else 0
        if op == "=":
            return int(show(self.ev(a, vars)) == show(self.ev(b, vars)))
        if op == "<":
            return int(n(a) < n(b))
        if op == ">":
            return int(n(a) > n(b))
        if op == "not":
            return int(not truthy(self.ev(a, vars)))
        if op in ("and", "or"):
            x, y = truthy(self.ev(a, vars)), truthy(self.ev(b, vars))
            return int(x and y if op == "and" else x or y)
        if op == "if":
            return self.ev(b if truthy(self.ev(a, vars)) else c, vars)
        if op == "now":
            return clock(str(a), self.now())
        if op == "join":
            return "".join([show(self.ev(x, vars)) for x in e[1:]])
        raise Bad("知らない式: %s" % op)

    def run(self, cmds, vars, ui):
        if cmds is None:
            return
        if not isinstance(cmds, list):
            raise Bad("命令の形ではありません")
        for x in cmds:
            self.tick()
            if not isinstance(x, list) or not x:
                raise Bad("命令の形ではありません")
            op = x[0]
            a, b, c = (x[1:4] + [None] * 3)[:3]
            if op == "set":
                vars[a] = self.ev(b, vars)
            elif op == "if":
                self.run(b if truthy(self.ev(a, vars)) else c, vars, ui)
            elif op == "confirm" and ui:
                if not ui.confirm(show(self.ev(a, vars))):
                    raise Stop()
            elif op == "ask" and ui:
                v = ui.ask(show(self.ev(b, vars)), to_num(_own(vars, a)))
                if v is None:
                    raise Stop()
                vars[a] = to_num(v)
            elif op == "page" and ui:
                self.page = True
            else:
                raise Bad("知らない命令: %s" % op)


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


def views(parts, now):
    """部品ごとの (見せるか {ink:id: 真か偽}, 文字 {ink:id: 文字})。計算に失敗した部品は None（見た目を変えない）"""
    out = []
    for p in parts:
        m = Machine(parts, now)
        try:
            out.append(({k: truthy(m.ev(e, p["vars"])) for k, e in (p.get("show") or {}).items()},
                        {k: " ".join(_lines(show(m.ev(e, p["vars"])))) for k, e in (p.get("text") or {}).items()}))
        except (Bad, AttributeError, TypeError, ValueError, RuntimeError) as e:
            print("inknote: part", repr(e))
            out.append(None)
    return out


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
    """部品 i を触ったあとの (vars, 次のページを作るか)。何も起きない・やめたときは None。動かせなければ Bad"""
    p = parts[i]
    if not p.get("tap"):
        return None
    m = Machine(parts, now)
    try:
        return _run(m, p["tap"], p["vars"], ui), m.page
    except Stop:
        return None


def next_vars(parts, now):
    """次のページへ写したあとの、部品ごとの vars。sum は、どの部品でも元のページの値を読む。動かせなければ Bad"""
    return [_run(Machine(parts, now), p.get("next"), p["vars"], None) for p in parts]


def _run(m, cmds, vars, ui):
    v = dict(vars)
    try:
        m.run(cmds, v, ui)
    except (AttributeError, TypeError, ValueError, RuntimeError) as e:
        raise Bad(repr(e))
    return v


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


def set_vars(s, old, new):
    """JSON の文字列 s の vars を、old から new に変える"""
    a = _members(s, s.find("{"))[0]["vars"][0]
    at, end = _members(s, a)
    edits = []
    add = ""
    for k, v in new.items():
        if k in at:
            if type(old.get(k)) != type(v) or old[k] != v:
                edits.append((at[k][0], at[k][1], json.dumps(v)))
        else:
            add += (", " if at or add else "") + json.dumps(k) + ":" + json.dumps(v)
    if add:
        edits.append((end, end, add.replace(", ", ",", 1) if at else add))
    for x, y, v in sorted(edits, reverse=True):
        s = s[:x] + v + s[y:]
    return s
