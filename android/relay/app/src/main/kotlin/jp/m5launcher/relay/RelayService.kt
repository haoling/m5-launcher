package jp.m5launcher.relay

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.ParcelUuid
import android.os.PowerManager
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Kindle とつないで中継する常駐サービス（通知を 1 つ出す）。
 *
 * 登録した Kindle を探し（アドバタイズに目印の UUID）、L2CAP（PSM 0x0085）を開いて Mux を動かす。
 * 切れたら探し直す。「いつも待ち受ける」でなければ、しばらく見つからないと自分で終わる
 * （次に Kindle が現れたら、コンパニオン端末のしくみがまた起こす）。
 */
@SuppressLint("MissingPermission")
class RelayService : Service() {
    companion object {
        private const val CHANNEL = "relay"
        private const val NOTE_ID = 1
        private const val GIVE_UP_MS = 3 * 60 * 1000L // 見つからなければ終わるまで

        fun start(c: Context, why: String) {
            val i = Intent(c, RelayService::class.java).putExtra("why", why)
            c.startForegroundService(i)
        }

        fun stop(c: Context) {
            c.stopService(Intent(c, RelayService::class.java))
        }

        @Volatile var running = false
            private set
    }

    @Volatile private var worker: Thread? = null
    @Volatile private var stopping = false
    @Volatile private var socket: BluetoothSocket? = null
    @Volatile private var mux: Mux? = null
    private var wake: PowerManager.WakeLock? = null
    @Volatile private var busyAt = 0L
    private var lastNote = 0L
    private var tel: Telemetry? = null
    private var baseDown = 0L // 前のつながりまでの合計
    private var baseUp = 0L
    private val ticker = android.os.Handler(android.os.Looper.getMainLooper())
    private var prevDown = 0L
    private var prevUp = 0L
    private var prevAt = System.nanoTime()
    private val tick = object : Runnable {
        override fun run() {
            val (m, d, u) = synchronized(this@RelayService) {
                val m = mux
                Triple(m, baseDown + (m?.bytesDown?.get() ?: 0), baseUp + (m?.bytesUp?.get() ?: 0))
            }
            val now = System.nanoTime()
            val dt = maxOf(0.2, (now - prevAt) / 1e9)
            Relay.rateDown = (d - prevDown) / dt
            Relay.rateUp = (u - prevUp) / dt
            Relay.totalDown = d
            Relay.totalUp = u
            prevDown = d
            prevUp = u
            prevAt = now
            if ((m?.active() ?: 0) > 0) {
                busyAt = System.currentTimeMillis()
            } else if (System.currentTimeMillis() - busyAt > 30_000) {
                releaseWake()
            }
            tel?.let {
                it.bytesDown.set(d)
                it.bytesUp.set(u)
                it.active = m?.active() ?: 0
                it.connected = m != null
                Relay.o2Status = it.lastError?.let { e -> "OpenObserve: 送れない（$e）" } ?: "OpenObserve: 送信 ${it.sent} 回"
            }
            Relay.touch()
            ticker.postDelayed(this, 1000)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "Kindle の中継", NotificationManager.IMPORTANCE_LOW).apply {
                setShowBadge(false)
            },
        )
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        startForeground(NOTE_ID, note("Kindle を探しています"), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        running = true
        if (worker == null) {
            stopping = false
            val cfg = Relay.o2(this)
            // Telemetry 自身の知らせ（送れない など）は画面のログだけに出す（OpenObserve に送ると、送れないたびに増えるので）
            tel = if (cfg.ok) Telemetry(cfg) { Relay.log(it, toO2 = false) }.also { it.start() } else null
            Relay.sink = tel?.let { t -> { line: String -> t.appLog(line) } }
            Relay.o2Status = if (cfg.ok) "OpenObserve: 送る" else ""
            ticker.post(tick)
            Relay.log("始める（${intent?.getStringExtra("why") ?: "?"}）")
            worker = Thread({ loop() }, "relay-worker").also { it.start() }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        stopping = true
        running = false
        mux?.close()
        try {
            socket?.close()
        } catch (_: Exception) {
        }
        worker?.interrupt()
        ticker.removeCallbacks(tick)
        Relay.sink = null
        tel?.let { t -> Thread { t.stop() }.start() }
        tel = null
        releaseWake()
        Relay.setStatus("止まっています")
        Relay.log("止めた")
        super.onDestroy()
    }

    private fun loop() {
        var lastSeen = System.currentTimeMillis()
        try {
            while (!stopping) {
                val addr = Relay.address(this)
                if (addr == null) {
                    Relay.log("Kindle が登録されていません")
                    break
                }
                val always = Relay.always(this)
                setStatus("Kindle を探しています")
                val dev = find(addr, if (always) 60_000 else 20_000, always)
                if (stopping) break
                if (dev == null) {
                    if (!always && System.currentTimeMillis() - lastSeen > GIVE_UP_MS) {
                        Relay.log("Kindle が見つからないので終わる（次に現れたらまた起きる）")
                        break
                    }
                    continue
                }
                lastSeen = System.currentTimeMillis()
                serve(dev)
                lastSeen = System.currentTimeMillis()
                if (!stopping) Thread.sleep(1500)
            }
        } catch (_: InterruptedException) {
        } catch (e: Exception) {
            Relay.log("止まった: $e")
        }
        worker = null
        if (!stopping) stopSelf()
    }

    /** 最後に見つけたときのアドバタイズに入っていた、Kindle の普通の Bluetooth のアドレス。 */
    @Volatile private var classicAddr: String? = null

    /** 目印の UUID でアドバタイズしている、登録した Kindle を探す。 */
    private fun find(addr: String, timeoutMs: Long, lowPower: Boolean): BluetoothDevice? {
        val bm = getSystemService(BluetoothManager::class.java)
        val ad = bm.adapter
        if (ad == null || !ad.isEnabled) {
            setStatus("Bluetooth がオフです")
            Thread.sleep(10_000)
            return null
        }
        val scanner = ad.bluetoothLeScanner ?: return null
        val done = CountDownLatch(1)
        var found: BluetoothDevice? = null
        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) {
                if (result.device.address.equals(addr, ignoreCase = true)) {
                    found = result.device
                    // Kindle は普通の Bluetooth の公開アドレスを、メーカー独自データ（0xFFFF、リトルエンディアン 6 バイト）に入れている
                    classicAddr = result.scanRecord?.getManufacturerSpecificData(0xFFFF)
                        ?.takeIf { it.size >= 6 }
                        ?.let { b -> (5 downTo 0).joinToString(":") { i -> "%02X".format(b[i]) } }
                    done.countDown()
                }
            }

            override fun onScanFailed(errorCode: Int) {
                Relay.log("探せない（$errorCode）")
                done.countDown()
            }
        }
        val filters = listOf(
            ScanFilter.Builder().setServiceUuid(ParcelUuid(Relay.SERVICE_UUID)).build(),
        )
        val settings = ScanSettings.Builder()
            .setScanMode(if (lowPower) ScanSettings.SCAN_MODE_LOW_POWER else ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        scanner.startScan(filters, settings, cb)
        try {
            done.await(timeoutMs, TimeUnit.MILLISECONDS)
        } finally {
            try {
                scanner.stopScan(cb)
            } catch (_: Exception) {
            }
        }
        return found
    }

    private fun serve(dev: BluetoothDevice) {
        setStatus("Kindle につないでいます")
        // 太いほう（普通の Bluetooth の RFCOMM）を先に試す。だめなら BLE の L2CAP
        val ca = classicAddr
        if (ca == null) Relay.log("アドバタイズに普通の Bluetooth のアドレスが無い（Kindle が古い版？）。BLE でつなぐ")
        else if (serveRfcomm(ca)) return
        val s = try {
            dev.createInsecureL2capChannel(Relay.PSM).also {
                socket = it
                it.connect()
            }
        } catch (e: Exception) {
            Relay.log("つなげない: ${e.message}")
            try {
                socket?.close()
            } catch (_: Exception) {
            }
            socket = null
            return
        }
        Relay.log("BLE でつながった（送れる大きさ ${s.maxTransmitPacketSize}、受け取れる大きさ ${s.maxReceivePacketSize}）")
        val gatt = speedUp(dev)
        try {
            runMux(s)
        } finally {
            try {
                gatt?.close()
            } catch (_: Exception) {
            }
        }
    }

    /** 普通の Bluetooth（RFCOMM、SDP で Kindle のサービスを探す）でつなぐ。つないで使い終わったら true。 */
    private fun serveRfcomm(addr: String): Boolean {
        val ad = getSystemService(BluetoothManager::class.java).adapter ?: return false
        val s = try {
            ad.cancelDiscovery()
            ad.getRemoteDevice(addr).createInsecureRfcommSocketToServiceRecord(Relay.SERVICE_UUID).also {
                socket = it
                it.connect()
            }
        } catch (e: Exception) {
            Relay.log("普通の Bluetooth でつなげない（$addr）: ${e.message}。BLE でつなぐ")
            try {
                socket?.close()
            } catch (_: Exception) {
            }
            socket = null
            return false
        }
        Relay.log("普通の Bluetooth でつながった（$addr）")
        runMux(s)
        return true
    }

    private fun runMux(s: BluetoothSocket) {
        val m = Mux(s.inputStream, s.outputStream, log = { Relay.log(it) })
        m.onStreamEnd = { r -> tel?.record(r) }
        mux = m
        m.onChange = {
            if (m.active() > 0) holdWake()
            tel?.kindle = m.kindleHello?.let { h -> Regex("\"name\":\"([^\"]*)\"").find(h)?.groupValues?.get(1) } ?: ""
            setStatus("Kindle とつながっています（${m.opened.get()} 本、↓${kb(m.bytesDown.get())} ↑${kb(m.bytesUp.get())}）")
        }
        m.onChange()
        try {
            m.run()
        } finally {
            synchronized(this) {
                baseDown += m.bytesDown.get()
                baseUp += m.bytesUp.get()
                mux = null
            }
            try {
                s.close()
            } catch (_: Exception) {
            }
            socket = null
            releaseWake()
            Relay.log("切れた（${m.opened.get()} 本、↓${kb(m.bytesDown.get())} ↑${kb(m.bytesUp.get())}）")
        }
    }

    /**
     * 速くするお願い: 同じ相手に GATT でもつなぎ（L2CAP のソケットからは頼めないため）、
     * 接続の間隔を短く（CONNECTION_PRIORITY_HIGH、7.5〜15ms）、2M PHY を頼む。中身は何も読まない。
     */
    private fun speedUp(dev: BluetoothDevice): android.bluetooth.BluetoothGatt? = try {
        dev.connectGatt(
            this, false,
            object : android.bluetooth.BluetoothGattCallback() {
                override fun onConnectionStateChange(g: android.bluetooth.BluetoothGatt, status: Int, newState: Int) {
                    if (newState == android.bluetooth.BluetoothProfile.STATE_CONNECTED) {
                        val hi = g.requestConnectionPriority(android.bluetooth.BluetoothGatt.CONNECTION_PRIORITY_HIGH)
                        g.setPreferredPhy(
                            android.bluetooth.BluetoothDevice.PHY_LE_2M_MASK,
                            android.bluetooth.BluetoothDevice.PHY_LE_2M_MASK,
                            android.bluetooth.BluetoothDevice.PHY_OPTION_NO_PREFERRED,
                        )
                        Relay.log("速くするお願い: 間隔を短く ${if (hi) "頼んだ" else "頼めない"}、2M PHY を頼んだ")
                    }
                }

                override fun onPhyUpdate(g: android.bluetooth.BluetoothGatt, txPhy: Int, rxPhy: Int, status: Int) {
                    Relay.log("PHY: 送り ${phy(txPhy)} 受け ${phy(rxPhy)}（status $status）")
                }

            },
            BluetoothDevice.TRANSPORT_LE,
        )
    } catch (e: Exception) {
        Relay.log("速くするお願いができない: ${e.message}")
        null
    }

    private fun phy(p: Int) = when (p) {
        1 -> "1M"
        2 -> "2M"
        3 -> "Coded"
        else -> p.toString()
    }

    private fun kb(n: Long) = if (n < 1024 * 1024) "${n / 1024}KB" else String.format("%.1fMB", n / 1048576.0)

    /**
     * 通信している間（と、終わって 30 秒）だけ CPU を眠らせない。
     * Kindle は起きている間つなぎっぱなしにするので、つないでいるだけの間は持たない
     * （届いたデータは Bluetooth が CPU を起こしてくれる。待つだけならスマホの電池をほとんど食わない）。
     */
    @Synchronized
    private fun holdWake() {
        busyAt = System.currentTimeMillis()
        if (wake?.isHeld == true) return
        val pm = getSystemService(PowerManager::class.java)
        wake = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "m5relay:link").also { it.acquire(10 * 60 * 1000L) }
    }

    @Synchronized
    private fun releaseWake() {
        try {
            wake?.let { if (it.isHeld) it.release() }
        } catch (_: Exception) {
        }
        wake = null
    }

    private fun setStatus(s: String) {
        Relay.setStatus(s)
        val now = System.currentTimeMillis()
        if (now - lastNote > 1000) {
            lastNote = now
            getSystemService(NotificationManager::class.java).notify(NOTE_ID, note(s))
        }
    }

    private fun note(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notify)
            .setContentTitle("Kindle の中継")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .build()
    }
}
