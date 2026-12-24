package jp.m5launcher.relay

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** 「いつも待ち受ける」のときだけ、電源を入れた後・更新した後に待ち受けを始める。 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (Relay.always(context) && Relay.address(context) != null) {
            RelayService.start(context, "boot")
        }
    }
}
