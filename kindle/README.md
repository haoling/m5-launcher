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

`runtime/` が、アプリから見える `M5` と `launcher` の代わりです。アプリの `main.py` は書き換えずに動きます（今は橋かけ・不等号パズル・ひるよる・クイーン置き・マインスイーパ・スリザーリンク・カラースリザーリンク（Colorsoft だけ）・ブラックジャック・リーダー（EPUB・テキストを直接読む。本は `m5kindle/sd/books/` に置く）で確認）。

- `M5.Lcd`: C 拡張 `_lcd`（`cmodules/kindle/lcd.cpp`）が、M5GFX のスプライトに Kindle の画面の細かさで描き、FBInk で出す（Oasis は 1.75 倍、左右に 159 ドットの余白。下の「画面の細かさと字体」）
  - startWrite〜endWrite の外で描いたものは、次の `M5.update()` でまとめて出す
  - `gfx.epd_mode` の quality / text / fast / fastest は、FBInk の GC16 / GL16 / DU / A2 になる
- 入力: タッチ（event9）と、ページ送りボタン（上にある方 = BtnA = 前、下 = BtnC = 次。Oasis は上が KEY_PAGEDOWN）。BtnB（ダイヤルの押し込み）は無い
- 入力の場所は `/proc/bus/input/devices` から探す（タッチ = ABS_MT_POSITION_X を持つもの、ページ送り = 仮想でないもので KEY_PAGEUP/DOWN を持つもの）。
  Oasis はタッチ event9（cyttsp5_mt）・ボタン event4、Colorsoft（FW 5.20）はタッチ event1（pt_mt）でボタン無し（タッチだけで動かす）。
  タッチの向きがずれる機種は `sd/config/input.json` に `{"touch": "swap,invx,invy"}`（要るものだけ）。環境変数 `M5K_TOUCH`・`M5K_KEYS` で決め打ちもできる
- `launcher.gfx` は M5Paper と同じファイル（`device/launcher/gfx.py`）をそのまま入れる。`home()`・`power_off()` は「アプリを終えて Kindle に戻る」
- `/sd/...` は `/mnt/us/m5kindle/sd/...` に読み替える（`runtime/os.py` と `run_app.py`）

```sh
kindle/build.sh
kindle/package.sh m5kindle.tar.gz hashi futoshiki
# Kindle で: cd /mnt/us && tar xzf m5kindle.tar.gz && sh m5kindle/run.sh hashi
```

PC（qemu-arm）でも、画面と入力の無い試験用の動き方で動かせる（`M5K_SIM=1`、`M5K_TAPS="x,y;x,y"` で触り、`M5K_SHOTS=<dir>` に画面を PGM で書く。`runtime/M5.py` の先頭を参照）。

注意: jobman（脱獄のジョブ管理）が動いていると、タッチを専有できず（EBUSY）、触っても届かない。

## M5 ランチャー

本棚には「M5 ランチャー」（スクリプトレット `/mnt/us/documents/m5k_home.sh`）だけを置きます。開くと Kindle のホームを止めて、
M5 ランチャー（`runtime/home.py`）が画面を占有します。「Kindle に戻る」を押すまで Kindle のホームは出ません。

- ヘッダーに時刻・通信（Wi-Fi / LTE とアンテナ 5 本、`runtime/netstat.py`）・電池を出し、1 分ごとに描き直す。時差は時計と同じ `sd/config/launcher.json` の `utc_offset`（省略時 9）。「Kindle に戻る」を押すと、ボタンが反転して「Kindle に戻っています…」を出してから終える
- 画面は Oasis の比率に合わせて 720x960（1.75 倍で 1260x1680）。タイル（列と行の数は画面の物理的な大きさ＝ドット数 ÷ dpi から決める。幅およそ 0.7 インチで、Oasis・Colorsoft は 6 x 6。dpi は FBInk が機種から決めた値 `kindle.fb_dpi()`、分からなければ 300）にアプリ・時計セイバー（開くと設定画面で、オン・オフもそこで。タイルにオン・オフを出す）・
  アプリの同期・リモート接続（触るとオン・オフ）を並べる。1 ページに入りきらなければページを分ける（ページ送りボタンでも）
- 要らないタイルは隠せる。どれかのタイルを長押し（0.8 秒）すると「触ると隠す・出す」画面になり、隠したものも含めて全部並ぶ。触ると「表示」「隠す」が切り替わる。
  もう一度長押しするか「おわる」で戻る。並び順と非表示は M5Paper と同じ `sd/config/apps.json`（下の「アプリの並び順と非表示」と同じ形。アプリ以外のタイルの id は `picsaver`・`remote`・`sync`）に端末ごとに覚え、同期しても残る。
  ファイルを手で書き換えれば並び順も変えられる。「アプリの同期」は隠せない（`apps.json` で隠しても出す）。`app.json` の `"hidden": true` も M5Paper と同じく、初めて並べるときに隠す
- アプリは同じプロセスの中で動かし（`run_app.run`）、終わったら（`launcher.home()`・例外でも）ランチャーに戻る。アプリの画面は今までどおり 540x960
- 止め方（`run.sh`）: KOReader の既定と同じく、ステータスバー（pillow）を無効にして、ウィンドウ管理（awesome）を SIGSTOP する。
  Kindle の Java（cvm）とホーム（KPPMainApp）は止めない（戻るのが速い。メモリは実機で 175MB ほど空いていて足りる）。
  ランチャーの間は、使わない裏方（KOReader の TOGGLED_SERVICES と同じ stored・webreader・kfxreader・kfxview・todo・tmd・rcm・archive・scanner・statusbar）を
  止め（RAM が 700MB 以上の機種＝Colorsoft では止めない。戻った直後に起き直す負荷で純正のコミックが遅くなるため）、USB の管理（volumd）を SIGSTOP する（USB をつないでも `/mnt/us` が外れないように）。「Kindle に戻る」で全部元に戻す
- LTE でつながっている間（`com.lab126.cmd activeInterface` が `wan`）は、自作のアプリから通信しない。`run.sh` が PATH の先頭に見張りの `curl`
  （`/var/tmp/m5k-bin/curl`。LTE なら終了コード 7 で断る）を置き、`requests.py`・同期アプリは `netstat.on_lte()` で先に断る。リモート接続は LTE ではオンにせず、
  オンの間に LTE に切り替わったら 1 分以内に止める。ヘッダーの LTE はアンテナを出さない
- 電源ボタンでスリープから戻ると、Kindle のスクリーンセーバー（や時計セイバー）の絵が残るので、`run.sh` が powerd の
  `outOfScreenSaver` を待って `/var/tmp/m5k-wake` に時刻を書き、`M5.py` が 1 秒後に画面全体を出し直す
- M5Paper のランチャーにある、起動を速くする・メモリを節約する仕掛け（タイルのキャッシュ、待ち時間の先読み、眠る nap）は持たない
- 本はリーダーの中で選ぶ（`sd/books/`）。前の版が本棚に並べたアプリごと・本ごとの本（`m5k_*.sh`・`m5kb_*.sh`）は、同期アプリが片づける
- SSH から `sh /mnt/us/m5kindle/run.sh <アプリ>` で 1 本だけ動かすこともできる（ランチャーが動いている間は断る）

## 配り方と同期

- 配るアプリは、`apps/<id>/app.json` の `devices` に `"kindle"` があるものだけ（今は橋かけ・不等号パズル・ひるよる・クイーン置き・マインスイーパ・スリザーリンク・カラースリザーリンク（Colorsoft だけ）・ブラックジャック・リーダー（EPUB・テキストを直接読む。本は `m5kindle/sd/books/` に置く））
- 実行環境は Pages の `kindle/` に載せる（CI の `kindle` ジョブが `build.sh` で micropython を作り、`tools/build_site.py --kindle-bin` が `kindle/files.txt` と中身を並べる）
- 同期アプリは `runtime/sync/main.py`（`sh run.sh sync`、ランチャーでは「アプリの同期」）。実行環境を新しくし、アプリを入れ替え、名前・並び順を `installed.json` に書く。実行環境が変わったら、ランチャーが自分を読み直す。消えたアプリはファイルを消す（進み具合 `sd/` は残す）。取ってくるのは Kindle の `curl`（静的リンクの micropython は HTTPS と名前解決ができないため）
- ほかの配信元から入れたアプリ（`installed.json` で `"src"` を持つもの）は、同期アプリは消さない。そのうち `"kindle": {"sync": "<ファイル>"}` を持つものは、公開のアプリを入れた後に `sync(ctx)` を呼ぶ（`ctx` は同期アプリの関数一式。画面への出し方・取り方・確かめ方を共通にできる）。非公開のアプリを別の配信元から足すための口
- `micropython` とシェルスクリプト（`run.sh`・常駐する `clocksaver.sh`）は、`/var/tmp`（tmpfs）に写してから動かす（`runtime/mp.sh`）。`/mnt/us` は vfat に Kindle の FUSE を重ねたもので、動いている実行ファイルを同期が置き換えると「Bus error」で落ちるため（KOReader も同じことをしている。koreader/koreader#4602）
- 配信元は `sd/config/kindle.json` の `{"repo": "https://<user>.github.io/<repo>/"}` で変えられる

初回は、SSH が無くても入れられます。`kindle/m5k_install.sh`（Pages の `kindle/m5k_install.sh`、トップページの「Kindle に入れる」から落とせる）を
USB で Kindle の `documents/` に置き、本棚の「M5 ランチャーを入れる」を開くと、下の install.sh を実行します（jobman は要らない）。

SSH なら次を実行します（実行環境を `/mnt/us/m5kindle/` に入れて、同期アプリを起動する）。
`curl … | sh` のようにパイプで渡すと止まるので、いったん保存してから実行します。

```sh
curl -fsSL -o /tmp/install.sh https://haoling.github.io/m5-launcher/kindle/install.sh && sh /tmp/install.sh
```

### マージ前のビルドを試す（run ID から同期）

PR のビルドを、マージ前に Kindle で試せます。SSH で入って次を実行します（`runtime/sync-run.sh`）。

```sh
sh /mnt/us/m5kindle/sync-run.sh              # 使える run の一覧（run ID・日時・sha・ブランチ）
sh /mnt/us/m5kindle/sync-run.sh 12345678     # その run のビルドを入れる（run の URL でもよい）
sh /mnt/us/m5kindle/sync-run.sh 194          # PR 番号（#194 や PR の URL でもよい）。その PR の最新のコミットのビルド
sh /mnt/us/m5kindle/sync-run.sh main         # いつもの配信元（Pages）に戻す
```

- CI はどの run（PR も）でも、Kindle の実行環境を artifact `kindle-sync`、アプリを `site-sync` に入れて 14 日残します。artifact はトークンが無いと取れないので、受け取り箱の Worker が中継します（`/api/runs/<run ID>/kindle/…`・`/api/runs/<run ID>/apps/…`。M5Paper のアプリ同期と同じ仕組み）
- 中身はランチャーの「アプリの同期」と同じで、実行環境（`micropython`・`runtime/` など）もその run の版になります。画面にも出て、終わっても触るのを待たずに戻ります
- 切り替えはその 1 回だけです。ランチャーの「アプリの同期」を開くと、いつもの配信元（Pages）の版に戻ります
- PR 番号は GitHub の API（トークンなし）で PR の最新のコミットを調べ、受け取り箱の run の一覧から同じコミットのものを選びます。ビルドが終わっていない・失敗したときは一覧に無いので止まります。1000000 以上の数字は run ID とみなします
- 受け取り箱の場所は `sd/config/inbox.json` の `server`（無ければ `https://m5-inbox.poko.be/`）
- `kindle-sync` はこの仕組みより後の run にしかありません。また `sync-run.sh` 自体は、この仕組みが Pages に載った後の同期で入ります

## 画面の細かさと字体

スプライトは Kindle の画面に合わせた大きさ（Oasis は 945x1680）で持ち、アプリの座標（540x960）を中で 1.75 倍して描く。
線・枠は論理座標の 1 ドットの太さ（2 ドット）、字は efont の代わりに Noto Sans JP のなめらかな字（`fonts/noto-21|28|42.vlw`、
`tools/make_kindle_fonts.py` で作る、JIS X 0208・0213 の字。U+FFFF まで）で描く。縦書き用の `noto-<大きさ>v.vlw` があれば `M5.Lcd.FONTS.VerticalJA12/16/24`（番号 2000 + 大きさ）として見せ、リーダーは「縦書き」のフォントを選ぶと縦書きになる。明朝（Noto Serif JP）の `serif-42.vlw`・`serif-42v.vlw` があれば `SerifJA24`・`VerticalSerifJA24`（番号 6000 + 24、6000 + 2024）として見せる。太字の `noto-42b`・`serif-42b`（縦書き用は最後に `v`）は `BoldJA24`・`SerifBoldJA24` と、頭に `Vertical` を付けたもの（番号はさらに 10000 を足す）。どちらもマンガアプリの小説が使う。字の幅・高さは論理座標で返す。字体が無ければ efont を拡大して描く。
DejaVu は近い大きさのものを伸び縮みさせて使う。

### 拡大しないで描く（Kindle 専用のアプリ）

M5Paper と共用しないアプリは、1.75 倍の拡大を使わずに、画面いっぱいに画面のドットどおり描けます。

- `M5.set_logical(632, 840)`: 論理座標の 1 ドットが画面のちょうど 2 ドット（1264x1680、余白なし）。線や図形の太さがそろい、字の置き場所も端数が出ない。
  `M5.set_logical(1264, 1680)` なら 1 ドットずつ
- 字は `M5.Lcd.setFont(M5.Lcd.FONTS.Dot42)`（ほかに `Dot28`・`Dot21`）。画面で 42 / 28 / 21 ドットの大きさの字を、伸び縮みさせずに描く。
  `EFontJA24` などは論理座標の倍率に合わせて伸び縮みさせるので、1.75 倍でない画面では縁が少しぎざぎざになる。
  幅・高さ（`textWidth`・`fontHeight`）はどちらも論理座標で返す。字体が無いとき・前の版の実行環境では `Dot42` などが無いので、
  `getattr(M5.Lcd.FONTS, "Dot42", M5.Lcd.FONTS.EFontJA24)` のようにする
- `_lcd.has_glyph(文字コード)` は、今の字体にその字があるか。無い字は四角い枠で描かれるので、先に調べて別の字にできる
- 画像は `_lcd.jpg_load`・`_lcd.jpg_draw`（JPEG）が画面のドットで描く
- `M5.Touch.presses` は触った回数の通し番号。描いている間に触って離したタップも数えるので、連打を取りこぼさない
- `_lcd.dither()` はスプライト全体を白黒 2 値（ディザ）にする。灰色の絵も DU / A2 の速い書き換えで出せる（マンガの高速ページめくり）
- アプリを終わるときは、ランチャーが大きさを元に戻す
- 手書き（`apps/inknote`）: `_lcd.ink(pts, color, mode)` は int16 の並び（x, y, 半径の 4 倍）を、スプライトの回転なしのドットに
  太さの変わる線として描く（ぼかさないので白黒のまま、次の flush を A2 / DU にできる）。`_lcd.ink_fill` は矩形を塗る。
  `_lcd.view_xy(fx, fy)` は fb のドットをスプライトのドットに（ペンの座標）、`_lcd.fb_xy` はその逆。`_lcd.geom()` は
  (スプライトの幅, 高さ, 論理座標の幅, 高さ)。`_lcd.save_jpg(パス, x, y, w, h, 品質)` はスプライトの矩形を JPEG に書く
  `_lcd.snap_save(slot=0)`・`snap_restore(x, y, w, h, mode=4, slot=0)`・`snap_free(slot=0)` はスプライト全体の控え（2 つまで）と、その矩形の書き戻し（図形の下書きを消す）

## 受け取り箱と本

- 受け取り箱（`apps/inbox`）も Kindle で動く。通信は `runtime/requests.py`（Kindle の curl に頼む）、Wi-Fi は Kindle 本体に任せる（`runtime/network.py`）。送信ページに出す名前は「Kindle」
- 受け取った本は `sd/books/` に入り、リーダーの本の一覧に出る（本棚には並べない）

## ファイルサーバー

`apps/fileserver` も Kindle で動く。開いている間だけ Kindle の防火壁（iptables）で 80 番を開け、終わったら閉じる（`run_app.py`）。
画面に出る IP は `wlan0` から読む（`runtime/network.py`）。読み書きできるのは `m5kindle/sd/` の中（本は `/books` に置く）。

## 時計セイバー（スリープ画面の時計）

ランチャーの「時計セイバー」を開くと設定画面になり、そこでスリープ画面に時計を出すかどうかも切り替える（ランチャーのタイルに「オン」「オフ」が出る）。
設定画面では、M5Paper の時計の設定画面と同じように、時計を描いて見せながら表示・配置・字体・背景などを選べ、オン・オフもできる（`apps/clock/clock_kindle.py`。Kindle では時計の `main.py` がこの設定画面になる）。
Kindle を再起動すると止まる（システムのファイルは書き換えない）。描くのは M5Paper の時計アプリ（`apps/clock`）の `clock_face` で、設定（`sd/config/clock.json`）と配置（`sd/config/clock_layouts.json`）も M5Paper と同じ形。

- `clocksaver.sh`: powerd のイベントを待ち、スクリーンセーバーに入ったら時計を描く。描いたらすぐ、次に描き直す時刻を RTC の `wakealarm`（rtc0・rtc1）に書いて自分で眠らせる（`echo mem > /sys/power/state`）。予定より前に起きたら電源ボタンとみなして Kindle に任せる。充電中は眠らせずに待つ。ログは `m5kindle/clocksaver.log`
- 描くのは M5 ランチャー（かアプリ。`run.sh`）が動いているときだけ。Kindle 本来の画面（ホーム・本）から眠ったときは、Kindle のスリープ画面（本の表紙など）に任せる。描く前に、Kindle が自分のスリープ画面を描き終わる（`/dev/fb0` が変わらなくなる）のを待つ。どちらも `runtime/saver.sh`（画像セイバーと共通）
- `runtime/clocksaver.py`: 常駐して描く係（FIFO で命令を受ける）。画面は Oasis の比率に合わせて 720x960（`M5K_LOGICAL`、1260x1680 に 1.75 倍）、入力は開かない（`M5K_NOINPUT`）
- 配置: 内蔵の配置は 540x960 で書いてあり、書き出すときに短い辺の向きだけ伸ばす（`clock_layouts._fit`）。余白が広すぎる 6 つ（標準・日付が上・大きく・横向き・横向き・日付が左・横向き・大きく）は文字盤を大きくした置き方にする（`clock_layouts.WIDE`）
- 言葉の字体: `tools/make_clock_fonts.py --scale 1.75 --out <kindle-fonts>/clock` で Kindle の細かさに作ったもの（`fonts/clock/`）。無ければアプリの字体を拡大して描く
- 背景画像は `sd/clock/` に、720x960（横向きの配置なら 960x720）で置く
- 天気: `sd/config/phone.json` に url を書いておくと（M5 の時計と同じ JSON。ルートの README の「時計」の天気を参照）、
  描いたあとに 1 時間ごと取ってきて、日付のそばに出す（`runtime/gb/weather.sh`）。Wi-Fi がつながっていれば curl で、
  つながっていなければスマホの中継アプリ経由で取る（下の「スマホ経由の通信」）。取れなかったら 15 分あけて試す。
  時計の設定で天気を消していれば取らない
- 試し方: `kindle/experiments/sleepclock-probe.sh`（方式を決めたときの実験）

## スマホ経由の通信（`runtime/btrelay/`）

Wi-Fi の無いところで、自作の Android アプリ「M5 中継」（`android/relay/`）経由でネットにつなぐ。
`sd/config/btrelay.json`（`{"enabled": true}`）を置くと、見張りの curl が Wi-Fi の無いときだけ
`relay.sh ensure` で係（`relayd.py`）を起こし、`127.0.0.1:8118` のプロキシを使う。`"even_on_wifi": true` なら Wi-Fi でも使う。
ランチャーを開いたときと、スリープから起きたときにも係を起こしておく（通信するころにはスマホとつながっているように）。

- つなぎ: 見つけて起こすのは BLE のアドバタイズ。つなぐのは普通の Bluetooth の RFCOMM（SPP、`classic.py`、ペアリングなし）、だめなら BLE の L2CAP（PSM 0x0085、`coc.py`）。HCI は `runtime/gb/gblink.py`・`btchip.sh`（純正の Bluetooth は止めたまま）
- アドレスは公開アドレスから決まる固定のランダムアドレス（`fa:…` など）。起きている間はつなぎっぱなし（使っていない間は接続の間隔を長くして電池を食わない）、スリープ中に 1 分使わなければ係は終わる。ログは `btrelay.log`
- 約束は `android/relay/PROTOCOL.md`、PC の通し試験は `kindle/experiments/btrelay/sim_relay.py`

## 画像セイバー（スリープ画面に画像をランダムに）

ランチャーの「画像セイバー」を触るとオン・オフが切り替わる（タイルに「オン」「オフ」が出る）。オンの間、スリープ（スクリーンセーバー）に入るたびに
`m5kindle/sd/saver/` の画像（JPEG・PNG・BMP、フォルダの直下だけ）から 1 枚をランダムに選んで画面いっぱいに出す（縦横比はそのまま、余りは白。前回と同じものは続けて出さない）。
時計セイバーとは排他で、片方をオンにするともう片方は止まる。時計と違って途中で起きて描き直さず、電池の表示もない（描いたら眠るのは Kindle に任せる）。
ランチャーが動いていないとき（Kindle 本来の画面から眠ったとき）は描かない（`runtime/saver.sh` の判定。時計セイバーと共通）。Kindle を再起動すると止まる。

- `picsaver.sh`: powerd の `goingToScreenSaver` を待ち、Kindle が自分のスリープ画面を描き終わるのを待ってから `runtime/picsaver.py` を起動して 1 枚描く。ログは `m5kindle/picsaver.log`。SSH から `sh picsaver.sh show` で今すぐ 1 枚描ける
- `runtime/picsaver.py`: JPEG は libjpeg（マンガと同じ `_lcd.jpg_load`）で画面の細かさ（1260x1680）のまま描く。PNG・BMP は 720x960 の座標で描くので少し粗い（写真は JPEG がおすすめ）。読めない画像は飛ばして別のものを試す
- 前に出した画像の名前は `sd/config/picsaver.last`

## リモート接続（外から SSH）

Kindle を家以外の Wi-Fi（会社など）につないだまま、外から SSH で入れるようにする。Kindle から Cloudflare へ外向きにトンネルを張る（`runtime/remote.sh`、cloudflared の arm 版）。
ランチャーの「リモート接続」を触ると切り替わり、オンの間はスクリーンセーバーに入らない（眠ると Wi-Fi が切れるため）。3 時間（`sd/config/remote.hours`）で自分でオフになる。会社の Wi-Fi が UDP を通さなくてもよいように `--protocol http2`（TCP 443）で張る。

- cloudflared は初めてオンにしたときに落とす（SSH なら `sh /mnt/us/m5kindle/remote.sh setup` でも）
- トンネルのトークンは `m5kindle/sd/config/remote.token`（配信物には入れない）。SSH が無いときは、トークンだけを書いた `remote.token` というファイルを受け取り箱で送れば（`sd/books/` に届く）、オンにしたときにそこへ移す
- Cloudflare 側: トンネルの ingress は `ssh://localhost:22`。Access の SSH アプリで守り、無人の踏み台からは Service Token で `cloudflared access ssh` する
- ファイルサーバーは `ssh -L 8080:localhost:80` で通す
- SSH サーバーは同梱の dropbear（`bin/dropbearmulti`、`kindle/build-dropbear.sh` で musl の静的リンクで作る）を `127.0.0.1:22` だけで起動する。jobman・USBNetLite は要らない
  （22 番がもう開いていれば自分では起動しない）。鍵だけで入れる（パスワード不可）。scp は `scp -O`（SFTP は無い）
- 鍵は `m5kindle/sd/config/ssh/`（`authorized_keys`・`dropbear_*_host_key`）。無ければ初めてオンにしたときに jobman（`/mnt/us/jobman/ssh/etc/dropbear/`）や USBNetLite の鍵を写すので、
  同じ鍵で入れて指紋も変わらない。鍵を足すときは公開鍵を書いた `authorized_keys` というファイルを受け取り箱で送る（オンにしたときに足す）
- ログは `m5kindle/remote.log`。再起動すれば止まる
