# Kindle の Bluetooth チップを純正のスタックから借りて、H4（HCI）で話せるようにする・返す（sh で読み込む）。
#
#   m5k_bt_take   借りる。うまくいけば 0 で、M5K_BT_DEV に開くデバイス、M5K_BT_CHIP に mtk / brcm が入る
#   m5k_bt_give   返す（借りていなければ何もしない）。M5K_BT_KEEP=1 なら MediaTek の純正は止めたままにする
#                 （はおりんは純正の Bluetooth を使わないので、時計の天気は止めたままにする。12-24）
#
# - Colorsoft など MediaTek（/dev/stpbt）: 純正の btmanagerd・acsbtfd（upstart のジョブ）を stop して
#   /dev/stpbt を空け、wmt_cli bluetooth on。返すときはその 2 つを start。wmt_service など Wi-Fi と共用の
#   ものには触らない。Colorsoft 実機で確認（12-24）
# - Oasis 3 など Broadcom（/dev/ttymxc2）: bsa_server にチップを温めて（ファームを書き込んで）もらってから、
#   btd を一時停止し bsa_server を止めて UART を引き継ぐ（2M baud・RTS/CTS）。返すときは btd を戻し、チップの
#   電源を切ってから btd を起こし直す（純正の Bluetooth はオフになる）。実機は未確認
# 手順は kindle-hid-passthrough（GPL）の記録で知った事実をもとに、自前で書いた。
# Kindle の sleep は整数しか受け付けない（Colorsoft に busybox が無い）。

_m5k_bt_pids() { pgrep -x "$1" 2>/dev/null || pidof "$1" 2>/dev/null; }

m5k_bt_take() {
  M5K_BT_CHIP=
  M5K_BT_DEV=
  if [ -c /dev/stpbt ]; then
    # 止めたままなら（M5K_BT_KEEP）stop はすぐ返る
    initctl stop acsbtfd >/dev/null 2>&1
    initctl stop btmanagerd >/dev/null 2>&1
    M5K_BT_CHIP=mtk
    _i=0
    while fuser /dev/stpbt >/dev/null 2>&1 && [ $_i -lt 10 ]; do sleep 1; _i=$((_i + 1)); done
    if fuser /dev/stpbt >/dev/null 2>&1; then
      echo "bt: /dev/stpbt is still in use: $(fuser /dev/stpbt 2>&1)"
      m5k_bt_give
      return 1
    fi
    if [ -x /usr/bin/wmt_cli ]; then
      _t=; command -v timeout >/dev/null 2>&1 && _t="timeout 10"
      $_t /usr/bin/wmt_cli bluetooth on >/dev/null 2>&1 || echo "bt: wmt_cli bluetooth on: $?"
    fi
    M5K_BT_DEV=/dev/stpbt
    return 0
  fi
  if [ -c /dev/ttymxc2 ]; then
    M5K_BT_CHIP=brcm
    for _p in $(_m5k_bt_pids btd); do kill -CONT "$_p" 2>/dev/null; done
    if [ -z "$(_m5k_bt_pids bsa_server)" ]; then
      lipc-set-prop com.lab126.btfd BTenable 1:1 2>/dev/null
      _i=0
      while [ -z "$(_m5k_bt_pids bsa_server)" ] && [ $_i -lt 12 ]; do sleep 1; _i=$((_i + 1)); done
      if [ -z "$(_m5k_bt_pids bsa_server)" ]; then
        echo "bt: bsa_server did not start"
        m5k_bt_give
        return 1
      fi
      sleep 5  # ファームの書き込みが終わるのを待つ（途中で止めるとチップが半端になる）
    fi
    for _p in $(_m5k_bt_pids btd); do kill -STOP "$_p"; done
    for _p in $(_m5k_bt_pids bsa_server); do kill -9 "$_p"; done
    sleep 1
    command -v fuser >/dev/null 2>&1 && fuser -k /dev/ttymxc2 >/dev/null 2>&1
    if ! stty -F /dev/ttymxc2 2000000 raw -echo crtscts min 0 time 0; then
      echo "bt: stty failed"
      m5k_bt_give
      return 1
    fi
    echo 0 >/proc/bluetooth/sleep/proto 2>/dev/null
    echo 0 >/proc/bluetooth/sleep/btwake 2>/dev/null
    # CPU が深く眠ると 2M baud の受信を取りこぼすので、待ち時間の上限 80us を頼む（fd 9 を開いている間だけ効く）
    { exec 9>/dev/cpu_dma_latency && printf '\120\000\000\000' >&9; } 2>/dev/null
    sleep 1
    M5K_BT_DEV=/dev/ttymxc2
    return 0
  fi
  echo "bt: no Bluetooth device (/dev/stpbt, /dev/ttymxc2)"
  return 1
}

m5k_bt_give() {
  case "$M5K_BT_CHIP" in
    mtk)
      if [ "$M5K_BT_KEEP" != 1 ]; then
        initctl start btmanagerd >/dev/null 2>&1
        initctl start acsbtfd >/dev/null 2>&1
      fi
      ;;
    brcm)
      exec 9>&- 2>/dev/null
      for _p in $(_m5k_bt_pids btd); do kill -CONT "$_p" 2>/dev/null; done
      echo 1 >/proc/bluetooth/sleep/proto 2>/dev/null
      echo 0 >/proc/bluetooth/btenable 2>/dev/null
      initctl restart btd >/dev/null 2>&1 || initctl start btd >/dev/null 2>&1
      ;;
  esac
  M5K_BT_CHIP=
  M5K_BT_DEV=
}
