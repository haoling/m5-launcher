#!/bin/sh
# マージ前のビルド（GitHub Actions の run）から、Kindle の実行環境とアプリを同期する。SSH で入って使う。
#
#   sh /mnt/us/m5kindle/sync-run.sh <run ID>     その run のビルドを入れる（run の URL でもよい）
#   sh /mnt/us/m5kindle/sync-run.sh              使える run の一覧（新しい順）
#   sh /mnt/us/m5kindle/sync-run.sh main         いつもの配信元（Pages）に戻す
#
# - CI（pages.yml）はどの run でも Kindle の実行環境を artifact「kindle-sync」に、アプリを「site-sync」に入れる
#   （14 日残る）。artifact はトークンが無いと取れないので、受け取り箱の Worker が中継する（/api/runs/<run ID>/）
# - 同期の中身はM5 ランチャーの「アプリの同期」と同じ（画面にも出る）。終わっても触るのを待たずに戻る
# - 1 回だけの切り替え。次に M5 ランチャーの「アプリの同期」を開くと、いつもの配信元（Pages）に戻る
# - 受け取り箱の場所は M5K_INBOX か sd/config/inbox.json の "server"（無ければ https://m5-inbox.poko.be/）
ROOT=$(cd "$(dirname "$0")" && pwd)

inbox() {
  s=${M5K_INBOX:-}
  [ -z "$s" ] && [ -f "$ROOT/sd/config/inbox.json" ] &&
    s=$(sed -n 's/.*"server"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$ROOT/sd/config/inbox.json" | head -n 1)
  [ -z "$s" ] && s=https://m5-inbox.poko.be/
  case "$s" in */) echo "$s" ;; *) echo "$s/" ;; esac
}

API="$(inbox)api/runs"

if [ $# -eq 0 ]; then
  # {"runs":[{"run":…,"artifact":…,"branch":"…","sha":"…","created":"…",…},…]} を 1 行ずつ「run 日時 sha ブランチ」に
  LIST=$(curl -fsS --connect-timeout 15 "$API") || { echo "一覧を取れません（Wi-Fi か受け取り箱を確かめてください）" >&2; exit 1; }
  echo "$LIST" | tr '{' '\n' |
    sed -n 's/.*"run":\([0-9]*\).*"branch":"\([^"]*\)".*"sha":"\(.......\)[^"]*".*"created":"\([^"]*\)".*/\1  \4  \3  \2/p' |
    sed 's/T\([0-9:]*\)Z/ \1/'
  echo "使い方: sh $0 <run ID>   （いつもの配信元に戻すときは sh $0 main）"
  exit 0
fi

case "$1" in
  main | pages)
    REPO= ;;
  *)
    # 数字だけか、…/actions/runs/<数字>… の URL
    RUN=$(echo "$1" | sed -n 's#.*/actions/runs/\([0-9][0-9]*\).*#\1#p')
    [ -z "$RUN" ] && RUN=$(echo "$1" | sed -n 's/^\([0-9][0-9]*\)$/\1/p')
    [ -n "$RUN" ] || { echo "run ID が違います（数字か run の URL）: $1" >&2; exit 1; }
    # 先に run があるかを確かめる（無ければ受け取り箱が理由を返す）
    INFO=$(curl -sS --connect-timeout 15 -w '\n%{http_code}' "$API/$RUN")
    CODE=$(echo "$INFO" | tail -n 1)
    BODY=$(echo "$INFO" | sed '$d')
    if [ "$CODE" != 200 ]; then
      echo "run $RUN を使えません（$CODE）: $(echo "$BODY" | sed -n 's/.*"error":"\([^"]*\)".*/\1/p')" >&2
      exit 1
    fi
    BRANCH=$(echo "$BODY" | sed -n 's/.*"branch":"\([^"]*\)".*/\1/p')
    SHA=$(echo "$BODY" | sed -n 's/.*"sha":"\(.......\).*/\1/p')
    # この仕組みより前の run には Kindle の実行環境（kindle-sync）が無い
    CODE=$(curl -sS --connect-timeout 15 -o /dev/null -w '%{http_code}' "$API/$RUN/kindle/files.txt")
    [ "$CODE" = 200 ] || { echo "run $RUN には Kindle の実行環境がありません（$CODE。古い run かビルド失敗）" >&2; exit 1; }
    echo "run $RUN（$BRANCH $SHA）から同期します"
    REPO="$API/$RUN/" ;;
esac

M5K_REPO=$REPO M5K_NO_WAIT=1 exec sh "$ROOT/run.sh" sync
