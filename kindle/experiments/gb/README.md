# Kindle を Bangle.js に見せかけて Gadgetbridge とつながる試作

外で Wi-Fi（テザリング）を使わずに、Android の Gadgetbridge 経由で HTTPS を取ってきてもらう・
スマホからの通知を受け取るための試作です。M5 の `device/launcher/phone.py` と同じやり取り
（Nordic UART Service に 1 行ずつ）を、Kindle では Bluetooth チップを HCI で直接動かしてします。

- `gbpoc.py`: HCI（UART の H4）と、ペリフェラルとしての最小の ATT サーバー（GAP と NUS だけ）、
  Gadgetbridge の行の読み書き。MicroPython の unix 版（Kindle のランチャーと同じもの）でも CPython でも動きます。
  ペアリングはしません（頼まれたら「対応していない」と返す）。
- `gbpoc.sh`: Kindle で動かす包み。
  - Oasis 3 など Broadcom（`/dev/ttymxc2`）: Amazon の `bsa_server` にチップを温めて（ファームを書き込んで）もらってから
    止め、2M baud・RTS/CTS で引き継ぎます。終わったら `btd` を戻し、チップの電源を切ります。
  - Colorsoft など MediaTek（`/dev/stpbt`）: 純正の `btmanagerd`・`acsbtfd` を upstart で止めて開きます
    （`wmt_cli bluetooth on` も）。終わったらその 2 つを起こし直します。Wi-Fi と共用の `wmt_service` などには触りません。
- `bt-probe.sh`: Oasis の Bluetooth まわりを読むだけの調査。
- `sim_phone.py`: PC で試す疑似スマホ。Bumble の仮想コントローラーを pty に出して `gbpoc.py` に渡し、
  もう 1 台で Gadgetbridge のふりをします（`\n` の前の 1 字を捨てる、20 バイトずつ書く、
  応答に `\xHH`・8 進・生の Latin-1 を混ぜる、など）。

## PC で試す

```
pip install bumble==0.0.236
python3 sim_phone.py python3                       # CPython で
python3 sim_phone.py "micropython -X heapsize=32M"  # MicroPython の unix 版で
```

ケースは ascii（`\uXXXX` の JSON）・latin1（charset の無い UTF-8 の日本語と絵文字）・long（日本語 2 万字、
通信路上 12 万バイト）・err・notify（スマホから通知を送り込む）。CPython・MicroPython とも全部通ります。

## Kindle で試す

1. `sh bt-probe.sh > /mnt/us/bt-probe.txt 2>&1`（読むだけ）
2. スマホの Gadgetbridge で、前に追加した M5 の Bangle.js があれば、そのまま残してかまいません（名前が違う別の端末になります）。
3. SSH で `sh gbpoc.sh hello 120`。Gadgetbridge の「＋」で `Bangle.js xxxx` が見えるか、追加してつながるかを見ます。
   つながると、スマホからの通知（`GB({"t":"notify",...})`）が届けばログに出ます。
4. 追加した端末の設定で「インターネットを許可」をオンにして、`sh gbpoc.sh http https://... 120`。

ログは `/mnt/us/gbpoc.log` にも残ります。動かしている間は純正の Bluetooth（オーディオブックなど）は使えず、
終わると純正の Bluetooth はオフになります。

## わかっていること・まだのこと

- やり取り（行末は `\r\n`、`GB(` で始まらない行は無視、時刻は `setTime(...)`）は M5 で実機の Gadgetbridge と確認済み。
- Oasis 3（Broadcom、`/dev/ttymxc2`、2M baud）のチップの起こし方は kindle-hid-passthrough の記録をもとにしました。
  そちらは GPL-3.0-or-later なので、コードは写さず、事実だけを使って書いています。
- 未確認: 実機のチップがペリフェラル（アドバタイズ・接続を受ける）として動くか、スリープ復帰後、電池への影響。
- Kindle がスリープするとチップも止まるので、つながっていられるのは起きている間だけの見込みです。
