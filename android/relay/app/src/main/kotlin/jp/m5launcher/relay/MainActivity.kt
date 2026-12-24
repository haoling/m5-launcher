package jp.m5launcher.relay

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.bluetooth.BluetoothDevice
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.companion.AssociationRequest
import android.companion.BluetoothLeDeviceFilter
import android.companion.CompanionDeviceManager
import android.content.Intent
import android.content.IntentSender
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.ParcelUuid
import android.os.Parcelable
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast

/**
 * 設定画面。最初に 1 回「Kindle を登録」すれば、あとは開かなくてよい。
 * Kindle（M5 ランチャー）が Wi-Fi の無いときに通信しようとするとアドバタイズし、
 * それを OS が見つけてこのアプリの中継サービスを起こす。
 */
@SuppressLint("MissingPermission", "SetTextI18n")
class MainActivity : Activity() {
    companion object {
        private const val REQ_ASSOCIATE = 1
        private const val REQ_PERMS = 2
    }

    private lateinit var device: TextView
    private lateinit var status: TextView
    private lateinit var log: TextView
    private lateinit var always: Switch
    private val refresh: () -> Unit = { render() }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (16 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        fun text(size: Float) = TextView(this).apply {
            textSize = size
            setPadding(0, pad / 2, 0, pad / 2)
        }
        fun button(label: String, f: () -> Unit) = Button(this).apply {
            text = label
            setOnClickListener { f() }
        }
        root.addView(text(20f).apply { text = "Kindle の中継" })
        root.addView(
            text(14f).apply {
                text = "Wi-Fi の無いところで、Kindle がこのスマホ経由でネットにつながります。" +
                    "最初に Kindle を登録すれば、あとはスマホを置いたままで動きます（Bluetooth はオンのままにしてください）。"
            },
        )
        device = text(16f)
        root.addView(device)
        root.addView(button("Kindle を登録する") { withPerms { associate() } })
        always = Switch(this).apply {
            text = "いつも待ち受ける（登録のしくみが働かない機種向け。電池を少し多く使う）"
            setOnCheckedChangeListener { _, on ->
                if (on == Relay.always(this@MainActivity)) return@setOnCheckedChangeListener
                Relay.setAlways(this@MainActivity, on)
                if (on && Relay.address(this@MainActivity) != null) withPerms { RelayService.start(this@MainActivity, "always") }
            }
        }
        root.addView(always)
        val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        row.addView(button("今すぐ探す") { withPerms { RelayService.start(this, "manual") } })
        row.addView(button("止める") { RelayService.stop(this) })
        root.addView(row)
        status = text(16f)
        root.addView(status)
        log = text(12f).apply {
            typeface = android.graphics.Typeface.MONOSPACE
            gravity = Gravity.START
        }
        root.addView(log)
        setContentView(ScrollView(this).apply { addView(root) })
    }

    override fun onResume() {
        super.onResume()
        Relay.listen(refresh)
        render()
    }

    override fun onPause() {
        Relay.unlisten(refresh)
        super.onPause()
    }

    private fun render() {
        val a = Relay.address(this)
        device.text = if (a == null) "登録した Kindle: まだありません" else "登録した Kindle: ${Relay.name(this) ?: ""} $a"
        always.isChecked = Relay.always(this)
        status.text = "状態: " + Relay.status
        log.text = Relay.logText()
    }

    // ---- 権限

    private var afterPerms: (() -> Unit)? = null

    private fun withPerms(f: () -> Unit) {
        val need = mutableListOf<String>()
        if (Build.VERSION.SDK_INT >= 31) {
            need += Manifest.permission.BLUETOOTH_SCAN
            need += Manifest.permission.BLUETOOTH_CONNECT
        } else {
            need += Manifest.permission.ACCESS_FINE_LOCATION
        }
        if (Build.VERSION.SDK_INT >= 33) need += Manifest.permission.POST_NOTIFICATIONS
        val missing = need.filter { checkSelfPermission(it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isEmpty()) {
            f()
            return
        }
        afterPerms = f
        requestPermissions(missing.toTypedArray(), REQ_PERMS)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQ_PERMS) return
        val bt = permissions.indices.filter { permissions[it] != Manifest.permission.POST_NOTIFICATIONS }
        if (bt.all { grantResults[it] == PackageManager.PERMISSION_GRANTED }) {
            afterPerms?.invoke()
        } else {
            Toast.makeText(this, "Bluetooth の権限が要ります", Toast.LENGTH_LONG).show()
        }
        afterPerms = null
    }

    // ---- 登録（コンパニオン端末）

    private fun associate() {
        val cdm = getSystemService(CompanionDeviceManager::class.java)
        val filter = BluetoothLeDeviceFilter.Builder()
            .setScanFilter(ScanFilter.Builder().setServiceUuid(ParcelUuid(Relay.SERVICE_UUID)).build())
            .build()
        val req = AssociationRequest.Builder().addDeviceFilter(filter).setSingleDevice(false).build()
        Relay.log("登録: Kindle を探しています（Kindle で sh relay.sh start を動かしておく）")
        @Suppress("DEPRECATION")
        cdm.associate(
            req,
            object : CompanionDeviceManager.Callback() {
                @Deprecated("Android 13 からは onAssociationPending")
                override fun onDeviceFound(chooserLauncher: IntentSender) {
                    startIntentSenderForResult(chooserLauncher, REQ_ASSOCIATE, null, 0, 0, 0)
                }

                override fun onFailure(error: CharSequence?) {
                    Relay.log("登録できない: $error")
                }
            },
            null,
        )
    }

    @Deprecated("Activity の結果")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_ASSOCIATE || resultCode != RESULT_OK || data == null) return
        @Suppress("DEPRECATION")
        val dev: BluetoothDevice? = when (val x = data.getParcelableExtra<Parcelable>(CompanionDeviceManager.EXTRA_DEVICE)) {
            is ScanResult -> x.device
            is BluetoothDevice -> x
            else -> null
        }
        if (dev == null) {
            Relay.log("登録: 端末が分かりません")
            return
        }
        val name = try {
            dev.name
        } catch (_: SecurityException) {
            null
        }
        Relay.setDevice(this, dev.address, name)
        Relay.log("登録した: ${name ?: ""} ${dev.address}")
        if (Build.VERSION.SDK_INT >= 31) {
            try {
                @Suppress("DEPRECATION")
                getSystemService(CompanionDeviceManager::class.java).startObservingDevicePresence(dev.address)
                Relay.log("Kindle が現れるのを OS に見張ってもらいます")
            } catch (e: Exception) {
                Relay.log("見張りを頼めない: ${e.message}（「いつも待ち受ける」を使ってください）")
            }
        } else {
            Relay.setAlways(this, true)
            Relay.log("この Android では「いつも待ち受ける」で動かします")
        }
        RelayService.start(this, "registered")
        render()
    }
}
