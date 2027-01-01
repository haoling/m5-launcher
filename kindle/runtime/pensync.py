# ペンの入力の取りこぼしを直す。手書きノート・付箋ボード・PC リモコンの Pen が継ぐ。
#
# 描くのに手間取って入力がたまると、カーネルは古いものを捨てて SYN_DROPPED を知らせる。「ペンが離れた」が捨てられると、
# 着いたままと思い込んで、指も電源ボタンからの復帰も見なくなる（2027-01-01、切り抜きに書いて固まった）。
# - SYN_DROPPED が来たら、いまの状態をカーネルに聞き直す（kindle.ev_key）
# - 着いている・近いと思っているのに何も来ないときも、0.1 秒ごとに聞いて、もう離れていれば離れたことにする
import time

import kindle

ABS_X, ABS_Y, ABS_PRESSURE = 0, 1, 24
SYN_DROPPED = 3
# ペン先が着いている・お尻・ペン先が近い・横のボタン 2 つ
KEYS = (330, 321, 320, 331, 332)


class PenSync:
    """継ぐ側は fd・rx・ry・p・touch・rubber・side・near を持つ。read の中で kindle.ev_read の代わりに ev を呼ぶ"""

    _idle = 0  # 最後に何か届いたか、聞き直した時刻
    _last = 0  # 最後に何か届いた時刻

    def keys(self, touch, rubber, tip, side):
        self.touch, self.rubber, self.side = touch, rubber, side
        self.near = tip or rubber

    def ev(self, timeout):
        """(種類, 番号, 値)。無ければ None。状態を直したら True（read はそのまま True を返す）"""
        ev = kindle.ev_read(self.fd, timeout)
        if ev is None:
            now = time.ticks_ms()
            if (self.touch or self.near) and time.ticks_diff(now, self._idle) >= 100:
                self._idle = now
                return True if self._gone() else None
            return None
        if ev[0] or ev[1] != SYN_DROPPED:
            self._idle = self._last = time.ticks_ms()
            return ev
        while ev is not None and (ev[0] or ev[1]):  # 次の区切り（SYN_REPORT）までは半端なので捨てる
            ev = kindle.ev_read(self.fd, 0)
        print("pen: dropped")
        try:
            self.rx = kindle.ev_absvalue(self.fd, ABS_X)
            self.ry = kindle.ev_absvalue(self.fd, ABS_Y)
            self.p = kindle.ev_absvalue(self.fd, ABS_PRESSURE)
        except OSError:
            pass
        k = self._ask()
        if k:
            self.keys(k[0], k[1], k[2], k[3] or k[4])
        elif self.p <= 0:
            self.touch = False
        self._idle = self._last = time.ticks_ms()
        return True

    def _ask(self):
        """いまの KEYS の状態。実行環境が古くて聞けなければ None"""
        f = getattr(kindle, "ev_key", None)
        if f:
            try:
                return [f(self.fd, c) for c in KEYS]
            except OSError:
                pass
        return None

    def _gone(self):
        """静かなとき: もう離れているのに着いた・近いままなら直して True"""
        k = self._ask()
        if k is None:  # 聞けなければ、2 秒何も来ないときに離れたことにする
            if time.ticks_diff(time.ticks_ms(), self._last) < 2000:
                return False
            k = [False] * 5
        if not (self.touch and not k[0] or self.near and not (k[1] or k[2])):
            return False
        print("pen: lost release")
        self.keys(self.touch and k[0], k[1], k[2], k[3] or k[4])
        return True
