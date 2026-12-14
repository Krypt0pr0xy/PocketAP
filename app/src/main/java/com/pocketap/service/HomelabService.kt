package com.pocketap.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import com.pocketap.R
import com.pocketap.core.ApInfo
import com.pocketap.core.ApMode
import com.pocketap.core.Homelab
import com.pocketap.core.RunState
import com.pocketap.net.HotspotController
import com.pocketap.net.Interfaces
import com.pocketap.smb.SmbConfig
import com.pocketap.security.DnsVpnService
import com.pocketap.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch

/**
 * Foreground service that owns every running component. Services are offered on the app's own access
 * point and – if enabled – on USB tethering and Ethernet (USB network card) interfaces, never on the
 * Wi-Fi/mobile uplink. When the app is closed everything is torn down – no system setting stays changed.
 */
class HomelabService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var hotspot: HotspotController? = null
    @Volatile private var apIp: String? = null
    private var started = false
    private var lastNotification = ""

    private val endpoints = EndpointManager { nif ->
        ServerSet(nif, ServerDeps(
            blocklist = Homelab.blocklist, monitor = Homelab.monitor, log = Homelab::log,
            smbConfig = ::smbConfig, settings = { Homelab.settings.value }, webRoot = { Homelab.shareDir(this) },
            webAssets = { name -> runCatching { assets.open("webui/$name").use { it.readBytes() } }.getOrNull() },
            version = runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull() ?: "",
            theme = {
                val p = getSharedPreferences("pocketap", MODE_PRIVATE)
                (p.getString("themeStyle", null) ?: "STANDARD") to (p.getString("themeMode", null) ?: "DARK")
            },
        )).start()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { stopSelf(); return START_NOT_STICKY }
        Homelab.init(this)
        startForegroundCompat("Startet …")
        when {
            !started -> startAll()
            Homelab.status.value.state == RunState.ERROR -> restartHotspot()
        }
        return START_NOT_STICKY
    }

    private fun startForegroundCompat(text: String) {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "PocketAP", NotificationManager.IMPORTANCE_LOW))
        ServiceCompat.startForeground(this, 1, notification(text), ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
    }

    private fun notification(text: String): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, HomelabService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE)
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat)
            .setContentTitle("PocketAP aktiv")
            .setContentText(text)
            .setContentIntent(open)
            .addAction(0, "Beenden", stop)
            .setOngoing(true)
            .build()
    }

    private fun startAll() {
        started = true
        com.pocketap.net.RtlTcpServer.init(this)
        com.pocketap.net.RtlTcpServer.log = Homelab::log
        com.pocketap.net.RtlTcpServer.onState = { r ->
            Homelab.setStatus { it.copy(rtl = com.pocketap.core.RtlInfo(r.stick, r.client, r.bytesPerSec, r.note)) }
        }
        Homelab.setStatus { it.copy(state = RunState.STARTING, error = null) }
        Homelab.log("Starte PocketAP …")
        startHotspot()

        scope.launch {
            while (true) {
                refresh()
                delay(2000)
            }
        }
        // Apply setting changes live.
        scope.launch {
            Homelab.settings.drop(1).collect { s -> endpoints.each { (it as? ServerSet)?.apply(s) }; refresh() }
        }
    }

    private fun startHotspot() {
        if (Homelab.settings.value.apMode == ApMode.NONE) {
            Homelab.log("Ohne Access Point – Dienste nur über USB/Ethernet")
            Homelab.setStatus { it.copy(state = RunState.RUNNING) }
            return
        }
        val hs = hotspot ?: HotspotController(this) { Homelab.log(it) }.also { hotspot = it }
        hs.onError = { msg ->
            Homelab.log("Fehler: $msg")
            Homelab.setStatus { it.copy(state = RunState.ERROR, error = msg) }
        }
        hs.onUpdate = { ap -> onAp(ap) }
        hs.start(Homelab.settings.value)
    }

    /** Retry after an error (e.g. Wi-Fi was off) without restarting the whole service. */
    private fun restartHotspot() {
        apIp = null
        hotspot?.stop()
        Homelab.setStatus { it.copy(state = RunState.STARTING, error = null, ap = ApInfo()) }
        startHotspot()
        scope.launch { refresh() }
    }

    private fun onAp(ap: ApInfo) {
        Homelab.setStatus { it.copy(ap = ap, state = if (ap.ip.isNotEmpty()) RunState.RUNNING else RunState.STARTING) }
        if (ap.ip.isNotEmpty()) apIp = ap.ip
        scope.launch { refresh() }
    }

    @Synchronized private fun refresh() {
        val s = Homelab.settings.value
        endpoints.sync(EndpointPolicy.desired(Interfaces.list(), apIp, s, Homelab.status.value.ap.iface))
        val eps = endpoints.endpoints()
        val sessions = endpoints.each { (it as? ServerSet)?.smb?.sessions ?: 0 }.sum()
        Homelab.setStatus { it.copy(upstream = upstreamType(), endpoints = eps, smbSessions = sessions) }
        Homelab.tick.value = System.currentTimeMillis()
        val ap = Homelab.status.value.ap
        val text = buildString {
            if (ap.ssid.isNotEmpty()) append("${ap.ssid} · ${ap.clients.size} Gerät(e)")
            eps.filter { it.kind != com.pocketap.net.IfKind.AP && !it.v6 }.forEach { if (isNotEmpty()) append(" · "); append("${it.kind.label} ${it.ip}") }
            if (isEmpty()) append(if (s.apMode == ApMode.NONE) "Warte auf USB/Ethernet …" else "Startet …")
        }
        if (text != lastNotification) {
            lastNotification = text
            getSystemService(NotificationManager::class.java).notify(1, notification(text))
        }
    }

    private fun smbConfig() = Homelab.settings.value.let { s ->
        SmbConfig(
            root = Homelab.shareDir(this), shareName = s.shareName,
            users = mapOf(s.smbUser to s.smbPassword), allowGuest = s.smbGuest, readOnly = s.readOnly,
        )
    }

    private fun upstreamType(): String {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return "offline"
        if (!caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) return "offline"
        val validated = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        val t = when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "Ethernet"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "WLAN"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "Mobilfunk"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_USB) -> "USB"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) -> "VPN"
            else -> "online"
        }
        return if (validated) t else "$t (ohne Internet / Login nötig)"
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // App was swiped away -> shut everything down.
        stopSelf()
    }

    override fun onDestroy() {
        scope.cancel()
        endpoints.closeAll()
        com.pocketap.net.RtlTcpServer.stopAll()
        hotspot?.stop(); hotspot = null
        apIp = null
        DnsVpnService.stop(this)
        Homelab.setStatus { it.copy(state = RunState.STOPPED, ap = ApInfo(), smbSessions = 0, error = null, endpoints = emptyList(), rtl = com.pocketap.core.RtlInfo()) }
        Homelab.log("PocketAP gestoppt – alle Änderungen zurückgesetzt")
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "pocketap"
        const val ACTION_STOP = "com.pocketap.STOP"

        fun start(ctx: Context) = ctx.startForegroundService(Intent(ctx, HomelabService::class.java))
        fun stop(ctx: Context) { ctx.stopService(Intent(ctx, HomelabService::class.java)) }
    }
}
