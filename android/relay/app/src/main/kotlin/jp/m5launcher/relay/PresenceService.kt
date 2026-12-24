package jp.m5launcher.relay

import android.companion.AssociationInfo
import android.companion.CompanionDeviceService
import android.os.Build

/**
 * コンパニオン端末（登録した Kindle）が近くに現れると、アプリを閉じていても OS がこれを起こす。
 * Kindle は通信したいときだけアドバタイズするので、現れた＝つないでほしい合図。
 */
class PresenceService : CompanionDeviceService() {
    @Deprecated("Android 13 からは AssociationInfo 版")
    override fun onDeviceAppeared(address: String) {
        Relay.log("Kindle が現れた（$address）")
        RelayService.start(this, "presence")
    }

    override fun onDeviceAppeared(associationInfo: AssociationInfo) {
        if (Build.VERSION.SDK_INT >= 33) {
            Relay.log("Kindle が現れた")
            RelayService.start(this, "presence")
        }
    }

    @Deprecated("Android 13 からは AssociationInfo 版")
    override fun onDeviceDisappeared(address: String) {
        Relay.log("Kindle が見えなくなった")
    }

    override fun onDeviceDisappeared(associationInfo: AssociationInfo) {
        if (Build.VERSION.SDK_INT >= 33) Relay.log("Kindle が見えなくなった")
    }
}
