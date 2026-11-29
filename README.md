# m5-launcher

M5Core2 / M5Paper 用の MicroPython ランチャーです。

- アプリは microSD に置き、ランチャーから起動します。
- アプリは GitHub Pages から配信し、端末側の「アプリ同期」で取り込みます。
- まだ MicroPython を書き込んでいない端末にも、同じ Pages の Webフラッシャーからファームを書き込めます。

ファームは [UIFlow2（uiflow-micropython）](https://github.com/m5stack/uiflow-micropython) をそのままビルドし、ランチャーをユーザー領域（`/flash`）に入れたものです。

## 画面と操作

### M5Core2

- 大きなアイコンを 1 つ表示し、その下にアプリ名と説明を出します。
- 画面下の A（左）/ C（右）で切り替え、B（中）か大きなアイコンを触ると起動します。
- 前回起動したアプリを選んだ状態で始まります（自動では起動しません）。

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
web/               Pages のトップ（Webフラッシャーとアプリ一覧、リーダー用の本の変換ページ、端末へ送るページ）
workers/inbox/     受け取り箱の Worker（Cloudflare Workers + KV。ブラウザから端末へファイルを送る）
firmware/          ファームのビルド（uiflow-version.txt で UIFlow2 の版を固定）
tools/
  build_site.py    Pages に載せるサイトを組み立てる
  push.sh          開発用: USB でつないだ端末へ直接書き込む
  make_sjis_table.py  リーダーの Shift_JIS 変換表（apps/reader/sjis.bin）を作る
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
| `order` | 並び順（小さいほど先。既定 100）。`/config/apps.json` に無いアプリを足すときの順番に使う |
| `entry` | 起動ファイル（既定 `main.py`。`.mpy` も可） |
| `icon` | アイコンのファイル名（既定 `icon.png`） |
| `builtin` | `true` ならファームに同梱し、Pages では配信しない |

アプリの作法:

- `main.py` が上から実行され、最後まで行くとランチャーへ戻ります（端末を再起動して戻るので、状態は残りません）。
- 途中で戻りたいときは `launcher.home()` を呼びます。
- カレントディレクトリはアプリのディレクトリです（`launcher.app_dir()` でも取れます）。
- 端末の種類は `launcher.device()` で `"core2"` / `"paper"` が取れます。
- 例外で止まると、ランチャーがエラーを画面に出し、`/sd/launcher_error.txt` にも残します。

## リーダー（`apps/reader`）

microSD のテキスト・EPUB・PDF・画像を読むアプリです。一覧からファイルを選んで開きます（`/sd/books` があればそこから始まります）。

| 種類 | できること |
|---|---|
| テキスト（.txt など） | UTF-8 / Shift_JIS / UTF-16 を自動で見分ける。青空文庫形式は、ルビ《》・注記［＃］と冒頭の記号の説明を外し、［＃改ページ］などは改ページにする |
| EPUB | XHTML のタグを外して本文にする（ルビの読みは出さない）。挿絵や、画像だけの本（マンガ）は画像のページになる。CSS（縦書きなど）は使わない |
| PDF | ページの大半が画像なら画像を出す（JPEG と白黒・グレーの画像）。そうでなければ文字を取り出して画面の幅で流し直す。暗号化・JPEG 2000・CCITT の画像は不可 |
| 画像（JPEG / PNG / BMP） | 画面に合わせて表示し、同じフォルダの前後の画像へめくれる。プログレッシブ JPEG は不可 |
| 変換した本（.m5b） | Pages の「本を変換する」（`web/convert.html`）で作る。下を参照 |

本を端末に入れるには、microSD に直接コピーするか、受け取り箱アプリ（下を参照）で送るか、ファイルサーバーアプリを起動してブラウザからアップロードします。ファイルサーバーの「テキストを貼る」なら、コピーした文章をそのまま `.txt` として保存できます（日本語のファイル名は、microSD を PC で見ると文字化けすることがあるので、既定の名前は英数字にしています）。

### 本の変換（.m5b）

端末で EPUB の HTML や PDF を解析すると重いので、Pages の変換ページ（`convert.html`）で先にブラウザの中で変換しておけます。

- 本文はテキストのまま入れる（端末で文字の大きさ・フォントを変えると、その場で組み直す）。
- 本で使っている字だけを入れたフォント（VLW 形式、濃淡つき）を同梱する。明朝・ゴシック・手持ちのフォントファイルから、大きさを選んで作る。
- 挿絵や、文字のほとんど無い PDF のページ（スキャン・マンガ）は、画面に合わせたベースライン JPEG にする。PDF は pdf.js で読むので、端末で直接開けない PDF（JPEG 2000・CCITT など）も変換できる。
- ファイルの代わりに、文章を貼り付けて変換することもできる。
- 形式は `apps/reader/m5book.py` の先頭に書いてある。

操作:

- 画面の右 1/3 を触ると前のページ、左 2/3 を触ると次のページ。
- 長押しでメニュー（文字を小さく / 大きく・フォントを選ぶ・縦書き / 横書き・太字・先頭へ・10% 移動・ファイル一覧へ・ランチャーへ・電源を切る）。フォントは内蔵の 12 / 16 / 24 ドットと、.m5b に同梱したものから選べます。M5Paper では、メニューを開くときと閉じるときに画面全体をきれいに描き直します。
- 縦書きでは、ー・…・かっこ・英数字を 90 度回して置き、、。は右上に寄せます。回した字形は .m5b に同梱したフォントにだけあり（変換ページで作る）、内蔵フォントでは ー・…・「」『』（）を線で描いて代わりにし、英数字は立てて置きます。
- 太字は、字を 1 ドットずらして重ねて描きます。
- Core2 のボタン: A 次のページ / B メニュー / C 前のページ。Paper のダイヤル: 上 前 / 押し込み メニュー / 下 次。
- 読んでいた位置は `/sd/config/reader.json` に残り、次に開くと続きから読めます。本や画像を開いたまま電源を切ったりランチャーへ戻ったりすると、次にリーダーを起動したとき、一覧を出さずにその続きから開きます（「ファイル一覧へ」で閉じたときは一覧から）。
- 読書画面の右上に電源ボタンがあります。M5Paper ではランチャーの電源ボタンと同じ動き（`/config/shutdown.jpg` を出して切る。USB 給電中は画面を残して眠る）、M5Core2 は電源を切ります。画像を見ているときは、メニューの「電源を切る」を使います。

Shift_JIS の変換表 `apps/reader/sjis.bin` は `tools/make_sjis_table.py` で作ります。

## 受け取り箱（`apps/inbox` と `workers/inbox`）

ブラウザから、決まった端末へファイルを送る仕組みです。端末が家の LAN の中にいても、寝ていても送れます。

```
ブラウザ（send.html） ──送る──▶ 受け取り箱（Cloudflare Workers + KV） ◀──起動したら取りに行く── 端末
```

使い方:

1. 端末で「受け取り箱」アプリを起動すると、画面に QR コードと端末 ID（`ABCD-EFGH-JKMN` のような 12 文字）が出ます。スマホで QR コードを読み取ると送信ページ（`send.html`）が開き、その端末を覚えます。PC では送信ページに端末 ID を打ち込んで追加します（小文字・区切りの有無・O と 0、I・L と 1 の違いは気にしなくてよい）。
2. 送信ページでファイルを選ぶか、テキストを貼って送ります。本の変換ページでも「できたら」で端末を選ぶと、変換した `.m5b` をそのまま送れます。
3. 端末で受け取り箱アプリを起動すると、その時点で届いているファイルを `/books`（送るときにフォルダを指定すればその下）に入れ、箱から消して終わります（待ち受けはしません）。送ってすぐだと、KV の反映待ちで最大 1 分ほど見えないことがあるので、そのときはもう一度起動してください。

- 1 ファイル 25 MiB まで、1 台の箱に 50 件まで。受け取られなかったファイルは 3 日で消えます。
- 端末 ID を知っている人は、その端末へ送れて、箱の一覧を見たり取り消したりできます。中身を取り出せるのは、端末だけが持つ受け取り鍵を持つ端末だけです。
- 端末 ID は Crockford の base32（0-9 と、I・L・O・U を除く英大文字）の乱数 11 文字（55 ビット）と、チェック文字 1 文字（Luhn mod 32）です。チェック文字で、1 文字の打ち間違いと、となりどうしの入れ替えのほとんどが送る前に分かります（チェック文字は誰でも計算できるので、守りにはなりません）。
- 端末 ID の総当たりは、Worker の回数制限（IP ごとに 1 分 60 回）で現実的でなくしています。
- 設定は `/config/inbox.json`（無くてもよい）。

```json
{
  "server": "https://m5-inbox.poko.be/",
  "dest": "/books",
  "name": "M5Paper"
}
```

端末 ID（`id`）と受け取り鍵（`key`）は初回に作って、このファイルに書き足します。別の端末の microSD に写すときは、`id` と `key` の行を消してください（同じ箱を取り合ってしまいます）。

### Worker のデプロイ

Worker 本体は wrangler でデプロイします（Node.js が要ります）。KV の名前空間（`m5-inbox-INBOX`）の id は `wrangler.jsonc` に書いてあります。別のアカウントで使うときは、その id を消すと初回の deploy で wrangler が新しく作ります。

```bash
cd workers/inbox
npm install
npx wrangler login
npx wrangler deploy
```

カスタムドメイン `m5-inbox.poko.be` は fei-yen-tofu（`cloudflare/poko_be.tf`）で付けます。Worker を先にデプロイしてから、tofu の変更を apply してください。受け取られなかったファイルを消すまでの日数（`TTL_DAYS`）と 1 台あたりの件数（`MAX_FILES`）は `wrangler.jsonc` の `vars` で変えられます。

ローカルで試すときは `npx wrangler dev` で起動し、端末の `/config/inbox.json` の `server` をその URL にします。

無料プランの Workers と KV は、枠（KV の書き込みは 1 日 1,000 回など）を超えるとエラーになるだけで、請求は来ません。

## microSD の中身

```
/apps/<id>/              アプリ（同期アプリが入れる・手で置いてもよい）
/config/wifi.json        Wi-Fi の設定（同期アプリが使う）
/config/launcher.json    配信元の URL（省略時は https://haoling.github.io/m5-launcher/）と時差（下を参照）
/config/apps.json        ランチャーに出すアプリの並び順と非表示（下を参照）
/config/shutdown.jpg     M5Paper で電源を切るときに表示する画像（省略可）
/config/reader.json      リーダーの設定と読んでいた位置
/config/inbox.json       受け取り箱の設定と、この端末の ID・受け取り鍵
/config/inbox_seen.json  受け取り箱で受け取ったファイルの記録（二重に取り込まないため）
/books/                  リーダーが最初に開くフォルダ（省略可）
/launcher_error.txt      最後に起きたアプリのエラー
```

同じ id のアプリが `/flash/apps` と `/sd/apps` の両方にある場合は、microSD 側が優先されます。

### 時刻合わせと時差（`/config/launcher.json`）

アプリ同期は、配信元の応答の Date ヘッダーで本体の時計を合わせます（本体の RTC にも書き込むので、電源を切っても残ります）。合わせた日時は本体情報に出ます。

時計は UTC で持ち、表示するときに `utc_offset`（UTC からの時差、時間。省略時は 9 = 日本）を足します。

```json
{
  "repo": "https://haoling.github.io/m5-launcher/",
  "utc_offset": 9
}
```

### アプリの並び順と非表示（`/config/apps.json`）

```json
{
  "apps": [
    {"id": "sync", "name": "アプリ同期", "hidden": false},
    {"id": "reader", "name": "リーダー", "hidden": false},
    {"id": "hello", "name": "ハロー", "hidden": true}
  ]
}
```

- ランチャーは `apps` の順にアプリを並べます。`"hidden": true` のアプリは出しません。
- 配列に無いアプリ（新しく入れたものなど）は、`app.json` の `order` の順で配列の後ろに足して表示し、このファイルを書き直します。ファイルが無いときは、今あるアプリを全部入れて作ります。
- 配列にあって今は入っていないアプリは、設定を残したまま飛ばします。
- `name` は見て分かるようにするためのもので、ランチャーは使いません（書き直すときに今の名前に直します）。要素は `"sync"` のように id の文字列だけでも構いません。
- 同期アプリも隠せますが、隠すと同期できなくなるので、使うときは `false` に戻してください。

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
