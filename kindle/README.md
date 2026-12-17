# Kindle 版（試作）

脱獄した Kindle（kindlehf: FW 5.16.3 以降、armhf）で、M5Paper 用のアプリを動かすための試作です。
方針: MicroPython の unix 版を Kindle 向けに静的リンクで作り、画面（FBInk）と入力（evdev）を C 拡張 `kindle` で足す。
この先、`M5`・`launcher` と同じ形のモジュールを載せて、アプリの `main.py` をそのまま動かすことを目指します。

## 作り方

```sh
sudo apt-get install gcc-arm-linux-gnueabihf   # Ubuntu の場合
kindle/build.sh                                # kindle/.build/out/micropython ができる
```

- FBInk と MicroPython（v1.27.0、`tools/mpy-cross-version.txt` に合わせる）は `build.sh` が GitHub から取ってきます。
- 静的リンクなので、Kindle の glibc（2.20）の版に左右されません。ただし DNS の名前解決（`socket.getaddrinfo`）は静的リンクでは使えません（通信が要るようになったら考える）。

## 動かし方（Hello）

```sh
scp kindle/.build/out/micropython kindle/hello/hello.py kindle/hello/run.sh root@<Kindle の IP>:/mnt/us/m5kindle/
ssh root@<Kindle の IP> sh /mnt/us/m5kindle/run.sh
```

文字と 16 段階の灰色の帯が出て、触った位置とページ送りボタンが画面に出れば成功です。ページ送りボタンを 2 回押すか、30 秒で終わり、Kindle のホームに戻ります。

## C 拡張 `kindle`

`cmodules/kindle/modkindle.c` の先頭のコメントを参照。Oasis（第 10 世代）の入力は、タッチが `/dev/input/event9`（cyttsp5_mt）、ページ送りが `/dev/input/event4`（gpio-keys、KEY_PAGEUP 104 / KEY_PAGEDOWN 109）。

## M5Paper 用のアプリを動かす

`runtime/` が、アプリから見える `M5` と `launcher` の代わりです。アプリの `main.py` は書き換えずに動きます（今は橋かけ・不等号パズル・ひるよる・クイーン置き・マインスイーパ・スリザーリンク・ブラックジャック・リーダー（EPUB・テキストを直接読む。本は `m5kindle/sd/books/` に置く）で確認）。

- `M5.Lcd`: C 拡張 `_lcd`（`cmodules/kindle/lcd.cpp`）が、M5GFX のスプライトに Kindle の画面の細かさで描き、FBInk で出す（Oasis は 1.75 倍、左右に 159 ドットの余白。下の「画面の細かさと字体」）
  - startWrite〜endWrite の外で描いたものは、次の `M5.update()` でまとめて出す
  - `gfx.epd_mode` の quality / text / fast / fastest は、FBInk の GC16 / GL16 / DU / A2 になる
- 入力: タッチ（event9）と、ページ送りボタン（上にある方 = BtnA = 前、下 = BtnC = 次。Oasis は上が KEY_PAGEDOWN）。BtnB（ダイヤルの押し込み）は無い
- `launcher.gfx` は M5Paper と同じファイル（`device/launcher/gfx.py`）をそのまま入れる。`home()`・`power_off()` は「アプリを終えて Kindle に戻る」
- `/sd/...` は `/mnt/us/m5kindle/sd/...` に読み替える（`runtime/os.py` と `run_app.py`）

```sh
kindle/build.sh
kindle/package.sh m5kindle.tar.gz hashi futoshiki
# Kindle で: cd /mnt/us && tar xzf m5kindle.tar.gz && sh m5kindle/run.sh hashi
```

PC（qemu-arm）でも、画面と入力の無い試験用の動き方で動かせる（`M5K_SIM=1`、`M5K_TAPS="x,y;x,y"` で触り、`M5K_SHOTS=<dir>` に画面を PGM で書く。`runtime/M5.py` の先頭を参照）。

注意: jobman（脱獄のジョブ管理）が動いていると、タッチを専有できず（EBUSY）、触っても届かない。

## 配り方と同期（本棚から起動する）

Kindle では独自のランチャーを持たず、Kindle の本棚をランチャーにします。アプリ 1 本ごとに「本」（スクリプトレット `/mnt/us/documents/m5k_<id>.sh`）を置き、開くとそのアプリが起動します。

- 配るアプリは、`apps/<id>/app.json` の `devices` に `"kindle"` があるものだけ（今は橋かけ・不等号パズル・ひるよる・クイーン置き・マインスイーパ・スリザーリンク・ブラックジャック・リーダー（EPUB・テキストを直接読む。本は `m5kindle/sd/books/` に置く））
- 実行環境は Pages の `kindle/` に載せる（CI の `kindle` ジョブが `build.sh` で micropython を作り、`tools/build_site.py --kindle-bin` が `kindle/files.txt` と中身を並べる）
- 同期アプリは `runtime/sync/main.py`（`sh run.sh sync`、本棚では「M5 アプリの同期」）。実行環境を新しくし、アプリを入れ替え、本を並べる。消えたアプリはファイルと本を消す（進み具合 `sd/` は残す）。取ってくるのは Kindle の `curl`（静的リンクの micropython は HTTPS と名前解決ができないため）
- 配信元は `sd/config/kindle.json` の `{"repo": "https://<user>.github.io/<repo>/"}` で変えられる

初回だけ、SSH で次を実行します（実行環境を `/mnt/us/m5kindle/` に入れて、同期アプリを起動する）。
`curl … | sh` のようにパイプで渡すと止まるので、いったん保存してから実行します。

```sh
curl -fsSL -o /tmp/install.sh https://haoling.github.io/m5-launcher/kindle/install.sh && sh /tmp/install.sh
```

### マージ前のビルドを試す（run ID から同期）

PR のビルドを、マージ前に Kindle で試せます。SSH で入って次を実行します（`runtime/sync-run.sh`）。

```sh
sh /mnt/us/m5kindle/sync-run.sh              # 使える run の一覧（run ID・日時・sha・ブランチ）
sh /mnt/us/m5kindle/sync-run.sh 12345678     # その run のビルドを入れる（run の URL でもよい）
sh /mnt/us/m5kindle/sync-run.sh main         # いつもの配信元（Pages）に戻す
```

- CI はどの run（PR も）でも、Kindle の実行環境を artifact `kindle-sync`、アプリを `site-sync` に入れて 14 日残します。artifact はトークンが無いと取れないので、受け取り箱の Worker が中継します（`/api/runs/<run ID>/kindle/…`・`/api/runs/<run ID>/apps/…`。M5Paper のアプリ同期と同じ仕組み）
- 中身は本棚の「M5 アプリの同期」と同じで、実行環境（`micropython`・`runtime/` など）もその run の版になります。画面にも出て、終わっても触るのを待たずに戻ります
- 切り替えはその 1 回だけです。本棚の「M5 アプリの同期」を開くと、いつもの配信元（Pages）の版に戻ります
- 受け取り箱の場所は `sd/config/inbox.json` の `server`（無ければ `https://m5-inbox.poko.be/`）
- `kindle-sync` はこの仕組みより後の run にしかありません。また `sync-run.sh` 自体は、この仕組みが Pages に載った後の同期で入ります

## 画面の細かさと字体

スプライトは Kindle の画面に合わせた大きさ（Oasis は 945x1680）で持ち、アプリの座標（540x960）を中で 1.75 倍して描く。
線・枠は論理座標の 1 ドットの太さ（2 ドット）、字は efont の代わりに Noto Sans JP のなめらかな字（`fonts/noto-21|28|42.vlw`、
`tools/make_kindle_fonts.py` で作る、JIS X 0208 の全部）で描く。縦書き用の `noto-<大きさ>v.vlw` があれば `M5.Lcd.FONTS.VerticalJA12/16/24`（番号 2000 + 大きさ）として見せ、リーダーは「縦書き」のフォントを選ぶと縦書きになる。字の幅・高さは論理座標で返す。字体が無ければ efont を拡大して描く。
DejaVu は近い大きさのものを伸び縮みさせて使う。

## 受け取り箱と本棚の本

- 受け取り箱（`apps/inbox`）も Kindle で動く。通信は `runtime/requests.py`（Kindle の curl に頼む）、Wi-Fi は Kindle 本体に任せる（`runtime/network.py`）。送信ページに出す名前は「Kindle」
- `sd/books/` にある本（EPUB・テキスト・.m5b）は、アプリを終えるたびに `runtime/kbooks.py` が本棚に 1 冊ずつ並べる（`/mnt/us/documents/m5kb_<目印>.sh`）。開くと `sh run.sh reader /sd/books/…` でリーダーがその本を開く。無くなった本は本棚からも消す

## ファイルサーバー

`apps/fileserver` も Kindle で動く。開いている間だけ Kindle の防火壁（iptables）で 80 番を開け、終わったら閉じる（`run_app.py`）。
画面に出る IP は `wlan0` から読む（`runtime/network.py`）。読み書きできるのは `m5kindle/sd/` の中（本は `/books` に置く）。

## 時計セイバー（スリープ画面の時計）

本棚の「時計セイバー（オン・オフ）」を開くたびに、スリープ画面に時計を出すかどうかが切り替わる（画面の下に「オン」「オフ」が 2.5 秒出る）。
「時計セイバーの設定」では、M5Paper の時計の設定画面と同じように、時計を描いて見せながら表示・配置・字体・背景などを選べ、オン・オフもできる（`apps/clock/clock_kindle.py`。Kindle では時計の `main.py` がこの設定画面になる）。
Kindle を再起動すると止まる（システムのファイルは書き換えない）。描くのは M5Paper の時計アプリ（`apps/clock`）の `clock_face` で、設定（`sd/config/clock.json`）と配置（`sd/config/clock_layouts.json`）も M5Paper と同じ形。

- `clocksaver.sh`: powerd のイベントを待ち、スクリーンセーバーに入ったら時計を描く。描いたらすぐ、次に描き直す時刻を RTC の `wakealarm`（rtc0・rtc1）に書いて自分で眠らせる（`echo mem > /sys/power/state`）。予定より前に起きたら電源ボタンとみなして Kindle に任せる。充電中は眠らせずに待つ。ログは `m5kindle/clocksaver.log`
- `runtime/clocksaver.py`: 常駐して描く係（FIFO で命令を受ける）。画面は Oasis の比率に合わせて 720x960（`M5K_LOGICAL`、1260x1680 に 1.75 倍）、入力は開かない（`M5K_NOINPUT`）
- 配置: 内蔵の配置は 540x960 で書いてあり、書き出すときに短い辺の向きだけ伸ばす（`clock_layouts._fit`）。余白が広すぎる 6 つ（標準・日付が上・大きく・横向き・横向き・日付が左・横向き・大きく）は文字盤を大きくした置き方にする（`clock_layouts.WIDE`）
- 言葉の字体: `tools/make_clock_fonts.py --scale 1.75 --out <kindle-fonts>/clock` で Kindle の細かさに作ったもの（`fonts/clock/`）。無ければアプリの字体を拡大して描く
- 背景画像は `sd/clock/` に、720x960（横向きの配置なら 960x720）で置く
- 天気（スマホの Gadgetbridge 経由）は使わない
- 試し方: `kindle/experiments/sleepclock-probe.sh`（方式を決めたときの実験）

## リモート接続（外から SSH）

Kindle を家以外の Wi-Fi（会社など）につないだまま、外から SSH で入れるようにする。Kindle から Cloudflare へ外向きにトンネルを張る（`runtime/remote.sh`、cloudflared の arm 版）。
本棚の「リモート接続 ON/OFF」を開くと切り替わり、オンの間はスクリーンセーバーに入らない（眠ると Wi-Fi が切れるため）。3 時間（`sd/config/remote.hours`）で自分でオフになる。会社の Wi-Fi が UDP を通さなくてもよいように `--protocol http2`（TCP 443）で張る。

- 本棚の「リモート接続 ON/OFF」は同期アプリが置く。cloudflared は初めてオンにしたときに落とす（SSH なら `sh /mnt/us/m5kindle/remote.sh setup` でも）
- トンネルのトークンは `m5kindle/sd/config/remote.token`（配信物には入れない）。SSH が無いときは、トークンだけを書いた `remote.token` というファイルを受け取り箱で送れば（`sd/books/` に届く）、オンにしたときにそこへ移す
- Cloudflare 側: トンネルの ingress は `ssh://localhost:22`。Access の SSH アプリで守り、無人の踏み台からは Service Token で `cloudflared access ssh` する
- ファイルサーバーは `ssh -L 8080:localhost:80` で通す
- ログは `m5kindle/remote.log`。再起動すれば止まる
