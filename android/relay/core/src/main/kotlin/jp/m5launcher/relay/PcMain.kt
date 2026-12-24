package jp.m5launcher.relay

import java.net.Socket

/**
 * PC で試す: TCP でつないだ先（疑似スマホが BLE の L2CAP を TCP に出したもの）を Kindle とみなして中継する。
 *   java -cp core.jar jp.m5launcher.relay.PcMainKt 127.0.0.1 9876
 * 環境変数 O2_URL・O2_ORG・O2_USER・O2_TOKEN があれば、OpenObserve へも送る（終わるときにまとめて）。
 */
fun main(args: Array<String>) {
    val host = args.getOrElse(0) { "127.0.0.1" }
    val port = args.getOrElse(1) { "9876" }.toInt()
    val log = { m: String -> System.err.println("mux: $m") }
    val cfg = Telemetry.Config(
        System.getenv("O2_URL") ?: "", System.getenv("O2_ORG") ?: "",
        System.getenv("O2_USER") ?: "", System.getenv("O2_TOKEN") ?: "",
        resource = mapOf("host.name" to "pc-sim"),
    )
    val tel = if (cfg.ok) Telemetry(cfg, log) else null
    val s = Socket(host, port)
    s.tcpNoDelay = true
    val mux = Mux(s.getInputStream(), s.getOutputStream(), log = log)
    if (tel != null) {
        tel.connected = true
        mux.onStreamEnd = { tel.record(it) }
        Runtime.getRuntime().addShutdownHook(Thread { finish(tel, mux) })
    }
    mux.run()
    if (tel != null) finish(tel, mux)
    System.err.println("mux: 終わり（本数 ${mux.opened.get()} 下り ${mux.bytesDown.get()} 上り ${mux.bytesUp.get()}）")
}

private var finished = false

@Synchronized
private fun finish(tel: Telemetry, mux: Mux) {
    if (finished) return
    finished = true
    tel.bytesDown.set(mux.bytesDown.get())
    tel.bytesUp.set(mux.bytesUp.get())
    tel.metrics()
    tel.flush(true)
}
