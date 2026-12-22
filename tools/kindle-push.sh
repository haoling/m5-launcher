#!/bin/sh
# マージ前の PR のビルド（GitHub Actions の run）を、PC や踏み台から SSH で Kindle に入れる。
# Kindle の上の sync-run.sh（kindle/runtime/sync-run.sh）を SSH で呼ぶだけで、取ってくるのは Kindle 自身
# （受け取り箱の Worker が artifact を中継する）。PR 番号から run ID を調べるのに gh を使う（gh auth login 済みのこと）。
#
#   tools/kindle-push.sh [-H <SSH の宛先>] <PR 番号 | run ID | PR か run の URL>
#   tools/kindle-push.sh [-H <SSH の宛先>] main     いつもの配信元（Pages）で同期し直す
#   tools/kindle-push.sh [-H <SSH の宛先>]          Kindle から使える run の一覧
#
#   -H  SSH の宛先（~/.ssh/config の Host 名など）。既定は kindle（Colorsoft なら -H colorsoft）
#
# 数字は 1000000 より小さければ PR 番号、それ以上なら run ID とみなす。PR 番号のときは、PR の先頭のコミットで
# 動いた pages.yml の最新の run を使う（終わっていない・失敗していれば止まる）。
# 非公開のアプリは、非公開リポジトリの tools/kindle-push.sh で入れる。
#
# 環境変数: KINDLE_PUSH_REPO（既定 haoling/m5-launcher）
set -eu

REPO=${KINDLE_PUSH_REPO:-haoling/m5-launcher}
WF=pages.yml
K=${KINDLE_PUSH_ROOT:-/mnt/us/m5kindle}  # Kindle 側の M5 ランチャーの場所（ふつうは変えない）
H=kindle

usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
die() { echo "$*" >&2; exit 1; }

while getopts H:h o; do
  case $o in
    H) H=$OPTARG ;;
    *) usage ;;
  esac
done
shift $((OPTIND - 1))
[ $# -le 1 ] || usage

if [ $# -eq 0 ]; then
  exec ssh "$H" "sh $K/sync-run.sh"
fi
ARG=$1

case $ARG in
  main | pages) exec ssh "$H" "sh $K/sync-run.sh main" ;;
  */actions/runs/*) RUN=$(echo "$ARG" | sed 's#.*/actions/runs/\([0-9]*\).*#\1#'); PR= ;;
  */pull/*) PR=$(echo "$ARG" | sed 's#.*/pull/\([0-9]*\).*#\1#'); RUN= ;;
  '#'*) PR=${ARG#\#}; RUN= ;;
  *) PR=$ARG; RUN= ;;
esac
N=${RUN:-$PR}
case $N in '' | *[!0-9]*) die "PR 番号か run ID（数字）を指定してください: $ARG" ;; esac
if [ -z "$RUN" ] && [ "$PR" -ge 1000000 ]; then
  RUN=$PR
  PR=
fi

if [ -n "$PR" ]; then
  command -v gh >/dev/null || die "gh コマンドがありません（https://cli.github.com/ を入れて gh auth login）。run ID なら gh なしで使えます"
  SHA=$(gh api "repos/$REPO/pulls/$PR" --jq .head.sha 2>/dev/null) || die "PR #$PR が見つかりません（$REPO）"
  # この PR の先頭のコミットで動いた pages.yml の最新
  LINE=$(gh api "repos/$REPO/actions/workflows/$WF/runs?head_sha=$SHA&per_page=1" \
    --jq '.workflow_runs[0] | select(.) | "\(.id) \(.status) \(.conclusion)"')
  [ -n "$LINE" ] || die "PR #$PR の先頭（$(echo "$SHA" | cut -c1-7)）で $WF が動いていません"
  set -- $LINE
  RUN=$1
  [ "$2" = completed ] || die "PR #$PR の run $RUN はまだ終わっていません（$2）。少し待ってからもう一度どうぞ"
  [ "$3" = success ] || die "PR #$PR の run $RUN は失敗しています（$3）: https://github.com/$REPO/actions/runs/$RUN"
  echo "PR #$PR → run $RUN"
fi

echo "Kindle（$H）で run $RUN を同期します"
exec ssh "$H" "sh $K/sync-run.sh $RUN"
