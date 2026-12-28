# m5-pcpen（PC に書く の中継）

ブラウザのブックマークレット（`web/pcpen-bookmarklet.js`）と Kindle のアプリ「PC に書く」（`apps/pcpen`）を、ネット越しにつなぐ Worker。
部屋（Kindle ごとのコード）ごとに Durable Object を 1 つ持ち、WebSocket のメッセージを右から左へ渡すだけ（中身は見ない、何も残さない）。

- `GET /ws?room=<コード>&role=kindle|pc` で WebSocket に切り替える
- Kindle は TLS が使えないので、平文の `ws://m5-pcpen.ayapanda.workers.dev`（80 番）でつなぐ。ブラウザは `wss://`
- 試験: `npx wrangler dev --port 8787`、Kindle の模擬環境に `M5K_PCPEN_RELAY=127.0.0.1:8787`

デプロイは `npx wrangler deploy`（CI ではデプロイしない）。
