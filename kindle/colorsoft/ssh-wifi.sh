#!/bin/sh
# Name: SSH over Wi-Fi setup
# Author: M5 Launcher
# DontUseFBInk
#
# 本棚から開くと（root で動く）、USBNetLite を「Wi-Fi の SSH だけ」にして、いま SSH を起動する。
# USB（MTP）には触らない。Kindle Colorsoft のように USBNetLite の USB ネットワークが使えない機種向け。
# Kindle のブラウザで https://haoling.github.io/m5-launcher/kindle/ssh-wifi.sh を落として、本棚から開く。
#   - /mnt/us/usbnetlite/bin/usbnetwork を Wi-Fi だけの版に替える（元は usbnetwork.orig に残す。2 回目からは残さない）
#   - USB がネットワーク側になっていたら MTP に戻す
#   - 起動時にも立ち上がるよう /mnt/us/usbnetlite/auto を置く
#   - 動いている dropbear を止めてから起動し直し、防火壁に 22 番の穴を先頭（-I）で開ける
#   - 結果と Wi-Fi の IP を画面に出す。記録は /mnt/us/ssh-wifi.log
BASE=/mnt/us/usbnetlite
LOG=/mnt/us/ssh-wifi.log
row=3
say() {
  echo "$*" >>"$LOG"
  eips 1 $row "$*" >/dev/null 2>&1
  row=$((row + 1))
}
exec 2>>"$LOG"
echo "=== $(date)" >>"$LOG"
eips -c >/dev/null 2>&1
say "SSH over Wi-Fi setup"

if [ ! -f "$BASE/bin/libkh5" ]; then
  say "USBNetLite is not installed (no $BASE/bin/libkh5)."
  say "Install it with MRPI first."
  sleep 10
  exit 1
fi

# 1. Wi-Fi だけの usbnetwork に替える
[ -f "$BASE/bin/usbnetwork.orig" ] || cp -f "$BASE/bin/usbnetwork" "$BASE/bin/usbnetwork.orig"
cat >"$BASE/bin/usbnetwork.new" <<'M5K_USBNETWORK'
#!/bin/sh
#
# USBNetLite の /mnt/us/usbnetlite/bin/usbnetwork を「Wi-Fi の SSH だけ」にした版（Kindle Colorsoft 向け）。
# 元の版は USB をネットワークに切り替える（MTP が消える）が、これは USB に触らない。
# 起動時（usbnetlite/auto があるとき）と KUAL の「Toggle USBNetwork」から呼ばれ、
# dropbear が動いていなければ起動、動いていれば止める。引数 usbms（upstart の停止時）なら止めるだけ。
#
KH_HACKNAME="usbnetlite"
. /mnt/us/${KH_HACKNAME}/bin/libkh5 || exit 0   # SSH_DAEMON・SSH_PID・SSH_DAEMON_OPTS・USBNETLITE_IFCONFIG・kh_msg

[ "$(id -u)" -ne 0 ] && { kh_msg "unprivileged user, aborting" E v; exit 1; }
[ "$1" = status ] && exit 1

if [ -f "${USBNETLITE_IFCONFIG}" ] ; then
    sed -e "s/$(echo -ne '\r')$//g" -i "${USBNETLITE_IFCONFIG}"
    . "${USBNETLITE_IFCONFIG}"
fi
[ -n "${PORT}" ] || PORT=22
[ -n "${PASSWORD}" ] || PASSWORD=kindle

SSH_DAEMON_OPTS="${SSH_DAEMON_OPTS} -R -H /mnt/us -p ${PORT}"
if [ "${ALLOW_PASSWORD_LOGIN}" = "false" ] ; then
    SSH_DAEMON_OPTS="${SSH_DAEMON_OPTS} -s"
elif [ "${PASSWORD_OVERRIDE_ENABLED}" != "false" ] ; then
    SSH_DAEMON_OPTS="${SSH_DAEMON_OPTS} -Y ${PASSWORD}"
fi
[ -n "${WINDOW_SIZE}" ] && SSH_DAEMON_OPTS="${SSH_DAEMON_OPTS} -W ${WINDOW_SIZE}"

# Kindle の防火壁は最後に拒否の規則があるので、-A（末尾に足す）では届かない。-I で先頭に入れる
fw_open()  { iptables -D INPUT -i wlan0 -p tcp --dport ${PORT} -j ACCEPT 2>/dev/null; iptables -I INPUT -i wlan0 -p tcp --dport ${PORT} -j ACCEPT; }
fw_close() { iptables -D INPUT -i wlan0 -p tcp --dport ${PORT} -j ACCEPT 2>/dev/null; }

sshd_running() { [ -f "${SSH_PID}" ] && kill -0 "$(cat "${SSH_PID}")" 2>/dev/null; }

sshd_stop() {
    kh_msg "stopping sshd" I
    /sbin/start-stop-daemon -q -p "${SSH_PID}" -x "${SSH_DAEMON}" -K
    rm -f "${SSH_PID}"
    fw_close
}

sshd_start() {
    rm -f "${SSH_PID}"   # 電源断などで残った pid ファイル
    [ -x "${SSH_DAEMON}" ] || chmod +x "${SSH_DAEMON}"
    kh_msg "starting sshd (wifi only)" I
    /sbin/start-stop-daemon -q -p "${SSH_PID}" -x "${SSH_DAEMON}" -S -- ${SSH_DAEMON_OPTS} \
        || kh_msg "failed to start sshd" E v
    fw_open
}

if [ "$1" = usbms ] ; then
    sshd_running && sshd_stop
    exit 0
fi

if sshd_running ; then sshd_stop ; else sshd_start ; fi
exit 0
M5K_USBNETWORK
mv -f "$BASE/bin/usbnetwork.new" "$BASE/bin/usbnetwork"
chmod 755 "$BASE/bin/usbnetwork"
say "Installed the Wi-Fi only usbnetwork."

# 2. USB がネットワーク側なら MTP に戻す
if [ "$(lipc-get-prop -i -e -- com.lab126.volumd useUsbForNetwork 2>/dev/null)" = 1 ]; then
  ifconfig usb0 down 2>/dev/null
  lipc-set-prop -i -- com.lab126.volumd useUsbForNetwork 0
  lipc-send-event -r 3 -d 2 com.lab126.hal usbUnconfigured
  lipc-send-event -r 3 -d 2 com.lab126.hal usbPlugOut
  say "Switched USB back to MTP."
fi

# 3. 起動時にも立ち上げる
touch "$BASE/auto"

# 4. いま起動し直す（動いている dropbear は止める）
if [ -f "$BASE/run/sshd.pid" ]; then
  kill "$(cat "$BASE/run/sshd.pid")" 2>/dev/null
  rm -f "$BASE/run/sshd.pid"
  sleep 1
fi
sh "$BASE/bin/usbnetwork" >>"$LOG" 2>&1
sleep 1
if [ -f "$BASE/run/sshd.pid" ] && kill -0 "$(cat "$BASE/run/sshd.pid")" 2>/dev/null; then
  say "sshd is running (port $(sed -n 's/^PORT="\{0,1\}\([0-9]*\).*/\1/p' "$BASE/etc/config" | head -1))."
else
  say "sshd did NOT start. See $LOG"
fi
ip=$(ifconfig wlan0 2>/dev/null | sed -n 's/.*inet addr:\([0-9.]*\).*/\1/p')
say "Wi-Fi IP: ${ip:-(not connected)}"
say "ssh root@${ip:-<IP>}  (password: kindle)"
iptables -L INPUT -n 2>/dev/null | head -5 >>"$LOG"
say ""
say "This screen closes in 30 seconds."
sleep 30
