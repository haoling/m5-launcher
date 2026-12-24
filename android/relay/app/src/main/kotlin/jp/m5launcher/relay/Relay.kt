package jp.m5launcher.relay

import android.content.Context
import android.os.Handler
import android.os.Looper
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.UUID

/** アプリ全体で共有する設定と状態。 */
object Relay {
    /** Kindle がアドバタイズに入れる目印（kindle/runtime/btrelay/coc.py の RELAY_UUID_STR と同じ）。 */
    val SERVICE_UUID: UUID = UUID.fromString("a0f2e7c1-5b6d-4c38-9e0a-6b3d2f1c8e01")
    /** Kindle が待つ L2CAP の PSM（coc.py の PSM と同じ）。 */
    const val PSM = 0x0085

    private const val PREFS = "relay"

    fun prefs(c: Context) = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun address(c: Context): String? = prefs(c).getString("address", null)
    fun name(c: Context): String? = prefs(c).getString("name", null)
    fun setDevice(c: Context, address: String?, name: String?) =
        prefs(c).edit().putString("address", address).putString("name", name).apply()

    /** いつも待ち受ける（コンパニオン端末のしくみが使えない機種、または確実にしたいとき）。 */
    fun always(c: Context) = prefs(c).getBoolean("always", false)
    fun setAlways(c: Context, v: Boolean) = prefs(c).edit().putBoolean("always", v).apply()

    /** OpenObserve の送り先（未設定なら送らない）。 */
    fun o2(c: Context): Telemetry.Config {
        val p = prefs(c)
        return Telemetry.Config(
            url = p.getString("o2_url", "") ?: "",
            org = p.getString("o2_org", "") ?: "",
            user = p.getString("o2_user", "") ?: "",
            token = p.getString("o2_token", "") ?: "",
            resource = mapOf(
                "host.name" to (android.os.Build.MANUFACTURER + " " + android.os.Build.MODEL),
                "os.version" to ("Android " + android.os.Build.VERSION.RELEASE),
                "service.version" to versionName(c),
            ),
        )
    }

    fun setO2(c: Context, url: String, org: String, user: String, token: String?) {
        val e = prefs(c).edit().putString("o2_url", url.trim()).putString("o2_org", org.trim())
            .putString("o2_user", user.trim())
        if (token != null) e.putString("o2_token", token.trim()) // 空欄のままなら前のトークンを残す
        e.apply()
    }

    private fun versionName(c: Context) = try {
        c.packageManager.getPackageInfo(c.packageName, 0).versionName ?: ""
    } catch (_: Exception) {
        ""
    }

    // ---- 画面に出す状態

    /** 今の速さ（バイト/秒、直近 1 秒）と合計。 */
    @Volatile var rateDown = 0.0
    @Volatile var rateUp = 0.0
    @Volatile var totalDown = 0L
    @Volatile var totalUp = 0L
    @Volatile var o2Status: String = ""


    @Volatile var status: String = "止まっています"
        private set
    private val lines = ArrayDeque<String>()
    private val listeners = mutableSetOf<() -> Unit>()
    private val main = Handler(Looper.getMainLooper())
    private val fmt = SimpleDateFormat("HH:mm:ss", Locale.JAPAN)

    fun setStatus(s: String) {
        status = s
        notifyListeners()
    }

    fun touch() = notifyListeners()

    fun human(n: Double): String = when {
        n < 1024 -> "%.0fB".format(n)
        n < 1024 * 1024 -> "%.1fKB".format(n / 1024)
        else -> "%.2fMB".format(n / 1048576)
    }

    fun log(s: String, toO2: Boolean = true) {
        synchronized(lines) {
            lines.addLast(fmt.format(Date()) + " " + s)
            while (lines.size > 60) lines.removeFirst()
        }
        android.util.Log.i("M5Relay", s)
        if (toO2) sink?.invoke(s)
        notifyListeners()
    }

    /** ログの行を OpenObserve にも送る先（RelayService が設定する）。 */
    @Volatile var sink: ((String) -> Unit)? = null

    fun logText(): String = synchronized(lines) { lines.reversed().joinToString("\n") }

    fun listen(l: () -> Unit) = synchronized(listeners) { listeners.add(l) }
    fun unlisten(l: () -> Unit) = synchronized(listeners) { listeners.remove(l) }

    private fun notifyListeners() {
        val ls = synchronized(listeners) { listeners.toList() }
        main.post { ls.forEach { it() } }
    }
}
