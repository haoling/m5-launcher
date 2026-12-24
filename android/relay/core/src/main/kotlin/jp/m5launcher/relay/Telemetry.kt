package jp.m5launcher.relay

import java.net.HttpURLConnection
import java.net.URI
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong

/**
 * 中継の様子を OpenObserve へ送る（OTLP/HTTP の JSON）。
 *
 * - トレース: 1 本 = 1 スパン（相手先・バイト数・つながるまでの時間・エラー）
 * - アクセスログ: 1 本 = 1 行（スパンと trace_id でつながる）
 * - メトリクス: 1 分ごとに、送受信の合計（累積）・その 1 分の速さ・本数・つながっているか
 *
 * 送り先は `<url>/api/<組織>/v1/{traces,logs,metrics}`。認証は Basic（サービスアカウントのメールとトークン）。
 * 送れなければ捨てる（溜めるのは 500 件まで）。スマホがオフラインでも中継は止めない。
 */
class Telemetry(
    private val config: Config,
    private val log: (String) -> Unit = {},
) {
    data class Config(
        val url: String, // 例: https://o2.example.jp
        val org: String,
        val user: String,
        val token: String,
        val stream: String = "m5_relay",
        val service: String = "m5-relay",
        val resource: Map<String, String> = emptyMap(), // 端末名など
    ) {
        val ok get() = url.isNotBlank() && org.isNotBlank() && user.isNotBlank() && token.isNotBlank()
    }

    // ---- 数え上げ（Mux から足す）

    val bytesDown = AtomicLong()
    val bytesUp = AtomicLong()
    val streams = AtomicLong()
    val failures = AtomicLong()
    @Volatile var connected = false
    @Volatile var active = 0
    @Volatile var kindle: String = ""

    private val spans = ArrayList<String>()
    private val logs = ArrayList<String>()
    private val pool = Executors.newSingleThreadScheduledExecutor { r -> Thread(r, "telemetry").apply { isDaemon = true } }
    private val rnd = SecureRandom()
    private val startNs = System.currentTimeMillis() * 1_000_000
    private var lastDown = 0L
    private var lastUp = 0L
    private var lastAt = System.nanoTime()
    @Volatile var sent = 0L
    @Volatile var lastError: String? = null

    fun start() {
        pool.scheduleWithFixedDelay({ flush(false) }, 15, 15, TimeUnit.SECONDS)
        pool.scheduleWithFixedDelay({ metrics() }, 60, 60, TimeUnit.SECONDS)
    }

    fun stop() {
        pool.execute { metrics(); flush(true) }
        pool.shutdown()
        try {
            pool.awaitTermination(10, TimeUnit.SECONDS)
        } catch (_: InterruptedException) {
        }
    }

    /** 1 本終わったとき。 */
    fun record(r: StreamRecord) {
        streams.incrementAndGet()
        if (r.error != null && r.connectMs < 0) failures.incrementAndGet()
        val traceId = hex(16)
        val spanId = hex(8)
        val startNano = r.startMs * 1_000_000
        val endNano = (r.startMs + r.durationMs) * 1_000_000
        val i = r.target.lastIndexOf(':')
        val host = if (i > 0) r.target.substring(0, i) else r.target
        val port = r.target.substring(i + 1).toLongOrNull() ?: 0
        val attrs = listOf(
            attr("server.address", host),
            attrInt("server.port", port),
            attrInt("relay.bytes.down", r.bytesDown),
            attrInt("relay.bytes.up", r.bytesUp),
            attrInt("relay.connect_ms", r.connectMs),
            attrInt("relay.duration_ms", r.durationMs),
            attr("relay.kindle", kindle),
        ) + (r.error?.let { listOf(attr("error.message", it)) } ?: emptyList())
        val status = if (r.error != null && r.connectMs < 0) """{"code":2,"message":${q(r.error)}}""" else """{"code":1}"""
        val span = """{"traceId":"$traceId","spanId":"$spanId","name":${q("CONNECT " + r.target)},"kind":3,""" +
            """"startTimeUnixNano":"$startNano","endTimeUnixNano":"$endNano","attributes":[${attrs.joinToString(",")}],""" +
            """"status":$status}"""
        val secs = r.durationMs / 1000.0
        val body = "${r.target} ${if (r.error == null) "ok" else r.error} " +
            "down=${r.bytesDown} up=${r.bytesUp} ${"%.2f".format(secs)}s" +
            (if (r.connectMs >= 0) " connect=${r.connectMs}ms" else "")
        val sev = if (r.error != null) 13 else 9 // WARN / INFO
        val logRec = """{"timeUnixNano":"$endNano","severityNumber":$sev,"severityText":"${if (sev == 13) "WARN" else "INFO"}",""" +
            """"body":{"stringValue":${q(body)}},"attributes":[${attrs.joinToString(",")}],""" +
            """"traceId":"$traceId","spanId":"$spanId"}"""
        synchronized(this) {
            if (spans.size < 500) spans.add(span)
            if (logs.size < 500) logs.add(logRec)
        }
    }

    /** アプリのログの 1 行（画面の「ログ」と同じもの）。log.kind=app で、アクセスログ（log.kind なし）と分けられる。 */
    fun appLog(text: String) {
        val now = System.currentTimeMillis() * 1_000_000
        val rec = """{"timeUnixNano":"$now","severityNumber":9,"severityText":"INFO",""" +
            """"body":{"stringValue":${q(text)}},"attributes":[${attr("log.kind", "app")},${attr("relay.kindle", kindle)}]}"""
        synchronized(this) {
            if (logs.size < 500) logs.add(rec)
        }
    }

    /** 溜まったスパンとログを送る。 */
    fun flush(final: Boolean) {
        if (!config.ok) return
        val (sp, lg) = synchronized(this) {
            val a = ArrayList(spans)
            val b = ArrayList(logs)
            spans.clear()
            logs.clear()
            a to b
        }
        if (sp.isNotEmpty()) {
            post(
                "traces",
                """{"resourceSpans":[{"resource":${resource()},"scopeSpans":[{"scope":{"name":"m5-relay"},"spans":[${sp.joinToString(",")}]}]}]}""",
            )
        }
        if (lg.isNotEmpty()) {
            post(
                "logs",
                """{"resourceLogs":[{"resource":${resource()},"scopeLogs":[{"scope":{"name":"m5-relay"},"logRecords":[${lg.joinToString(",")}]}]}]}""",
            )
        }
    }

    fun metrics() {
        if (!config.ok) return
        val now = System.nanoTime()
        val dt = maxOf(1.0, (now - lastAt) / 1e9)
        val d = bytesDown.get()
        val u = bytesUp.get()
        val rateDown = (d - lastDown) / dt
        val rateUp = (u - lastUp) / dt
        lastDown = d
        lastUp = u
        lastAt = now
        val t = System.currentTimeMillis() * 1_000_000
        fun sum(name: String, unit: String, v: Long) =
            """{"name":"$name","unit":"$unit","sum":{"aggregationTemporality":2,"isMonotonic":true,""" +
                """"dataPoints":[{"startTimeUnixNano":"$startNs","timeUnixNano":"$t","asInt":"$v"}]}}"""
        fun gauge(name: String, unit: String, v: Double) =
            """{"name":"$name","unit":"$unit","gauge":{"dataPoints":[{"timeUnixNano":"$t","asDouble":$v}]}}"""
        val ms = listOf(
            sum("relay_bytes_down_total", "By", d),
            sum("relay_bytes_up_total", "By", u),
            sum("relay_streams_total", "1", streams.get()),
            sum("relay_failures_total", "1", failures.get()),
            gauge("relay_rate_down", "By/s", rateDown),
            gauge("relay_rate_up", "By/s", rateUp),
            gauge("relay_streams_active", "1", active.toDouble()),
            gauge("relay_connected", "1", if (connected) 1.0 else 0.0),
        )
        post(
            "metrics",
            """{"resourceMetrics":[{"resource":${resource()},"scopeMetrics":[{"scope":{"name":"m5-relay"},"metrics":[${ms.joinToString(",")}]}]}]}""",
        )
    }

    private fun resource(): String {
        val a = mutableListOf(attr("service.name", config.service))
        for ((k, v) in config.resource) a += attr(k, v)
        if (kindle.isNotEmpty()) a += attr("relay.kindle", kindle)
        return """{"attributes":[${a.joinToString(",")}]}"""
    }

    private fun post(kind: String, json: String) {
        val url = config.url.trimEnd('/') + "/api/" + config.org + "/v1/" + kind
        try {
            val c = URI(url).toURL().openConnection() as HttpURLConnection
            c.requestMethod = "POST"
            c.connectTimeout = 15_000
            c.readTimeout = 15_000
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.setRequestProperty("stream-name", config.stream)
            val auth = Base64.getEncoder().encodeToString("${config.user}:${config.token}".toByteArray())
            c.setRequestProperty("Authorization", "Basic $auth")
            c.outputStream.use { it.write(json.toByteArray()) }
            val code = c.responseCode
            if (code !in 200..299) {
                val err = (c.errorStream ?: c.inputStream)?.use { String(it.readBytes()) }?.take(200)
                lastError = "$kind: HTTP $code $err"
                log("OpenObserve に送れない（$kind）: HTTP $code $err")
            } else {
                sent++
                lastError = null
            }
            c.disconnect()
        } catch (e: Exception) {
            lastError = "$kind: ${e.message}"
            log("OpenObserve に送れない（$kind）: ${e.message}")
        }
    }

    private fun hex(n: Int): String {
        val b = ByteArray(n)
        rnd.nextBytes(b)
        return b.joinToString("") { "%02x".format(it) }
    }

    private fun attr(k: String, v: String) = """{"key":"$k","value":{"stringValue":${q(v)}}}"""
    private fun attrInt(k: String, v: Long) = """{"key":"$k","value":{"intValue":"$v"}}"""

    private fun q(s: String): String {
        val sb = StringBuilder("\"")
        for (ch in s) {
            when {
                ch == '"' -> sb.append("\\\"")
                ch == '\\' -> sb.append("\\\\")
                ch < ' ' -> sb.append("\\u%04x".format(ch.code))
                else -> sb.append(ch)
            }
        }
        return sb.append('"').toString()
    }
}
