# ペン（Kindle Scribe の Wacom）の入力。手書きノート（apps/inknote）と同じ読み方で、向き合わせの結果も
# 同じ /sd/config/inknote.json の "pen" を使う（どちらかで合わせれば、もう片方でも合う）。
import json
import os

import kindle
from pensync import PenSync

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_PRESSURE = 0, 1, 24
BTN_TOOL_PEN, BTN_TOOL_RUBBER, BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2 = 320, 321, 330, 331, 332

PEN_CONF = "/sd/config/inknote.json"


def sd_path(p):
    return os.sd_map(p) if hasattr(os, "sd_map") else p


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_json(path, d):
    try:
        with open(path + ".new", "w") as f:
            json.dump(d, f)
        os.rename(sd_path(path + ".new"), sd_path(path))
    except (OSError, AttributeError):
        with open(path, "w") as f:
            json.dump(d, f)


def _bits_has(words, bit):
    try:
        vals = [int(w, 16) for w in words.split()]
    except ValueError:
        return False
    vals.reverse()
    width = 64 if any(len(w) > 8 for w in words.split()) else 32
    i = bit // width
    return i < len(vals) and (vals[i] >> (bit % width)) & 1 == 1


def find_pen():
    """ペン（Wacom）の /dev/input/eventN。無ければ None。仮想の写し（Scribe の stylus-custom）は取らない。"""
    if os.getenv("INKNOTE_PEN"):
        return os.getenv("INKNOTE_PEN")
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return None
    for b in blocks:
        info = {}
        for line in b.split("\n"):
            if len(line) > 3 and line[1] == ":":
                k, _, v = line[3:].partition("=")
                info[line[0] + k] = v.strip().strip('"')
        ev = [h for h in info.get("HHandlers", "").split() if h.startswith("event")]
        if ev and "virtual" not in info.get("SSysfs", "") and _bits_has(info.get("BKEY", ""), BTN_TOOL_PEN) \
                and _bits_has(info.get("BABS", ""), ABS_X):
            return "/dev/input/" + ev[0]
    return None


def solve3(m, v):
    """3 元の連立 1 次方程式 m x = v（ガウスの消去法）。"""
    m = [list(m[i]) + [v[i]] for i in range(3)]
    for c in range(3):
        piv = max(range(c, 3), key=lambda r: abs(m[r][c]))
        m[c], m[piv] = m[piv], m[c]
        if abs(m[c][c]) < 1e-12:
            raise ValueError("singular")
        for r in range(3):
            if r != c:
                k = m[r][c] / m[c][c]
                for j in range(c, 4):
                    m[r][j] -= k * m[c][j]
    return [m[i][3] / m[i][i] for i in range(3)]


def fit_affine(src, dst):
    """src の (nx, ny) を dst の (fx, fy) に移す 1 次変換を、最小二乗で決める。[a, b, c, d, e, f]。"""
    sxx = sxy = syy = sx = sy = 0.0
    for nx, ny in src:
        sxx += nx * nx
        sxy += nx * ny
        syy += ny * ny
        sx += nx
        sy += ny
    n = len(src)
    m = ((sxx, sxy, sx), (sxy, syy, sy), (sx, sy, n))
    out = []
    for k in range(2):
        v = [0.0, 0.0, 0.0]
        for (nx, ny), d in zip(src, dst):
            v[0] += nx * d[k]
            v[1] += ny * d[k]
            v[2] += d[k]
        out += solve3(m, v)
    return out


class Pen(PenSync):
    """ペンの入力を読み、画面（fb）のドットにする。"""

    def __init__(self, path):
        self.fd = kindle.ev_open(path, True)  # 専有する（Kindle 本体に渡さない）
        self.xr = kindle.ev_absinfo(self.fd, ABS_X)
        self.yr = kindle.ev_absinfo(self.fd, ABS_Y)
        try:
            self.pr = kindle.ev_absinfo(self.fd, ABS_PRESSURE)
        except OSError:
            self.pr = (0, 0)
        kindle.fb_open()
        self.fbw, self.fbh = kindle.fb_native()
        p = load_json(PEN_CONF).get("pen") or {}
        self.aff = p.get("aff")
        self.calibrated = self.aff is not None and len(self.aff) == 6
        self.rx = self.ry = self.p = 0
        self.touch = False
        self.rubber = False
        self.side = False
        self.near = False
        print("board: pen %s aff=%r" % (path, self.aff))

    def close(self):
        kindle.ev_close(self.fd)

    def norm(self):
        nx = (self.rx - self.xr[0]) / max(1, self.xr[1] - self.xr[0])
        ny = (self.ry - self.yr[0]) / max(1, self.yr[1] - self.yr[0])
        return nx, ny

    def fb(self):
        nx, ny = self.norm()
        a = self.aff or (self.fbw, 0, 0, 0, self.fbh, 0)
        return int(a[0] * nx + a[1] * ny + a[2]), int(a[3] * nx + a[4] * ny + a[5])

    def pressure(self):
        lo, hi = self.pr
        if hi <= lo:
            return 1.0
        return min(1.0, max(0.0, (self.p - lo) / (hi - lo)))

    def save_calibration(self, aff, raw, want):
        self.aff, self.calibrated = aff, True
        c = load_json(PEN_CONF)
        c["pen"] = {"aff": aff, "raw": [list(p) for p in raw], "want": [list(w) for w in want]}
        save_json(PEN_CONF, c)

    def read(self, timeout):
        """入力を 1 件読み、EV_SYN（1 回分そろった）なら True。無ければ None。"""
        ev = self.ev(timeout)
        if ev is None:
            return None
        if ev is True:
            return True
        t, c, v = ev
        if t == EV_ABS:
            if c == ABS_X:
                self.rx = v
            elif c == ABS_Y:
                self.ry = v
            elif c == ABS_PRESSURE:
                self.p = v
        elif t == EV_KEY:
            if c == BTN_TOUCH:
                self.touch = v != 0
            elif c == BTN_TOOL_RUBBER:
                self.rubber = v != 0
                self.near = v != 0 or self.near
            elif c == BTN_TOOL_PEN:
                self.near = v != 0
            elif c in (BTN_STYLUS, BTN_STYLUS2):
                self.side = v != 0
        return t == EV_SYN
