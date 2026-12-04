# スマホのGPS: Gadgetbridge からスマホの GPS の値を受け取り、画面とログに出す実験アプリ
#
# つなぐ部分は launcher/phone.py（Bangle.js のふりをする）。つながったら
# {"t":"gps_power","status":true} を送ると、Gadgetbridge がスマホの GPS を使い始めて
#   GB({"t":"gps","lat":..,"lon":..,"alt":..,"speed":..,"course":..,"time":..,
#       "satellites":..,"hdop":..,"externalSource":true})
# を送ってくる（Gadgetbridge の Bangle.js の端末設定で、スマホの GPS を使う設定をオンにしておくこと）。
# 届いたものはそのまま画面に出す。どの値が入っているか・止まったとき course がどうなるか、
# などを見るためのものなので、値は加工しない（向きの 16 方位と、時刻を読める形にするだけ）。
#
# 届いた gps の行は、手を加えずに /sd/gbgps.log に残す（ESP32 の float は 32 ビットで
# 緯度経度の下の桁が丸まるので、画面の値ではなく元の文字を残す）。
#
# Gadgetbridge は {"t":"is_gps_active"} で「GPS を使っているか」を尋ねてくるので、
# {"t":"gps_power","status":true} と答える。
# ボタンか画面を触ると {"t":"gps_power","status":false} を送って止め、ランチャーへ戻る。

import M5
import time

import launcher
from launcher import gfx, phone
from launcher.console import Console

LOG_PATH = "/sd/gbgps.log"
TITLE = "スマホのGPS"

# 16 方位（北から時計回り）
DIRS = (
    "北", "北北東", "北東", "東北東", "東", "東南東", "南東", "南南東",
    "南", "南南西", "南西", "西南西", "西", "西北西", "北西", "北北西",
)

# 書き直す間隔（ミリ秒）。電子ペーパーは書き換えが遅いので間を空ける
REDRAW_MS = {False: 500, True: 3000}


class Quit(Exception):
    pass


_t_start = time.ticks_ms()


def log(msg):
    t = time.gmtime()
    stamp = "%02d:%02d:%02dZ +%.1fs" % (t[3], t[4], t[5], time.ticks_diff(time.ticks_ms(), _t_start) / 1000)
    try:
        with open(LOG_PATH, "a") as f:
            f.write("%s %s\n" % (stamp, msg))
    except Exception as e:  # noqa: BLE001
        print("gbgps: log:", e)


class Input:
    def __init__(self):
        self.touching = True  # 起動したときのタッチは数えない

    def check(self):
        """ボタンかタッチが来たら Quit を投げる。"""
        M5.update()
        if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
            raise Quit()
        try:
            n = M5.Touch.getCount()
        except Exception:  # noqa: BLE001
            return
        if n > 0 and not self.touching:
            raise Quit()
        self.touching = n > 0


class GpsPhone(phone.Phone):
    """gps の行だけ、読む前の元の文字をログに残す。"""

    def _line(self, line):
        s = line.strip(b"\x03\x10\r\n ")
        if s.startswith(b"GB(") and b'"t":"gps"' in s:
            try:
                log("gps " + s[3:-1].decode())
            except UnicodeError:
                log("gps %r" % s)
        super()._line(line)


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def fmt(v, form, unit=""):
    """値があれば form で書く。無ければ「なし」、数でなければそのまま。"""
    if v is None:
        return "なし"
    if not num(v):
        return repr(v)
    return (form % v) + unit


def course_text(v):
    if not num(v):
        return fmt(v, "%s")
    return "%.1f° %s" % (v, DIRS[int((v % 360) / 22.5 + 0.5) % 16])


def time_text(v, tz):
    """GPS の時刻（unix のミリ秒か秒）を、その土地の時刻と本体とのずれにする。"""
    if not num(v):
        return fmt(v, "%s")
    # 32 ビットの float ではミリ秒が丸まるので、整数で扱う
    sec = int(v) // 1000 if v > 10**11 else int(v)
    t = time.gmtime(sec - phone._EPOCH_OFS + int((9 if tz is None else tz) * 3600))
    return "%02d:%02d:%02d（本体 %+d 秒）" % (t[3], t[4], t[5], phone.now_unix() - sec)


class Screen:
    """項目ごとに 1 行。値が変わった行だけ書き直す。"""

    LABELS = (
        "つながり", "GPS", "緯度", "経度", "高度", "速さ", "進む向き",
        "衛星", "HDOP", "GPS時刻", "受信", "最後から", "ほか",
    )

    def __init__(self):
        self.con = Console(title=TITLE)
        self.paper = self.con.paper
        lcd = M5.Lcd
        lcd.setFont(self.con.font)
        self.label_w = max(lcd.textWidth(s) for s in self.LABELS) + lcd.textWidth("：")
        self.shown = {}
        rows = len(self.LABELS)
        self.hint_y = self.con.top + rows * self.con.line_h + self.con.line_h // 2
        lcd.setTextColor(self.con.fg, self.con.bg)
        lcd.startWrite()
        try:
            for i, s in enumerate(self.LABELS):
                lcd.drawString(s + "：", self.con.margin, self.y(i))
            hint = gfx.fit("触ると終わります　ログ: " + LOG_PATH, self.con.w - self.con.margin * 2)
            lcd.drawString(hint, self.con.margin, self.hint_y)
        finally:
            lcd.endWrite()

    def y(self, i):
        return self.con.top + i * self.con.line_h

    def show(self, values):
        """values: ラベル -> 文字。変わった行だけ描く。"""
        changed = [(k, v) for k, v in values.items() if self.shown.get(k) != v]
        if not changed:
            return
        con = self.con
        lcd = M5.Lcd
        x = con.margin + self.label_w
        w = con.w - x - con.margin
        lcd.setFont(con.font)
        lcd.setTextColor(con.fg, con.bg)
        lcd.startWrite()
        try:
            for k, v in changed:
                i = self.LABELS.index(k)
                lcd.fillRect(x, self.y(i), con.w - x, con.line_h, con.bg)
                lcd.drawString(gfx.fit(v, w), x, self.y(i))
                self.shown[k] = v
        finally:
            lcd.endWrite()


class App:
    def __init__(self):
        self.inp = Input()
        self.scr = Screen()
        self.p = GpsPhone(log=log, check=self.inp.check)
        self.p.on_message = self.on_message
        self.gps = None  # 最後の gps
        self.gps_ticks = None
        self.count = 0
        self.first_ticks = None
        self.power = None  # Gadgetbridge から届いた gps_power（来れば）
        self.others = {}  # gps 以外に届いたものの種類と数
        self.state = "待っている"
        self.redraw_ms = REDRAW_MS[self.scr.paper]

    def on_message(self, d):
        t = d.get("t")
        if t == "gps":
            self.gps = d
            self.count += 1
            self.gps_ticks = time.ticks_ms()
            if self.first_ticks is None:
                self.first_ticks = self.gps_ticks
            return
        self.others[t] = self.others.get(t, 0) + 1
        # 通知などは中身（本文）を残さない。種類と項目の名前だけ
        log("msg %s %s" % (t, ",".join(sorted(k for k in d if k != "t"))))
        if t == "is_gps_active":
            self.send_power(True)

    def send_power(self, on):
        try:
            self.p.send({"t": "gps_power", "status": on})
            log("sent gps_power %s" % on)
        except phone.PhoneError as e:
            log("send gps_power: %s" % e)

    def values(self):
        p = self.p
        g = self.gps or {}
        now = time.ticks_ms()
        v = {"つながり": ("%s（%s）" % (self.state, p.name)) if p.name else self.state}
        if self.gps is None:
            v["GPS"] = "まだ届いていない"
        else:
            v["GPS"] = "外部" if g.get("externalSource") else "届いている"
        v["緯度"] = fmt(g.get("lat"), "%.6f")
        v["経度"] = fmt(g.get("lon"), "%.6f")
        v["高度"] = fmt(g.get("alt"), "%.1f", " m")
        v["速さ"] = fmt(g.get("speed"), "%.1f", " km/h")
        v["進む向き"] = course_text(g.get("course"))
        v["衛星"] = fmt(g.get("satellites"), "%d", " 個")
        v["HDOP"] = fmt(g.get("hdop"), "%.1f")
        v["GPS時刻"] = time_text(g.get("time"), p.tz)
        if self.count >= 2:
            avg = time.ticks_diff(self.gps_ticks, self.first_ticks) / 1000 / (self.count - 1)
            v["受信"] = "%d 回（平均 %.1f 秒ごと）" % (self.count, avg)
        else:
            v["受信"] = "%d 回" % self.count
        if self.gps_ticks is None:
            v["最後から"] = "-"
        else:
            # 電子ペーパーは書き直しを減らすため、秒は 5 秒刻みにする
            s = time.ticks_diff(now, self.gps_ticks) // 1000
            v["最後から"] = "%d 秒" % (s - s % 5 if self.scr.paper else s)
        keys = [k for k in g if k not in ("t", "lat", "lon", "alt", "speed", "course", "satellites", "hdop", "time", "externalSource")]
        others = ["%s" % k for k in keys] + ["%s×%d" % (k, n) for k, n in sorted(self.others.items())]
        v["ほか"] = ", ".join(others) or "なし"
        return v

    def update(self):
        self.scr.show(self.values())

    def wait(self, cond, ms=None):
        """cond() が真になるか ms 経つまで、画面を書き直しながら待つ。ms が None ならいつまでも。

        （ticks_add に足せるのは 2^29 ミリ秒（約 6 日）未満なので、長く待つときは None にする）
        """
        end = None if ms is None else time.ticks_add(time.ticks_ms(), ms)
        while True:
            self.update()
            step = self.redraw_ms
            if end is not None:
                step = min(step, max(0, time.ticks_diff(end, time.ticks_ms())))
            if self.p.wait(cond, step):
                return True
            if end is not None and time.ticks_diff(end, time.ticks_ms()) <= 0:
                return False

    def run(self):
        p = self.p
        log("==== start")
        try:
            while True:
                p.time = None
                p.start()
                self.state = "アドバタイズ中"
                log("advertise %s" % p.name)
                self.wait(lambda: p.conn is not None)
                self.state = "つながった"
                p.wait_time(5000)
                try:
                    p.send_battery()
                except phone.PhoneError:
                    pass
                self.send_power(True)
                self.state = "つながっている"
                while not self.wait(lambda: p.conn is None, 60000):
                    pass
                self.state = "切れた"
                log("disconnected")
                p.close()
        finally:
            if p.conn is not None:
                self.send_power(False)
                time.sleep_ms(300)
            p.close()
            log("==== end (gps %d)" % self.count)


def main():
    if not phone.available():
        con = Console(title=TITLE)
        con.print("このファームには bluetooth モジュールが入っていません")
        con.wait_input()
        launcher.home()
        return
    try:
        App().run()
    except Quit:
        pass
    launcher.home()


main()
