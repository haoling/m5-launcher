# Kindle 用: network の代わり。Wi-Fi は Kindle 本体がつなぐので、いつも「つながっている」と答える。
# ifconfig() の IP は Kindle の ifconfig（busybox）の wlan0 から読む。
import os

STA_IF = 0
AP_IF = 1


def _ip():
    tmp = "/tmp/m5k-ip.txt"
    os.system("(ifconfig wlan0 || ip -4 addr show wlan0) >%s 2>/dev/null" % tmp)
    try:
        with open(tmp) as f:
            text = f.read()
        os.remove(tmp)
    except OSError:
        return "0.0.0.0"
    for tok in text.replace("addr:", " ").split():
        parts = tok.split("/")[0].split(".")
        if len(parts) == 4 and all(p.isdigit() for p in parts) and not tok.startswith("255.") and parts[0] != "0":
            return tok.split("/")[0]
    return "0.0.0.0"


class WLAN:
    PM_NONE = 0
    PM_PERFORMANCE = 1
    PM_POWERSAVE = 2

    def __init__(self, *_):
        pass

    def config(self, *a, **k):
        return None

    def active(self, *a):
        return True

    def isconnected(self):
        return True

    def connect(self, *a, **k):
        pass

    def disconnect(self):
        pass

    def status(self, *a):
        return 1010  # STAT_GOT_IP

    def ifconfig(self, *a):
        return (_ip(), "255.255.255.0", "0.0.0.0", "0.0.0.0")
