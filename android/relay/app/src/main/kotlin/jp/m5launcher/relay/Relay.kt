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

    // ---- 画面に出す状態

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

    fun log(s: String) {
        synchronized(lines) {
            lines.addLast(fmt.format(Date()) + " " + s)
            while (lines.size > 60) lines.removeFirst()
        }
        android.util.Log.i("M5Relay", s)
        notifyListeners()
    }

    fun logText(): String = synchronized(lines) { lines.reversed().joinToString("\n") }

    fun listen(l: () -> Unit) = synchronized(listeners) { listeners.add(l) }
    fun unlisten(l: () -> Unit) = synchronized(listeners) { listeners.remove(l) }

    private fun notifyListeners() {
        val ls = synchronized(listeners) { listeners.toList() }
        main.post { ls.forEach { it() } }
    }
}
