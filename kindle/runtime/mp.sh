# micropython を tmpfs（/var/tmp）に写して、そこから動かすための小物（run.sh・clocksaver.sh・remote.sh が読み込む）。
#
# /mnt/us は vfat の上に Kindle の FUSE（fsp）を重ねたもので、そこに置いた実行ファイルを動かしている最中に
# 同期が新しい micropython に置き換えると、まだ読み込んでいない部分を読みに行ったところで「Bus error」（SIGBUS）で
# 落ちる（rename で置き換えても起きる）。KOReader も同じ理由で、実行ファイルを /var/tmp に写して動かしている
# （koreader/koreader#4602）。/var/tmp は tmpfs なので、写した先は置き換えても動いている方は困らない。
#
#   m5k_mp <ROOT>   → MP に動かす micropython のパスが入る（写せなければ <ROOT>/micropython のまま）
m5k_mp() {
  _src=$1/micropython
  _dir=/var/tmp/m5k-mp
  _dst=$_dir/micropython
  # cp -p で更新時刻も写すので、同じ時刻なら同じもの（同期は新しいファイルを置くので時刻が変わる）
  if [ -x "$_dst" ] && ! [ "$_src" -nt "$_dst" ] && ! [ "$_src" -ot "$_dst" ]; then
    MP=$_dst
    return 0
  fi
  # 別のファイルに写してから mv する（動いている写しは、元の中身のまま動き続ける）
  if mkdir -p "$_dir" && cp -p "$_src" "$_dir/micropython.$$" && chmod 755 "$_dir/micropython.$$" &&
    mv -f "$_dir/micropython.$$" "$_dst"; then
    MP=$_dst
  else
    rm -f "$_dir/micropython.$$"
    MP=$_src
  fi
}

# シェルスクリプト自身も、動いている最中に同期で置き換えられると続きを読めなくなるので、/var/tmp に写して動かし直す。
#   m5k_self_copy <このスクリプト> <写す先の名前>   → 写せたら写した先のパス、だめなら空
m5k_self_copy() {
  _to=/var/tmp/$2
  cp "$1" "$_to.$$" 2>/dev/null && mv -f "$_to.$$" "$_to" && echo "$_to" && return 0
  rm -f "$_to.$$"
  return 1
}
