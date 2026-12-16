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

`runtime/` が、アプリから見える `M5` と `launcher` の代わりです。アプリの `main.py` は書き換えずに動きます（今は橋かけ・不等号パズルで確認）。

- `M5.Lcd`: C 拡張 `_lcd`（`cmodules/kindle/lcd.cpp`）が、M5GFX のスプライト（縦 540x960）に M5Paper と同じ描き方・同じ字体（efont 日本語・DejaVu）で描き、Kindle の画面に合わせて拡大して FBInk で出す（Oasis は 1.75 倍、左右に 159 ドットの余白）
  - startWrite〜endWrite の外で描いたものは、次の `M5.update()` でまとめて出す
  - `gfx.epd_mode` の quality / text / fast / fastest は、FBInk の GC16 / GL16 / DU / A2 になる
- 入力: タッチ（event9）と、ページ送りボタン（前 = BtnA、次 = BtnC）。BtnB（ダイヤルの押し込み）は無い
- `launcher.gfx` は M5Paper と同じファイル（`device/launcher/gfx.py`）をそのまま入れる。`home()`・`power_off()` は「アプリを終えて Kindle に戻る」
- `/sd/...` は `/mnt/us/m5kindle/sd/...` に読み替える（`runtime/os.py` と `run_app.py`）

```sh
kindle/build.sh
kindle/package.sh m5kindle.tar.gz hashi futoshiki
# Kindle で: cd /mnt/us && tar xzf m5kindle.tar.gz && sh m5kindle/run.sh hashi
```

PC（qemu-arm）でも、画面と入力の無い試験用の動き方で動かせる（`M5K_SIM=1`、`M5K_TAPS="x,y;x,y"` で触り、`M5K_SHOTS=<dir>` に画面を PGM で書く。`runtime/M5.py` の先頭を参照）。

注意: jobman（脱獄のジョブ管理）が動いていると、タッチを専有できず（EBUSY）、触っても届かない。
