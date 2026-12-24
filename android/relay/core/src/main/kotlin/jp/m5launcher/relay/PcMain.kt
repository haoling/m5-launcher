package jp.m5launcher.relay

import java.net.Socket

/**
 * PC で試す: TCP でつないだ先（疑似スマホが BLE の L2CAP を TCP に出したもの）を Kindle とみなして中継する。
 *   java -cp core.jar jp.m5launcher.relay.PcMainKt 127.0.0.1 9876
 */
fun main(args: Array<String>) {
    val host = args.getOrElse(0) { "127.0.0.1" }
    val port = args.getOrElse(1) { "9876" }.toInt()
    val s = Socket(host, port)
    s.tcpNoDelay = true
    val mux = Mux(s.getInputStream(), s.getOutputStream(), log = { System.err.println("mux: $it") })
    mux.run()
    System.err.println("mux: 終わり（本数 ${mux.opened.get()} 下り ${mux.bytesDown.get()} 上り ${mux.bytesUp.get()}）")
}
