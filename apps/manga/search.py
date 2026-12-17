# マンガ: 検索と「似た本を探す」
#
# 検索は Ubooquity の OPDS 検索を使う。入口（OpenSearch の説明 /ubooquity/opds/search）を初めに読んで、
# そこに書いてある URL の形（{searchTerms} の所に言葉を入れる）で探す。
#
# 文字を打つ画面は、ひらがな・カタカナ・英数（Kindle には漢字を変換する仕組みが無いので、漢字は打てない）。
# 漢字の作者名などは「似た本を探す」（巻の題名から言葉を取り出す）で探す。
#
# 家のサーバの巻の名前は、だいたい次の形（はおりんの決まり）:
#   {作者名のフリガナの 1 文字} [作者名] 本の題名 (追加情報など)
#   [作者名] 本の題名 (追加情報など)

import M5
from launcher import gfx

import ub
import ui

_template = None  # 検索の URL の形（{searchTerms} を含む）


def _attr(tag, name):
    i = tag.find(name + '="')
    if i < 0:
        return None
    j = tag.find('"', i + len(name) + 2)
    return tag[i + len(name) + 2 : j] if j > 0 else None


def template():
    """検索の URL の形を、サーバの OpenSearch の説明から読む（1 回だけ）。"""
    global _template
    if _template:
        return _template
    xml = ub.get_text(ub.base() + "/opds/search")
    best = None
    i = 0
    while True:
        i = xml.find("<Url", i)
        if i < 0:
            break
        j = xml.find(">", i)
        tag = xml[i:j]
        i = j
        t = _attr(tag, "template")
        if not t or "{searchTerms}" not in t:
            continue
        typ = _attr(tag, "type") or ""
        if "atom" in typ or best is None:
            best = t
    if not best:
        raise OSError("サーバが検索に対応していません")
    _template = best.replace("&amp;", "&")
    return _template


def url(words):
    t = template()
    return t.replace("{searchTerms}", ub._urlenc(words)).replace("{startPage?}", "1").replace("{count?}", "")


# ---------------------------------------------------------------- 題名を分ける

_OPEN = {"[": "]", "【": "】", "(": ")", "（": "）", "{": "}", "｛": "｝"}
_DIGITS = "0123456789０１２３４５６７８９"


def _take_bracket(t, i):
    """t[i] の括弧の中身と、閉じた次の位置。閉じていなければ (None, i)。"""
    close = _OPEN.get(t[i])
    if close is None:
        return None, i
    j = t.find(close, i + 1)
    if j < 0:
        return None, i
    return t[i + 1 : j].strip(), j + 1


def _strip_volume(t):
    """題名の終わりの巻数（「第01巻」「12巻」「vol.3」「上」など）を取る。"""
    t = t.strip()
    while True:
        old = t
        for suf in ("巻", "話", "集"):
            if t.endswith(suf):
                t = t[: -len(suf)].rstrip()
        k = len(t)
        while k > 0 and t[k - 1] in _DIGITS:
            k -= 1
        if k < len(t):
            t = t[:k].rstrip()
            for pre in ("第", "vol.", "Vol.", "VOL.", "vol", "Vol", "#", "その"):
                if t.endswith(pre):
                    t = t[: -len(pre)].rstrip()
        for suf in ("上", "中", "下", "前編", "後編", "完結編"):
            if t.endswith(" " + suf) or t.endswith("　" + suf):
                t = t[: -len(suf)].rstrip()
        t = t.rstrip(" 　-‐_・:：")
        if t == old:
            return t


def split_authors(a):
    out = [a]
    for sep in ("×", "＆", "&", "、", ",", "，", "/", "／", "・"):
        nxt = []
        for x in out:
            nxt += x.split(sep)
        out = nxt
    return [x.strip() for x in out if x.strip()]


def parse_title(title):
    """題名を (作者の並び, 題名, 追加情報の並び) に分ける。"""
    t = title.strip()
    # 先頭の「{ア}」や「ア 」（作者名のフリガナの 1 文字）
    if t[:1] in "{｛":
        _, k = _take_bracket(t, 0)
        t = t[k:].strip()
    elif len(t) > 2 and t[1] in " 　" and t[0] not in _OPEN:
        t = t[2:].strip()
    authors = []
    if t[:1] in "[【":
        a, k = _take_bracket(t, 0)
        if a is not None:
            authors = split_authors(a)
            t = t[k:].strip()
    extras = []
    rest = ""
    i = 0
    while i < len(t):
        if t[i] in "(（[【":
            inner, k = _take_bracket(t, i)
            if inner is not None:
                if inner:
                    extras.append(inner)
                i = k
                continue
        rest += t[i]
        i += 1
    return authors, _strip_volume(rest), extras


def keywords(title):
    """「似た本を探す」の候補 [(表示, 探す言葉)]。"""
    authors, name, extras = parse_title(title)
    out = []
    for a in authors:
        out.append(("作者: " + a, a))
    if name:
        out.append(("題名: " + name, name))
    for e in extras:
        out.append(("(" + e + ")", e))
    seen = set()
    uniq = []
    for label, w in out:
        if w not in seen:
            seen.add(w)
            uniq.append((label, w))
    return uniq


# ---------------------------------------------------------------- 文字を打つ画面

_HIRA = [
    "あいうえお", "かきくけこ", "さしすせそ", "たちつてと", "なにぬねの",
    "はひふへほ", "まみむめも", "や「ゆ」よ", "らりるれろ", "わをんー～",
]
_ALNUM = ["ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ-.!?", "1234567890"]
_DAKU = {}
for _a, _b in zip("かきくけこさしすせそたちつてとはひふへほうカキクケコサシスセソタチツテトハヒフヘホウ",
                  "がぎぐげござじずぜぞだぢづでどばびぶべぼゔガギグゲゴザジズゼゾダヂヅデドバビブベボヴ"):
    _DAKU[_a] = _b
    _DAKU[_b] = _a
_HANDAKU = {}
for _a, _b in zip("はひふへほハヒフヘホばびぶべぼバビブベボ", "ぱぴぷぺぽパピプペポぱぴぷぺぽパピプペポ"):
    _HANDAKU[_a] = _b
for _a, _b in zip("ぱぴぷぺぽパピプペポ", "はひふへほハヒフヘホ"):
    _HANDAKU[_a] = _b
_SMALL = {}
for _a, _b in zip("あいうえおつやゆよわアイウエオツヤユヨワ", "ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮ"):
    _SMALL[_a] = _b
    _SMALL[_b] = _a


def _kata(s):
    return "".join(chr(ord(c) + 0x60) if "ぁ" <= c <= "ゖ" else c for c in s)


def keyboard(title="検索", text=""):
    """文字を打たせる。打った文字、やめたら None。"""
    s = ui.screen()
    lcd = M5.Lcd
    mode = [0]  # 0 ひらがな / 1 カタカナ / 2 英数
    buf = [text]
    field = (ui.MARGIN, ui.HEADER_H + 12, s.w - ui.MARGIN * 2, 64)
    tabs_y = field[1] + field[3] + 12
    tabs = [(ui.MARGIN + i * 120, tabs_y, 110, 52) for i in range(3)]
    tab_labels = ["かな", "カナ", "英数"]
    gy = tabs_y + 52 + 14
    cols = 10
    kw = (s.w - ui.MARGIN * 2) // cols
    kh = 70
    ctrl_y = gy + 5 * kh + 14
    ctrl = [("゛", 0), ("゜", 1), ("小", 2), ("空白", 3), ("消す", 4), ("全消し", 5)]
    cw = (s.w - ui.MARGIN * 2 - 5 * 8) // 6
    ctrl_r = [(ui.MARGIN + i * (cw + 8), ctrl_y, cw, 64) for i in range(6)]
    go = (ui.MARGIN, ctrl_y + 64 + 20, s.w - ui.MARGIN * 2, 76)

    def keys():
        """[(文字, 矩形)]。かなは あかさ… を左から、段（あいうえお）を上から。"""
        out = []
        if mode[0] == 2:
            for r, row in enumerate(_ALNUM):
                for c, ch in enumerate(row):
                    out.append((ch, (ui.MARGIN + c * kw, gy + r * kh, kw - 4, kh - 6)))
            return out
        for c, col in enumerate(_HIRA):
            for r, ch in enumerate(col):
                if mode[0] == 1:
                    ch = _kata(ch)
                out.append((ch, (ui.MARGIN + c * kw, gy + r * kh, kw - 4, kh - 6)))
        return out

    def draw_field():
        lcd.fillRect(field[0], field[1], field[2], field[3], ui.BG)
        lcd.drawRect(field[0], field[1], field[2], field[3], ui.FG)
        lcd.drawRect(field[0] + 1, field[1] + 1, field[2] - 2, field[3] - 2, ui.FG)
        f = ui.font()
        lcd.setTextColor(ui.FG, ui.BG)
        t = buf[0]
        # はみ出すなら後ろを見せる
        while t and lcd.textWidth(t + "|") > field[2] - 24:
            t = t[1:]
        lcd.drawString(t + "|", field[0] + 12, field[1] + (field[3] - gfx.font_h(f)) // 2)

    def draw():
        ui.begin("quality")
        lcd.fillScreen(ui.BG)
        ui.header(title, "戻る")
        draw_field()
        for i, r in enumerate(tabs):
            ui.button(r[0], r[1], r[2], r[3], tab_labels[i], inverted=i == mode[0])
        for ch, r in keys():
            ui.button(r[0], r[1], r[2], r[3], ch)
        for (label, _), r in zip(ctrl, ctrl_r):
            ui.button(r[0], r[1], r[2], r[3], label, size=16)
        ui.button(go[0], go[1], go[2], go[3], "この言葉で探す", enabled=bool(buf[0].strip()))
        ui.end()

    def edit_last(table):
        t = buf[0]
        if t and t[-1] in table:
            buf[0] = t[:-1] + table[t[-1]]

    draw()
    ui.wait_release()
    back = ui.header_rects("戻る")[0]
    while True:
        ev = ui.event()
        if ev[0] == "B":
            return None
        if ev[0] not in ("tap", "long"):
            continue
        x, y = ev[1], ev[2]
        if ui.hit(back, x, y):
            ui.press(back, "戻る")
            return None
        if ui.hit(go, x, y) and buf[0].strip():
            ui.press(go, "この言葉で探す")
            return buf[0].strip()
        hit = False
        for i, r in enumerate(tabs):
            if ui.hit(r, x, y) and i != mode[0]:
                mode[0] = i
                draw()
                hit = True
        if hit:
            continue
        for ch, r in keys():
            if ui.hit(r, x, y):
                buf[0] += ch
                hit = True
                break
        for (label, k), r in zip(ctrl, ctrl_r):
            if ui.hit(r, x, y):
                hit = True
                if k == 0:
                    edit_last(_DAKU)
                elif k == 1:
                    edit_last(_HANDAKU)
                elif k == 2:
                    edit_last(_SMALL)
                elif k == 3:
                    buf[0] += " "
                elif k == 4:
                    buf[0] = buf[0][:-1]
                else:
                    buf[0] = ""
        if hit:
            ui.begin("fast")
            draw_field()
            ui.button(go[0], go[1], go[2], go[3], "この言葉で探す", enabled=bool(buf[0].strip()))
            ui.end()
