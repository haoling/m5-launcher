# m5-launcher

M5Core2 / M5Paper 用の MicroPython ランチャーです。

- アプリは microSD に置き、ランチャーから起動します。
- アプリは GitHub Pages から配信し、端末側の「アプリ同期」で取り込みます。
- まだ MicroPython を書き込んでいない端末にも、同じ Pages の Webフラッシャーからファームを書き込めます。

ファームは [UIFlow2（uiflow-micropython）](https://github.com/m5stack/uiflow-micropython) をそのままビルドし、ランチャーをユーザー領域（`/flash`）に入れたものです。

## 画面と操作

### M5Core2

- 大きなアイコンを 1 つ表示し、その下にアプリ名と説明を出します。
- 画面下の A（左）/ C（右）で切り替え、B（中）で起動します。
- 前回起動したアプリを選んだ状態で始まり、3 秒間なにも押さなければ自動で起動します。左右を押すと自動起動は止まります。

### M5Paper

- アプリを 3×3 のタイルで並べ、触ると起動します。
- 画面下の「◀ 前へ」「次へ ▶」でページを切り替えます。本体側面のダイヤル（上 / 下）でも切り替えられます。
- 画面右上の電源ボタンを触ると電源を切ります。microSD に `/config/shutdown.jpg` があればそれを表示してから、無ければ白い画面にしてから切ります（電子ペーパーなので、切った後もその画面が残ります）。画像は 540x960 の縦長にしてください（左上に合わせて描きます）。USB をつないでいると電源は切れないので、画面を残したまま眠ります。ダイヤルを押すと起きてランチャーに戻ります。
- 電子ペーパーなので、スワイプ操作は使いません。

## リポジトリの構成

```
device/            端末の /flash に入るもの
  boot.py          UIFlow2 の起動メニューを出さない（起動を速くするため）
  main.py          ランチャーを呼ぶだけ
  launcher/        ランチャー本体
    __init__.py    入口（最低限のモジュールだけ読み込む）
    core.py        端末の判別・microSD・アプリ一覧・起動
    ui_core2.py    Core2 の画面
    ui_paper.py    Paper の画面
    console.py     文字を順に出すだけの簡単な表示（エラーや同期で使う）
    gfx.py         描画の小物
apps/<id>/         アプリ（"builtin": true のものはファームに同梱、それ以外は Pages で配信）
web/               Pages のトップ（Webフラッシャーとアプリ一覧）
firmware/          ファームのビルド（uiflow-version.txt で UIFlow2 の版を固定）
tools/
  build_site.py    Pages に載せるサイトを組み立てる
  push.sh          開発用: USB でつないだ端末へ直接書き込む
sdcard/config/     microSD に置く設定ファイルの例
```

## アプリの作り方

`apps/<id>/` に次のファイルを置きます。`<id>` とファイル名は ASCII にしてください。

```
apps/clock/
  app.json    アプリの情報
  main.py     起動ファイル（上から実行される）
  icon.png    128x128 のアイコン（無ければ頭文字で代用）
```

`app.json` の例:

```json
{
  "name": "時計",
  "description": "大きな文字で時刻を表示",
  "version": 1,
  "devices": ["core2", "paper"],
  "order": 10
}
```

| キー | 意味 |
|---|---|
| `name` | 表示名（必須） |
| `description` | 説明（Core2 ではアプリ名の下に出る） |
| `version` | 版。同期の画面に出る |
| `devices` | 動く端末（`core2` / `paper`）。省略するとすべて |
| `order` | 並び順（小さいほど先。既定 100） |
| `entry` | 起動ファイル（既定 `main.py`。`.mpy` も可） |
| `icon` | アイコンのファイル名（既定 `icon.png`） |
| `builtin` | `true` ならファームに同梱し、Pages では配信しない |

アプリの作法:

- `main.py` が上から実行され、最後まで行くとランチャーへ戻ります（端末を再起動して戻るので、状態は残りません）。
- 途中で戻りたいときは `launcher.home()` を呼びます。
- カレントディレクトリはアプリのディレクトリです（`launcher.app_dir()` でも取れます）。
- 端末の種類は `launcher.device()` で `"core2"` / `"paper"` が取れます。
- 例外で止まると、ランチャーがエラーを画面に出し、`/sd/launcher_error.txt` にも残します。

## microSD の中身

```
/apps/<id>/              アプリ（同期アプリが入れる・手で置いてもよい）
/config/wifi.json        Wi-Fi の設定（同期アプリが使う）
/config/launcher.json    配信元の URL（省略時は https://haoling.github.io/m5-launcher/）
/config/shutdown.jpg     M5Paper で電源を切るときに表示する画像（省略可）
/launcher_error.txt      最後に起きたアプリのエラー
```

同じ id のアプリが `/flash/apps` と `/sd/apps` の両方にある場合は、microSD 側が優先されます。

## 開発の流れ

USB でつないだ端末に、[mpremote](https://docs.micropython.org/en/latest/reference/mpremote.html) で直接書き込めます。

```bash
pip install mpremote
```

ランチャーを書き換えたとき:

```bash
tools/push.sh launcher
```

`main` に入った後なら、Pages の「ランチャーを更新」ボタンでも同じことができます（Chrome / Edge の Web Serial を使い、`device/files.json` のファイルを raw REPL で書き込みます。中身は `web/flash-update.js`）。

アプリを microSD に入れて、そのまま動かすとき:

```bash
tools/push.sh run hello
```

`main` に push すると、GitHub Actions がファームのビルドと Pages の更新を行います。ファームは `device/`・内蔵アプリ・`firmware/` が変わったときだけ作り直します。

## GitHub Pages の設定

リポジトリの Settings → Pages → Build and deployment の Source を「GitHub Actions」にしてください。

## ライセンス

MIT。ファームは m5stack/uiflow-micropython（MIT）をビルドしたものです。
