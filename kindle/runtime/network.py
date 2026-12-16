# Kindle 用: network の代わり。Wi-Fi は Kindle 本体がつなぐので、いつも「つながっている」と答える。
STA_IF = 0
AP_IF = 1


class WLAN:
    def __init__(self, *_):
        pass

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
        return ("0.0.0.0", "0.0.0.0", "0.0.0.0", "0.0.0.0")
