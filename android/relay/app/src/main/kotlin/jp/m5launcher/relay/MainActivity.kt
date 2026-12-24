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
import android.text.InputType
import android.widget.Button
import android.widget.EditText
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
    private lateinit var traffic: TextView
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
        traffic = text(15f).apply { typeface = android.graphics.Typeface.MONOSPACE }
        root.addView(traffic)
        root.addView(text(18f).apply { text = "OpenObserve へ送る" })
        root.addView(
            text(13f).apply {
                text = "1 本ごとのトレースとアクセスログ、1 分ごとのメトリクス（送受信の量・速さ・本数）を OTLP で送ります。" +
                    "空欄なら送りません。設定は次に中継を始めたときから効きます。"
            },
        )
        val cfg = Relay.o2(this)
        fun field(hint: String, value: String, secret: Boolean = false) = EditText(this).apply {
            this.hint = hint
            setText(value)
            isSingleLine = true
            inputType = if (secret) InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
        }
        val url = field("URL（例: https://o2.example.jp）", cfg.url)
        val org = field("組織（例: m5-relay）", cfg.org)
        val user = field("サービスアカウントのメール", cfg.user)
        val token = field(if (cfg.token.isEmpty()) "トークン" else "トークン（入れ直すときだけ）", "", secret = true)
        listOf(url, org, user, token).forEach { root.addView(it) }
        root.addView(
            button("保存") {
                Relay.setO2(this, url.text.toString(), org.text.toString(), user.text.toString(),
                    token.text.toString().ifBlank { null })
                token.setText("")
                token.hint = "トークン（入れ直すときだけ）"
                Toast.makeText(this, "保存しました（次に中継を始めたときから送ります）", Toast.LENGTH_SHORT).show()
            },
        )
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
        traffic.text = "↓ ${Relay.human(Relay.rateDown)}/s  ↑ ${Relay.human(Relay.rateUp)}/s\n" +
            "合計 ↓ ${Relay.human(Relay.totalDown.toDouble())}  ↑ ${Relay.human(Relay.totalUp.toDouble())}" +
            (if (Relay.o2Status.isNotEmpty()) "\n" + Relay.o2Status else "")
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
