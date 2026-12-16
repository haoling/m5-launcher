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
