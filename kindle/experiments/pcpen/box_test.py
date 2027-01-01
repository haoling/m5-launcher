# Bluetooth の暗号が、Kindle 側（kindle/runtime/pcble.py）と Mac 側（M5PcPen --bt-test）で同じになるか。
#   python3 box_test.py <M5PcPen の実行ファイル>     # Mac で（CI の pcpen-mac.yml）。引数が無ければ Kindle 側だけ確かめる
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "runtime"))
import pcble  # noqa: E402

CODE, NK, NP = "0123456789ABCDEF", bytes(range(16)), bytes(range(100, 116))
TEXT = "I 5 1 " + "切り抜き x" * 20
psk = pcble.psk_of(CODE)
ks = pcble.hmac(psk, b"M5B1", NK, NP)
seal, op = pcble.Box(ks, b"P"), pcble.Box(ks, b"P")
want = [pcble.id_of(psk).hex()]
for _ in range(2):
    f = seal.seal(TEXT.encode())
    want.append(f.hex())
    assert op.open(f[:2], f[2:]) == TEXT.encode()
bad = bytearray(seal.seal(b"x"))
bad[2] ^= 1
assert op.open(bytes(bad[:2]), bytes(bad[2:])) is None
if len(sys.argv) > 1:
    got = subprocess.run([sys.argv[1], "--bt-test", "o123-4567 89ab-cdef", NK.hex(), NP.hex(), TEXT],
                         check=True, capture_output=True, text=True).stdout.split()
    assert got == want, (got, want)
print("ok")
