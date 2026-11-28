#!/usr/bin/env bash
# 内蔵アプリ（app.json に "builtin": true のもの）のディレクトリを 1 行ずつ出す。
# overlay.sh（ファームに入れるもの）と、Actions のファームのキャッシュキーで共有する。
#
#   firmware/builtin-apps.sh
#   例: apps/sync
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

for app in apps/*/; do
  app="${app%/}"
  if python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("builtin") else 1)' "$app/app.json"; then
    echo "$app"
  fi
done
