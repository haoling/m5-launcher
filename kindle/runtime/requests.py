# Kindle 用: MicroPython の requests の代わり（受け取り箱などが使う）。
#
# 静的リンクの micropython は HTTPS も名前解決もできないので、Kindle の curl に頼む。
# 返事は一時ファイルに落としてから渡す（raw は読み出し用に開いたファイル）。流しながらは読まない。
import json
import os

_HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
TMP = os.getenv("M5K_TMP") or (_HERE.rsplit("/", 1)[0] + "/tmp")
_n = 0


def _q(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def _mkdir(p):
    try:
        os.mkdir(p)
    except OSError:
        pass


class Response:
    def __init__(self, status, headers, body_path):
        self.status_code = status
        self.headers = headers
        self._path = body_path
        self._raw = None

    @property
    def raw(self):
        if self._raw is None:
            self._raw = open(self._path, "rb")
        return self._raw

    @property
    def content(self):
        with open(self._path, "rb") as f:
            return f.read()

    @property
    def text(self):
        return self.content.decode()

    def json(self):
        return json.loads(self.content)

    def close(self):
        if self._raw is not None:
            self._raw.close()
            self._raw = None
        try:
            os.remove(self._path)
        except OSError:
            pass


def request(method, url, data=None, json=None, headers=None, timeout=None, **_):
    global _n
    import json as _json

    import netstat

    if netstat.on_lte():
        raise OSError(netstat.LTE_MESSAGE)

    _mkdir(TMP)
    _n += 1
    base = "%s/req%d" % (TMP, _n)
    cmd = ["curl", "-sS", "--connect-timeout", "20", "-X", _q(method), "-o", _q(base + ".body"), "-D", _q(base + ".hdr")]
    if timeout:  # 全体でかけてよい秒数
        cmd += ["--max-time", str(timeout)]
    h = dict(headers or {})
    if json is not None:
        data = _json.dumps(json).encode()
        h.setdefault("Content-Type", "application/json")
    if data is not None:
        if isinstance(data, str):
            data = data.encode()
        with open(base + ".req", "wb") as f:
            f.write(data)
        cmd += ["--data-binary", _q("@" + base + ".req")]
    for k, v in h.items():
        cmd += ["-H", _q("%s: %s" % (k, v))]
    cmd.append(_q(url))
    rc = os.system(" ".join(cmd))
    try:
        os.remove(base + ".req")
    except OSError:
        pass
    status, hdrs = 0, {}
    try:
        with open(base + ".hdr") as f:
            for line in f.read().split("\n"):
                line = line.strip()
                if line.startswith("HTTP/"):
                    parts = line.split()
                    status = int(parts[1]) if len(parts) > 1 else 0
                    hdrs = {}
                elif ":" in line:
                    k, v = line.split(":", 1)
                    hdrs[k.strip().lower()] = v.strip()
        os.remove(base + ".hdr")
    except OSError:
        pass
    if rc != 0 or not status:
        try:
            os.remove(base + ".body")
        except OSError:
            pass
        raise OSError("通信できません（curl %d）: %s" % (rc >> 8 if rc > 255 else rc, url))
    try:
        os.stat(base + ".body")
    except OSError:
        open(base + ".body", "wb").close()
    return Response(status, hdrs, base + ".body")


def get(url, **kw):
    return request("GET", url, **kw)


def post(url, **kw):
    return request("POST", url, **kw)


def put(url, **kw):
    return request("PUT", url, **kw)


def delete(url, **kw):
    return request("DELETE", url, **kw)
