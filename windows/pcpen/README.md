# PC に書く（Windows 側）

Kindle Scribe のペンで、Windows PC の画面に直接書き込むための PC 側のアプリ（`M5PcPen.exe`）。
Kindle 側はアプリ「PC に書く」（`apps/pcpen`）。

- 画面の上に透明な層（いちばん手前・マウスを素通りさせる窓）を出し、Scribe から来た線をそこに描く
- ペンを浮かせている間は、ペンの位置に丸い印を出す
- Kindle で［映す］がオンなら、画面を撮って白黒の JPEG で送る（この層とマウスの矢印は写らない）。小さな変化（文字のカーソルの点滅など）では送らない
- 通知領域のペンの印を右クリック: 書く画面（モニター）の選択、線を全部消す、線を見せる・隠す、終わる
- Windows 10 / 11 に最初から入っている .NET Framework 4.8 で動く（インストール不要）
- Pages の `pcpen/M5PcPen.exe` で配る（`web/pcpen.html` に使い方）。PR のビルドは artifact `m5pcpen-exe`

## 作り方

```sh
dotnet build -c Release windows/pcpen/PcPen.csproj   # bin/Release/net48/M5PcPen.exe
```

Linux でも作れる（Ubuntu の `dotnet-sdk-8.0` で可。参照アセンブリは NuGet から取る）。

## Windows が無いときの試験

`fake_pc.py` が PC 役をする（名乗りを流し、受け取った行を表示して、線を PNG に描く）。
Kindle 側は qemu の模擬環境（`M5K_SIM=1`）で動かせる。模擬環境ではペンが無いので指（`M5K_TAPS` の `h`）で書く。

```sh
python3 windows/pcpen/fake_pc.py --to 127.0.0.1 --seconds 30 --png /tmp/pc.png &
M5K_SIM=1 M5K_SCREEN=2480x1860@300 M5K_FONTS=<字体> M5K_TAPS="w4;h200,400,1,600,600;w2;47,30" \
  qemu-arm <micropython> -X heapsize=64M kindle/runtime/run_app.py apps/pcpen /tmp/sd
```

## やりとり

- PC は 1 秒ごとに UDP 47330 番へ `M5PCPEN 1 <TCP の番号> <画面の幅> <高さ> <PC の名前>` を流す
  （255.255.255.255 と、各ネットワークのブロードキャスト番地）。Kindle はアプリの間だけ iptables で 47330 番を開けて聞く
- Kindle が PC の TCP 47331 番につなぐ。1 行 1 命令（UTF-8、`\n` 区切り）。座標は PC の画面の左上 0・右下 10000

Kindle → PC

| 行 | 意味 |
|---|---|
| `H <名前>` | 名乗り |
| `Z` | 線を全部捨てる（つないだ直後。続けて全部送り直す） |
| `B <番号> <色> <太さ>` | 線を始める。色 0 黒・1 赤・2 青・3 蛍光（黄の半透明）、太さ 0〜2 |
| `P <x> <y> <筆圧> ...` | 点（3 つ組をいくつでも）。筆圧も 0〜10000 |
| `E` | 線を終える |
| `X <番号>...` / `R <番号>...` | 線を隠す（消しゴム・戻す・全消し）/ また見せる（戻す） |
| `O <x> <y> <モード> <色>` | ペンの位置の印。モード 0 消す・1 ペン・2 消しゴム |
| `V 0` / `V 1` | 線を隠す / 見せる |
| `N` | 生きている（3 秒ごと。PC は 15 秒来なければ切れたとみなす） |
| `W 0` / `W 1` | PC のダウンロードフォルダに PNG で保存（0 線だけ・背景透明 / 1 線と画面） |
| `G <幅> <高さ> <必ず> <カラー>` | 画面の絵が欲しい（その大きさで）。PC は前に送ったときから変わっていれば（必ず が 1 なら必ず）返す。カラー が 1 なら色のまま（Colorsoft） |

PC → Kindle

| 行 | 意味 |
|---|---|
| `S <幅> <高さ> <名前>` | 画面の大きさ（つないだとき・モニターを選び直したとき）。Kindle は枠の形を合わせる |
| `C` | PC のメニューで「線を全部消す」を押した（Kindle が全部隠す。戻せる） |
| `K <ファイル名>` | 保存した（失敗なら「（失敗: …）」） |
| `I <バイト数>` | 続けてその長さの画面の JPEG（白黒）。Kindle は枠に映し、白と黒だけにして（ディザ）その上に線を描く |

線は Kindle が持ち、消す・戻すも Kindle が決めて送る（PC は言われたとおりに描くだけ）。

## Bluetooth（ブラウザのブックマークレット、Chrome の Web Bluetooth）

- Kindle が BLE のペリフェラル「M5 PC Pen xxxx」になる（`kindle/runtime/gb/gblink.py`。Nordic UART Service
  `6e400001-b5a3-f393-e0a9-e50e24dcca9e`）。チップは `kindle/runtime/gb/btchip.sh` で純正から借りる
- 行は上と同じ。Kindle → ブラウザは TX（`…0003`）の通知、ブラウザ → Kindle は RX（`…0002`）への書き込み（応答なし、180 バイトずつ。だめなら 20）
- ブラウザがつないで通知を購読したら、Kindle は `H` を送って線を全部送り直す（中継の `J` が増えたときと同じ）
- 画面の絵は `I <バイト数>` に続けて JPEG。Bluetooth は遅いので、Kindle は 15 秒に 1 回、半分の大きさで `G` を送る
- 試験は Bumble の仮想コントローラー（pty）で Kindle の模擬につなぐ（`kindle/experiments/pcpen/ble_sim.py`）
