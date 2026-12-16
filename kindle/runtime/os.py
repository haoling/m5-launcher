# Kindle 用: 組み込みの os の代わりに読まれ、/sd/... のパスを run_app.py のデータの置き場に読み替える。
# （MicroPython では、組み込みの os と同じ名前の .py が sys.path にあればそちらが使われる）
import sys

_saved = sys.path[:]
sys.path.clear()
import os as _os  # noqa: E402  組み込みの os

sys.path.extend(_saved)


sd_map = None  # run_app.py が入れる（/sd/... → データの置き場）


def _sd(p):
    return sd_map(p) if sd_map else p


def listdir(p="."):
    return _os.listdir(_sd(p))


def ilistdir(p="."):
    return _os.ilistdir(_sd(p))


def stat(p):
    return _os.stat(_sd(p))


def mkdir(p):
    return _os.mkdir(_sd(p))


def rmdir(p):
    return _os.rmdir(_sd(p))


def remove(p):
    return _os.remove(_sd(p))


unlink = remove


def rename(a, b):
    return _os.rename(_sd(a), _sd(b))


def chdir(p):
    return _os.chdir(_sd(p))


getcwd = _os.getcwd
getenv = _os.getenv
def statvfs(p):
    return _os.statvfs(_sd(p))

sync = getattr(_os, "sync", lambda: None)
urandom = _os.urandom
system = getattr(_os, "system", None)
popen = getattr(_os, "popen", None)
sep = "/"
