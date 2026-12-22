# KPM のパッケージ（Kindle Package Manager）

脱獄した Kindle の KPM から M5 ランチャーを入れるための配布元。`tools/build_site.py` が Pages の `kpm/` に
`manifest.json`（KPM の manifest v2。`manifest.v2.json` も同じ中身）と `.kpkg`（manifest.json とファイルを入れた tar.gz）を置く。

Kindle の検索バーで（SSH なら `/var/local/kmc/bin/kpm …`）:

```
;kpm add-repo https://haoling.github.io/m5-launcher/kpm/manifest.json
;kpm update
;kpm install m5launcher
```

- `m5launcher/`: `install.sh` が Pages の `kindle/install.sh` を `M5K_NO_SYNC=1` で動かし、実行環境を `/mnt/us/m5kindle/` に入れて、
  本棚に「M5 ランチャー」を置く（画面は使わない）。アプリはランチャーの「アプリの同期」で入れる。
  `uninstall.sh` は本棚の「M5 ランチャー」だけ消す（`/mnt/us/m5kindle/` の進み具合などは残す）
- パッケージの中身は「入れる係」だけで、実行環境とアプリの更新はランチャーの同期がする。なので版（`tools/build_site.py` の `KPM_PACKAGES`）は入れ方を変えたときだけ上げる
