# M5 中継（Android）

Wi-Fi の無いところで、Kindle（M5 ランチャー）がスマホ経由でネットにつながるようにするアプリ。
スマホはテザリングも、アプリを開く操作も要らない。最初に Kindle を登録したら、あとは置いたままでよい。

- Kindle は通信したいとき（見張りの curl が Wi-Fi の無いのに気づいたとき）だけ、Bluetooth でアドバタイズする
  （`kindle/runtime/btrelay`）。
- スマホは Kindle を「コンパニオン端末」として登録しておくので、Kindle が現れると OS がこのアプリを起こす。
  アプリは BLE の L2CAP（PSM `0x0085`）でつなぎ、Kindle に頼まれた相手先と TCP でつないでバイトを流す。
- Kindle は 10 分使わなければ自分から切る。スマホも Kindle が見えなくなって 3 分で終わる。

## 入れ方

1. Actions の「Android relay app」の artifact `m5-relay-apk` から `m5-relay.apk` を入れる（Android 10 以上）。
2. Kindle で `sh /mnt/us/m5kindle/runtime/btrelay/relay.sh start`（登録の間アドバタイズさせる）。
3. アプリで「Kindle を登録する」→ 出てきた `M5 Kindle xxxx` を選ぶ。
4. Kindle に `sd/config/btrelay.json`（中身は `{"enabled": true}`）を置くと、Wi-Fi が無いときにだけ自動で使う。
   `{"enabled": true, "even_on_wifi": true}` にすると、Wi-Fi がつながっていてもスマホ経由にする（試すときなど）。

## 中身

- `core/`: 中継の中身（`Mux.kt`、Android に依存しない）。`PcMain.kt` は PC で試す用。
- `app/`: 画面・常駐サービス・コンパニオン端末の受け口。
- 約束は [PROTOCOL.md](PROTOCOL.md)。PC での通しの試験は `kindle/experiments/btrelay/sim_relay.py`。
