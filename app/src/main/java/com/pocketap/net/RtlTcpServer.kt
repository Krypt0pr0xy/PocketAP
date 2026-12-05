package com.pocketap.net

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbManager
import android.os.Build
import androidx.core.content.ContextCompat
import com.pocketap.R
import org.xmlpull.v1.XmlPullParser
import java.io.DataInputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer

/** Native RTL-SDR stick (librtlsdr via app/src/main/cpp/rtl_jni.c). */
class RtlStick private constructor(private val h: Long, private val conn: UsbDeviceConnection, val device: UsbDevice) : AutoCloseable {
    val tuner: Int = nTuner(h)
    val gainCount: Int = nGainCount(h)
    val name: String = nName(h)
    // native calls hold the read lock, close() the write lock: no call can touch a freed handle
    private val lock = java.util.concurrent.locks.ReentrantReadWriteLock()
    private var closed = false
    private inline fun <T> guarded(dead: T, f: () -> T): T { lock.readLock().lock(); try { return if (closed) dead else f() } finally { lock.readLock().unlock() } }
    fun active(on: Boolean) = guarded(Unit) { nActive(h, on) }
    fun read(buf: ByteArray, timeoutMs: Int) = guarded(-1) { nRead(h, buf, timeoutMs) }
    fun command(cmd: Int, param: Int) = guarded(-1) { nCommand(h, cmd, param) }
    val dropped: Long get() = guarded(0L) { nDropped(h) }
    override fun close() {
        lock.writeLock().lock()
        try { if (closed) return; closed = true; nClose(h); conn.close() } finally { lock.writeLock().unlock() }
    }

    companion object {
        private val loaded = runCatching { System.loadLibrary("pocketap"); true }.getOrDefault(false)

        fun open(usb: UsbManager, d: UsbDevice): RtlStick? {
            if (!loaded) return null
            val c = usb.openDevice(d) ?: return null
            val h = nOpen(c.fileDescriptor)
            if (h == 0L) { c.close(); return null }
            return RtlStick(h, c, d)
        }

        @JvmStatic private external fun nOpen(fd: Int): Long
        @JvmStatic private external fun nTuner(h: Long): Int
        @JvmStatic private external fun nGainCount(h: Long): Int
        @JvmStatic private external fun nName(h: Long): String
        @JvmStatic private external fun nActive(h: Long, on: Boolean)
        @JvmStatic private external fun nRead(h: Long, buf: ByteArray, timeoutMs: Int): Int
        @JvmStatic private external fun nCommand(h: Long, cmd: Int, param: Int): Int
        @JvmStatic private external fun nDropped(h: Long): Long
        @JvmStatic private external fun nClose(h: Long)
    }
}

/** rtl_tcp wire format: 12-byte "RTL0" header, then raw unsigned 8-bit I/Q; commands are 5 bytes (cmd, u32 BE). */
object RtlTcpProtocol {
    fun header(tuner: Int, gainCount: Int): ByteArray =
        ByteBuffer.allocate(12).put("RTL0".toByteArray()).putInt(tuner).putInt(gainCount).array()

    data class Command(val cmd: Int, val param: Int)

    fun parse(b: ByteArray): Command = Command(b[0].toInt() and 0xff, ByteBuffer.wrap(b, 1, 4).int)
}

/**
 * rtl_tcp server for an RTL-SDR stick on the phone's USB port (OTG). Listens on every endpoint the
 * services run on (AP, USB tethering, Ethernet – IPv4 and IPv6) and serves one client at a time,
 * like the original rtl_tcp. Clients: SDR++, SDR#, GQRX, rtl_tcp-capable apps on another phone.
 */
@SuppressLint("StaticFieldLeak") // application context only
object RtlTcpServer {
    data class State(val stick: String? = null, val client: String? = null, val bytesPerSec: Long = 0, val note: String? = null)

    var onState: (State) -> Unit = {}
    var log: (String) -> Unit = {}

    private var ctx: Context? = null
    private val usb: UsbManager? get() = ctx?.getSystemService(Context.USB_SERVICE) as? UsbManager
    private var ids: Set<Pair<Int, Int>> = emptySet()
    private val listeners = HashMap<String, ServerSocket>()
    private var stick: RtlStick? = null
    @Volatile private var client: Socket? = null
    @Volatile private var state = State()
    @Volatile private var permissionAsked = false

    private const val ACTION_PERMISSION = "com.pocketap.USB_PERMISSION"

    private val receiver = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            when (i.action) {
                ACTION_PERMISSION -> {
                    permissionAsked = false
                    if (i.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)) ensureStick() else note("USB-Zugriff auf den Stick verweigert")
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> if (listeners.isNotEmpty()) ensureStick()
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    val d = device(i)
                    if (d != null && d.deviceName == stick?.device?.deviceName) { log("RTL-SDR-Stick entfernt"); closeStick() }
                }
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun device(i: Intent): UsbDevice? =
        if (Build.VERSION.SDK_INT >= 33) i.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java) else i.getParcelableExtra(UsbManager.EXTRA_DEVICE)

    @Synchronized fun init(c: Context) {
        if (ctx != null) return
        ctx = c.applicationContext
        ids = loadIds(c)
        ContextCompat.registerReceiver(c.applicationContext, receiver, IntentFilter().apply {
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED); addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }, ContextCompat.RECEIVER_EXPORTED)
        ContextCompat.registerReceiver(c.applicationContext, receiver, IntentFilter(ACTION_PERMISSION), ContextCompat.RECEIVER_NOT_EXPORTED)
    }

    private fun loadIds(c: Context): Set<Pair<Int, Int>> = runCatching {
        val set = mutableSetOf<Pair<Int, Int>>()
        c.resources.getXml(R.xml.device_filter).use { p ->
            while (p.next() != XmlPullParser.END_DOCUMENT) {
                if (p.eventType == XmlPullParser.START_TAG && p.name == "usb-device") {
                    val v = p.getAttributeValue(null, "vendor-id")?.toIntOrNull() ?: continue
                    val pr = p.getAttributeValue(null, "product-id")?.toIntOrNull() ?: continue
                    set += v to pr
                }
            }
        }
        set
    }.getOrDefault(emptySet())

    fun isRtl(vendor: Int, product: Int) = (vendor to product) in ids

    /** Finds the stick, asks for USB permission if needed and opens it. */
    @Synchronized fun ensureStick(): RtlStick? {
        stick?.let { return it }
        val um = usb ?: return null
        val d = um.deviceList.values.firstOrNull { isRtl(it.vendorId, it.productId) }
        if (d == null) { note("Kein RTL-SDR-Stick angeschlossen (USB-OTG)"); return null }
        if (!um.hasPermission(d)) {
            if (!permissionAsked) {
                permissionAsked = true
                val flags = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                val pi = PendingIntent.getBroadcast(ctx, 0, Intent(ACTION_PERMISSION).setPackage(ctx!!.packageName), flags)
                um.requestPermission(d, pi)
            }
            note("Bitte USB-Zugriff auf den Stick erlauben")
            return null
        }
        val s = RtlStick.open(um, d)
        if (s == null) { note("Stick konnte nicht geöffnet werden"); return null }
        stick = s
        log("RTL-SDR-Stick bereit: Tuner ${s.name}, ${s.gainCount} Verstärkungsstufen")
        publish(state.copy(stick = s.name, note = null))
        return s
    }

    @Synchronized private fun closeStick() {
        runCatching { client?.close() }
        stick?.close(); stick = null
        publish(State(note = state.note))
    }

    private fun note(msg: String) { if (state.note != msg) log("rtl_tcp: $msg"); publish(state.copy(note = msg)) }
    private fun publish(s: State) { state = s; onState(s) }

    /** Opens a listening socket on [ip]:[port]; only clients from [allow] are served. */
    @Synchronized fun listen(ip: String, port: Int, allow: (String) -> Boolean) {
        val key = "$ip|$port"
        if (key in listeners) return
        val ss = ServerSocket().apply { reuseAddress = true; bind(InetSocketAddress(ip, port), 4) }
        listeners[key] = ss
        Thread({ acceptLoop(ss, allow) }, "rtl-accept").apply { isDaemon = true }.start()
        ensureStick()
    }

    @Synchronized fun unlisten(ip: String, port: Int) {
        listeners.remove("$ip|$port")?.let { runCatching { it.close() } }
        if (listeners.isEmpty()) closeStick()
    }

    @Synchronized fun stopAll() {
        listeners.values.forEach { runCatching { it.close() } }; listeners.clear()
        closeStick()
        publish(State())
    }

    private fun acceptLoop(ss: ServerSocket, allow: (String) -> Boolean) {
        while (!ss.isClosed) {
            val s = try { ss.accept() } catch (e: IOException) { break }
            val ip = s.inetAddress?.hostAddress ?: ""
            if (!allow(ip)) { runCatching { s.close() }; continue }
            if (client != null) { log("rtl_tcp: $ip abgewiesen – Stick wird bereits von ${state.client} benutzt"); runCatching { s.close() }; continue }
            val st = ensureStick()
            if (st == null) { runCatching { s.close() }; continue }
            client = s
            Thread({ serve(s, ip, st) }, "rtl-client").apply { isDaemon = true }.start()
        }
    }

    private fun serve(s: Socket, ip: String, st: RtlStick) {
        log("rtl_tcp: Client $ip verbunden")
        publish(state.copy(client = ip, bytesPerSec = 0))
        var lost = false
        try {
            s.tcpNoDelay = true
            s.sendBufferSize = 1 shl 20
            val out = s.getOutputStream()
            out.write(RtlTcpProtocol.header(st.tuner, st.gainCount)); out.flush()
            st.active(true)
            Thread({
                runCatching {
                    val inp = DataInputStream(s.getInputStream())
                    val b = ByteArray(5)
                    while (true) {
                        inp.readFully(b)
                        val c = RtlTcpProtocol.parse(b)
                        st.command(c.cmd, c.param)
                    }
                }
                runCatching { s.close() }
            }, "rtl-cmd").apply { isDaemon = true }.start()
            val buf = ByteArray(256 * 1024)
            var bytes = 0L; var t0 = System.currentTimeMillis()
            while (!s.isClosed) {
                val n = st.read(buf, 500)
                if (n < 0) { lost = true; log("rtl_tcp: Stick liefert keine Daten mehr"); break }
                if (n == 0) continue
                out.write(buf, 0, n)
                bytes += n
                val now = System.currentTimeMillis()
                if (now - t0 >= 1000) { publish(state.copy(bytesPerSec = bytes * 1000 / (now - t0))); bytes = 0; t0 = now }
            }
        } catch (_: IOException) {
        } finally {
            st.active(false)
            runCatching { s.close() }
            client = null
            log("rtl_tcp: Client $ip getrennt")
            publish(state.copy(client = null, bytesPerSec = 0))
            if (lost) synchronized(this) { if (stick === st) closeStick() }
        }
    }
}
