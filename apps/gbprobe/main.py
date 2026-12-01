# Gadgetbridge 試験: BLE で Gadgetbridge（Android）とつながるか、何が届くかを調べる
#
# つなぐ部分は launcher/phone.py（Bangle.js のふりをして Nordic UART Service を出す）。
# このアプリは、M5Paper のように「ときどき起きて受け取る」使い方を真似て
# 「アドバタイズ → つながる → 時刻を待つ → http を頼む → listen_sec 秒受ける →
#   切って BLE を止める → cycle_sec 秒待つ」を繰り返し、様子を記録する。
#
# 画面には要約だけを出し、届いた書き込みはすべて /sd/gbprobe.log にそのまま残す。
#
# 設定は /sd/config/gbprobe.json（無くてもよい）:
#   {"cycle_sec": 300, "listen_sec": 20, "calendar_sync": true, "http_url": "https://..."}
#   cycle_sec を 0 にすると切らずにつなぎっぱなしにする。http_url を "" にすると http は試さない。
#
# ボタンか画面を触ると終わってランチャーへ戻る。

import M5
import json
import time

import launcher
from launcher import phone
from launcher.console import Console

LOG_PATH = "/sd/gbprobe.log"
CONF_PATH = "/sd/config/gbprobe.json"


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
        print("gbprobe: log:", e)


def load_conf():
    conf = {
        "cycle_sec": 300,
        "listen_sec": 20,
        "calendar_sync": True,
        # 日本語が入っている小さな JSON（日本語がそのまま届くかを見る）
        "http_url": "https://haoling.github.io/m5-launcher/apps/sysinfo/app.json",
    }
    try:
        with open(CONF_PATH) as f:
            conf.update(json.load(f))
    except Exception:  # noqa: BLE001
        pass
    return conf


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


def summarize(d):
    t = d.get("t")
    if t == "weather":
        temp = d.get("temp")
        if isinstance(temp, (int, float)):
            return "天気: %s %d℃" % (d.get("txt") or "", round(temp - 273.15))
        return "天気: %s" % (d.get("txt") or "")
    if t == "calendar":
        return "予定: %s" % (d.get("title") or "")
    if t == "notify":
        return "通知: %s" % (d.get("src") or d.get("title") or "")
    return "GB: %s" % t


def describe_http(body):
    """http の応答の要約。日本語がそのまま届いたかも見る。"""
    try:
        data = json.loads(body)
    except ValueError:
        return "JSON でない（%d 文字）" % len(body)
    name = data.get("name") if isinstance(data, dict) else None
    if name is None:
        return "%d 文字" % len(body)
    ok = "日本語 OK" if name == "本体情報" else "日本語 NG"
    log("## http の名前: %r" % name)
    return "%d 文字、%s（%s）" % (len(body), ok, name)


class Probe:
    def __init__(self, con, conf):
        self.con = con
        self.conf = conf
        self.inp = Input()
        self.cycle = 0
        self.seen = {}
        self.t_conn = None

    def say(self, msg):
        self.con.print(msg)
        log("## " + msg)

    def since_conn(self):
        return time.ticks_diff(time.ticks_ms(), self.t_conn) / 1000 if self.t_conn else 0

    def on_message(self, d):
        t = d.get("t")
        n = self.seen.get(t, 0)
        self.seen[t] = n + 1
        if n == 0 and t != "http":  # 種類ごとに最初の 1 回だけ画面に出す
            self.say("[%.1fs] %s" % (self.since_conn(), summarize(d)))

    def run_cycle(self, p):
        conf = self.conf
        self.cycle += 1
        self.seen = {}
        self.t_conn = None
        p.time = None
        p.bad_lines = 0
        p.start()
        t_adv = time.ticks_ms()
        self.say("--- %d 回目: %s でアドバタイズ" % (self.cycle, p.name))

        # つながるまで待つ（30 秒ごとに様子を出す）
        while not p.wait_connect(30000):
            self.say("まだ待っている（%d 秒）" % (time.ticks_diff(time.ticks_ms(), t_adv) // 1000))
        self.t_conn = time.ticks_ms()
        self.say("つながった: %.1f 秒後" % (time.ticks_diff(self.t_conn, t_adv) / 1000))

        now = p.wait_time(10000)
        if now is None:
            self.say("時刻が届かなかった")
        else:
            diff = phone.now_unix() - now
            self.say("[%.1fs] 時刻 (本体とのずれ %+d 秒、時差 %s)" % (self.since_conn(), diff, p.tz))

        try:
            p.send_battery()
            if conf.get("calendar_sync"):
                p.wait(lambda: False, 1000)
                p.send({"t": "force_calendar_sync", "ids": []})
            if conf.get("http_url"):
                t0 = time.ticks_ms()
                try:
                    body = p.http(conf["http_url"])
                    self.say(
                        "[%.1fs] http: %s %.1f 秒"
                        % (self.since_conn(), describe_http(body), time.ticks_diff(time.ticks_ms(), t0) / 1000)
                    )
                except phone.PhoneError as e:
                    self.say("[%.1fs] http: 失敗 %s" % (self.since_conn(), e))
        except phone.PhoneError as e:
            self.say("送れなかった: %s" % e)

        if conf["cycle_sec"] <= 0:
            while True:  # つなぎっぱなし（切れたらまたアドバタイズする）
                if not p.wait(lambda: p.conn is None, 60000):
                    continue
                self.say("切れた。もう一度アドバタイズ")
                p.close()
                p.start()
                p.wait_connect(3600000)

        p.wait(lambda: False, conf["listen_sec"] * 1000)
        got = ", ".join("%s×%d" % (k, n) for k, n in sorted(self.seen.items()))
        self.say("届いたもの: %s / 壊れた行 %d" % (got or "なし", p.bad_lines))
        p.close()
        self.say("BLE を止めた。%d 秒後にもう一度" % conf["cycle_sec"])
        end = time.ticks_add(time.ticks_ms(), conf["cycle_sec"] * 1000)
        while time.ticks_diff(end, time.ticks_ms()) > 0:
            self.inp.check()
            time.sleep_ms(50)

    def run(self):
        log("==== start %r" % self.conf)
        p = phone.Phone(log=log, check=self.inp.check, debug=True)
        p.on_message = self.on_message
        try:
            while True:
                self.run_cycle(p)
        finally:
            p.close()
            log("==== end")


def main():
    con = Console(title="Gadgetbridge 試験")
    if not phone.available():
        con.print("このファームには bluetooth モジュールが入っていません")
        log("no bluetooth module")
        con.wait_input()
        launcher.home()
        return
    conf = load_conf()
    con.print("ログ: " + LOG_PATH)
    con.print("触ると終わります")
    try:
        Probe(con, conf).run()
    except Quit:
        pass
    launcher.home()


main()
