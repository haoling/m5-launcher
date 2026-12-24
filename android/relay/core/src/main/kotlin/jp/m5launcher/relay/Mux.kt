package jp.m5launcher.relay

import java.io.DataInputStream
import java.io.EOFException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.atomic.AtomicLong

/**
 * スマホ側の中継の中身。Kindle とのバイト列（BLE の L2CAP など）の上で、Kindle に頼まれた相手先と
 * TCP でつなぎ、バイトを右から左へ流すだけ。TLS は Kindle の curl が話すので、中身は見ない。
 *
 * フレームの約束は PROTOCOL.md（Kindle 側は kindle/runtime/btrelay/proxy.py）。
 */
class Mux(
    private val input: InputStream,
    private val output: OutputStream,
    private val log: (String) -> Unit = {},
    private val connect: (String, Int) -> Socket = ::defaultConnect,
) {
    companion object {
        const val VERSION = 1
        const val HELLO = 1
        const val OPEN = 2
        const val OPENED = 3
        const val FAIL = 4
        const val DATA = 5
        const val EOF = 6
        const val CLOSE = 7
        const val ACK = 8
        const val PING = 9
        const val PONG = 10

        const val WINDOW = 128 * 1024
        const val CHUNK = 2048
        const val ACK_EVERY = 16 * 1024

        fun defaultConnect(host: String, port: Int): Socket {
            val s = Socket()
            s.tcpNoDelay = true
            s.connect(InetSocketAddress(host, port), 15_000)
            return s
        }
    }

    /** 通した本数・バイト数（画面と通知に出す）。 */
    val opened = AtomicLong()
    val bytesDown = AtomicLong() // 相手先 → Kindle
    val bytesUp = AtomicLong() // Kindle → 相手先
    val failed = AtomicLong()
    @Volatile var kindleHello: String? = null
    var onChange: () -> Unit = {}
    /** 1 本終わるたびに呼ぶ（OpenObserve へのアクセスログ・トレース）。 */
    var onStreamEnd: (StreamRecord) -> Unit = {}

    /** 今つながっている本数。 */
    fun active() = streams.size

    private val streams = ConcurrentHashMap<Int, Stream>()
    private val pool = Executors.newCachedThreadPool { r -> Thread(r, "relay-stream").apply { isDaemon = true } }
    @Volatile private var closed = false

    private object Shutdown

    private inner class Stream(val sid: Int, val target: String) {
        val startMs = System.currentTimeMillis()
        val startNs = System.nanoTime()
        var connectMs = -1L
        val down = AtomicLong()
        val up = AtomicLong()
        @Volatile var error: String? = null
        @Volatile var reported = false
        @Volatile var sock: Socket? = null
        private val lock = Object()
        private var txWin = WINDOW // Kindle へまだ送ってよいバイト数
        val toServer = LinkedBlockingQueue<Any>() // ByteArray か Shutdown
        @Volatile var gone = false

        fun addWindow(n: Int) = synchronized(lock) {
            txWin += n
            lock.notifyAll()
        }

        private fun takeWindow(max: Int): Int = synchronized(lock) {
            while (txWin <= 0 && !gone && !closed) lock.wait(1000)
            if (gone || closed) return 0
            val n = minOf(max, txWin)
            txWin -= n
            n
        }

        fun start(host: String, port: Int) {
            val s = try {
                connect(host, port)
            } catch (e: Exception) {
                log("#$sid $target つなげない: ${e.message}")
                send(FAIL, sid, (e.message ?: e.javaClass.simpleName).toByteArray())
                streams.remove(sid)
                failed.incrementAndGet()
                error = "connect: " + (e.message ?: e.javaClass.simpleName)
                report()
                return
            }
            if (gone || closed) {
                s.close()
                return
            }
            sock = s
            connectMs = (System.nanoTime() - startNs) / 1_000_000
            send(OPENED, sid)
            pool.execute { writer(s) }
            reader(s)
        }

        /** 相手先 → Kindle。 */
        private fun reader(s: Socket) {
            val buf = ByteArray(CHUNK)
            try {
                val ins = s.getInputStream()
                while (!gone && !closed) {
                    val room = takeWindow(CHUNK)
                    if (room == 0) break
                    val n = ins.read(buf, 0, room)
                    if (n < 0) {
                        addWindow(room)
                        send(EOF, sid)
                        return
                    }
                    if (n < room) addWindow(room - n)
                    bytesDown.addAndGet(n.toLong())
                    down.addAndGet(n.toLong())
                    send(DATA, sid, buf.copyOf(n))
                }
            } catch (e: Exception) {
                if (!gone && !closed) {
                    log("#$sid 読めない: ${e.message}")
                    error = "read: ${e.message}"
                    abort(true)
                }
            }
        }

        /** Kindle → 相手先。書けたぶんだけ ACK を返す。 */
        private fun writer(s: Socket) {
            try {
                val out = s.getOutputStream()
                var unacked = 0
                while (!gone && !closed) {
                    val item = toServer.poll(1, java.util.concurrent.TimeUnit.SECONDS) ?: continue
                    if (item === Shutdown) {
                        out.flush()
                        s.shutdownOutput()
                        break
                    }
                    val b = item as ByteArray
                    out.write(b)
                    unacked += b.size
                    bytesUp.addAndGet(b.size.toLong())
                    up.addAndGet(b.size.toLong())
                    if (unacked >= ACK_EVERY || toServer.isEmpty()) {
                        out.flush()
                        send(ACK, sid, intBytes(unacked))
                        unacked = 0
                    }
                }
            } catch (e: Exception) {
                if (!gone && !closed) {
                    log("#$sid 書けない: ${e.message}")
                    error = "write: ${e.message}"
                    abort(true)
                }
            }
        }

        fun abort(tellKindle: Boolean) {
            if (gone) return
            gone = true
            streams.remove(sid)
            synchronized(lock) { lock.notifyAll() }
            try {
                sock?.close()
            } catch (_: Exception) {
            }
            if (tellKindle) send(CLOSE, sid)
            report()
            onChange()
        }

        fun report() {
            if (reported) return
            reported = true
            try {
                onStreamEnd(
                    StreamRecord(
                        target, startMs, (System.nanoTime() - startNs) / 1_000_000, connectMs,
                        down.get(), up.get(), error,
                    ),
                )
            } catch (_: Exception) {
            }
        }
    }

    /** つながっている間ずっと読み続ける。切れたら戻る。 */
    fun run() {
        send(HELLO, 0, "{\"v\":$VERSION,\"app\":\"m5-relay\"}".toByteArray())
        // 1 バイトずつの read が Bluetooth のソケットまで届かないよう、まとめて読む
        val din = DataInputStream(java.io.BufferedInputStream(input, 65536))
        try {
            while (!closed) {
                val t = din.readUnsignedByte()
                val sid = din.readUnsignedByte()
                val n = din.readUnsignedShort()
                val p = ByteArray(n)
                din.readFully(p)
                frame(t, sid, p)
            }
        } catch (_: EOFException) {
        } catch (e: Exception) {
            if (!closed) log("切れた: ${e.message}")
        } finally {
            close()
        }
    }

    fun close() {
        if (closed) return
        closed = true
        for (s in streams.values.toList()) {
            if (s.error == null) s.error = "link lost"
            s.abort(false)
        }
        pool.shutdownNow()
        onChange()
    }

    private fun frame(t: Int, sid: Int, p: ByteArray) {
        when (t) {
            HELLO -> {
                kindleHello = String(p)
                log("Kindle: ${kindleHello}")
                onChange()
            }
            PING -> send(PONG, sid, p)
            PONG -> {}
            OPEN -> {
                val target = String(p)
                val i = target.lastIndexOf(':')
                val host = target.substring(0, maxOf(i, 0)).removePrefix("[").removeSuffix("]")
                val port = target.substring(i + 1).toIntOrNull()
                if (i <= 0 || port == null || streams.containsKey(sid)) {
                    send(FAIL, sid, "bad target".toByteArray())
                    return
                }
                val s = Stream(sid, target)
                streams[sid] = s
                opened.incrementAndGet()
                log("#$sid $target")
                onChange()
                pool.execute { s.start(host, port) }
            }
            else -> {
                val s = streams[sid] ?: run {
                    if (t == DATA) send(CLOSE, sid)
                    return
                }
                when (t) {
                    DATA -> s.toServer.put(p)
                    EOF -> s.toServer.put(Shutdown)
                    ACK -> if (p.size == 4) s.addWindow(readInt(p))
                    CLOSE -> s.abort(false)
                }
            }
        }
    }

    private fun send(t: Int, sid: Int, p: ByteArray = ByteArray(0)) {
        if (closed) return
        val f = ByteArray(4 + p.size)
        f[0] = t.toByte()
        f[1] = sid.toByte()
        f[2] = (p.size shr 8).toByte()
        f[3] = p.size.toByte()
        System.arraycopy(p, 0, f, 4, p.size)
        try {
            synchronized(output) {
                output.write(f)
                output.flush()
            }
        } catch (e: Exception) {
            if (!closed) {
                log("Kindle へ書けない: ${e.message}")
                pool.execute { close() }
            }
        }
    }

    private fun intBytes(v: Int) = byteArrayOf((v shr 24).toByte(), (v shr 16).toByte(), (v shr 8).toByte(), v.toByte())

    private fun readInt(p: ByteArray) =
        ((p[0].toInt() and 0xFF) shl 24) or ((p[1].toInt() and 0xFF) shl 16) or
            ((p[2].toInt() and 0xFF) shl 8) or (p[3].toInt() and 0xFF)
}

/** 1 本ぶんの記録。durationMs は始まりから終わりまで、connectMs は相手先につながるまで（つなげなければ -1）。 */
data class StreamRecord(
    val target: String,
    val startMs: Long,
    val durationMs: Long,
    val connectMs: Long,
    val bytesDown: Long,
    val bytesUp: Long,
    val error: String?,
)
