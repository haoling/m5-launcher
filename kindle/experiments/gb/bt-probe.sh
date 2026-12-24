#!/bin/sh
# Oasis の Bluetooth まわりを調べる（読むだけ。何も止めない・変えない）
#   sh bt-probe.sh > /mnt/us/bt-probe.txt 2>&1
echo "=== 機種・ファーム"
head -c 6 /proc/usid 2>/dev/null; echo " (シリアルの頭 6 字)"
cat /etc/prettyversion.txt 2>/dev/null
uname -a
echo "=== UART"
ls -l /dev/ttymxc* /dev/stpbt 2>&1
echo "=== /proc/bluetooth"
for f in /proc/bluetooth/btenable /proc/bluetooth/sleep/*; do
  [ -f "$f" ] && printf '%s = %s\n' "$f" "$(cat "$f" 2>&1 | head -1)"
done
echo "=== プロセス"
ps -eo pid,etime,rss,args 2>/dev/null | grep -iE 'btd|bsa|bt[m]anager|acsbt|blue' | grep -v grep ||
  ps | grep -iE 'btd|bsa|blue' | grep -v grep
echo "=== upstart"
ls /etc/upstart 2>/dev/null | grep -iE 'bt|blue|bsa'
initctl list 2>/dev/null | grep -iE 'bt|blue|bsa'
echo "=== lipc com.lab126.btfd"
lipc-probe -v com.lab126.btfd 2>&1 | head -60
for p in BTstate BTenable BTconnectedDevName; do
  printf '%s = ' "$p"; lipc-get-prop com.lab126.btfd "$p" 2>&1 | head -1
done
echo "=== ttymxc2 の設定（今のまま読むだけ）"
stty -F /dev/ttymxc2 -a 2>&1 | head -5
echo "=== stty が 2000000 を知っているか"
stty --help 2>&1 | grep -o '2000000' | head -1 || echo "（stty --help に無し）"
busybox 2>&1 | head -1
echo "=== 使う道具"
for c in fuser pgrep initctl lipc-set-prop setsid; do printf '%s: ' "$c"; command -v "$c" || echo "無し"; done
echo "=== cpuidle"
ls -l /dev/cpu_dma_latency 2>&1
for d in /sys/devices/system/cpu/cpu0/cpuidle/state*; do
  [ -d "$d" ] && echo "$d $(cat $d/name) latency=$(cat $d/latency)us disable=$(cat $d/disable 2>/dev/null)"
done
echo "=== ファーム（.hcd）"
find /lib/firmware /etc /usr/share /opt -iname '*.hcd' 2>/dev/null | head
echo "=== カーネルの Bluetooth"
grep -iE 'bluetooth|hci' /proc/net/protocols 2>/dev/null
lsmod 2>/dev/null | head -30
echo "=== M5 ランチャー"
ls -l /mnt/us/m5kindle/micropython /var/tmp/m5k-mp/micropython 2>&1
