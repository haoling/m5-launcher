# Kindle の Bluetooth の調べもの

- `bt-probe.sh`: Oasis の Bluetooth まわりを読むだけの調査（`sh bt-probe.sh > /mnt/us/bt-probe.txt 2>&1`）。

はじめは Kindle を Bangle.js に見せかけて Android の Gadgetbridge とつなぐ試作（`gbpoc`、PC の疑似スマホ
`sim_phone`）がここにあったが、12-24 に Gadgetbridge をやめて自作の中継アプリ（`android/relay/`、
Kindle 側は `runtime/btrelay/`）にしたので外した。PC の通し試験は `kindle/experiments/btrelay/sim_relay.py`。
