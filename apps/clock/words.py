# 時計: 言葉の表示の言い回し
#
# M5 などに頼らないので、PC のスクリプト（tools/make_clock_fonts.py）からも読み込める。
# フォントに入れる字は、ここで作る言い回しから集める。言い回しを変えたら、
# tools/make_clock_fonts.py でフォントを作り直すこと（字が足りないと、その字は出ない）。


def _hour_words(h):
    h %= 24
    return ("午前%d時" % h) if h < 12 else ("午後%d時" % (h - 12))


NEXT_HOUR_FROM = 50  # この分から次の時で言う（49 分までは今の時）


def phrase(hour, minute, width):
    """「今は minute 分から width 分の間のどこか」を言葉にした 2 行。

    NEXT_HOUR_FROM 分（50 分）からは次の時で言い（「午後4時まで あと10分」、次に描き直すときに
    次の時になっているなら「もうすぐ 午後4時」）、
    それより前は今の時で言う（次の時がまだ遠いうちに「午後4時まで あと20分」のように言うと、
    「午後4時」と見間違えやすい）。
    """
    if width <= 1:
        return [_hour_words(hour), ("%d分" % minute) if minute else "ちょうど"]
    if minute == 0:
        return [_hour_words(hour) + "を", "すぎたところ"]
    if minute == 30:
        return [_hour_words(hour), "半すぎ"]
    if minute >= NEXT_HOUR_FROM:
        if minute + width >= 60:
            # 次に描き直すときには次の時になっている（5 分ごとの 55 分、10 分ごとの 50 分）
            return ["もうすぐ", _hour_words(hour + 1)]
        return [_hour_words(hour + 1) + "まで", "あと%d分" % (60 - minute)]
    return [_hour_words(hour), "%d分すぎ" % minute]


def all_phrases():
    """出しうる言い回しをすべて返す（フォントに入れる字を集めるため）。"""
    out = []
    for width in (1, 5, 10, 15, 30):
        for hour in range(24):
            for minute in range(60):
                if width > 1 and minute % width:
                    continue
                out.extend(phrase(hour, minute, width))
    return out
