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
import com.pocketap.core.Homelab
import com.pocketap.core.RunState
import com.pocketap.files.HttpFileServer
import com.pocketap.net.HotspotController
import com.pocketap.net.ProxyServer
import com.pocketap.security.DnsVpnService
import com.pocketap.smb.SmbConfig
import com.pocketap.smb.SmbListener
import com.pocketap.smb.SmbServer
import com.pocketap.ui.MainActivity
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch
import java.net.InetSocketAddress

/**
 * Foreground service that owns every running component. When the app is closed (task removed,
 * "Beenden" pressed or activity finished) everything is torn down – no system setting stays changed.
 */
class HomelabService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var hotspot: HotspotController? = null
    private var smb: SmbServer? = null
    private var web: HttpFileServer? = null
    private var proxy: ProxyServer? = null
    private var boundIp: String? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { stopSelf(); return START_NOT_STICKY }
        Homelab.init(this)
        startForegroundCompat("Startet …")
        when {
            hotspot == null -> startAll()
            Homelab.status.value.state == RunState.ERROR -> restartHotspot()
        }
        return START_NOT_STICKY
    }

    private fun startForegroundCompat(text: String) {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "PocketAP", NotificationManager.IMPORTANCE_LOW))
        ServiceCompat.startForeground(
            this, 1, notification(text),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
        )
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

    /** Retry after an error (e.g. Wi-Fi was off) without restarting the whole service. */
    private fun restartHotspot() {
        stopServers()
        boundIp = null
        hotspot?.stop()
        Homelab.setStatus { it.copy(state = RunState.STARTING, error = null) }
        hotspot?.start(Homelab.settings.value)
    }

    private fun startAll() {
        Homelab.setStatus { it.copy(state = RunState.STARTING, error = null) }
        Homelab.log("Starte PocketAP …")
        val hs = HotspotController(this) { Homelab.log(it) }
        hotspot = hs
        hs.onError = { msg ->
            Homelab.log("Fehler: $msg")
            Homelab.setStatus { it.copy(state = RunState.ERROR, error = msg) }
        }
        hs.onUpdate = { ap -> onAp(ap) }
        hs.start(Homelab.settings.value)

        scope.launch {
            while (true) {
                Homelab.setStatus { it.copy(upstream = upstreamType()) }
                Homelab.tick.value = System.currentTimeMillis()
                delay(2000)
            }
        }
        // Apply setting changes live.
        scope.launch {
            Homelab.settings.drop(1).collect { s ->
                proxy?.blockingEnabled = s.blocking
                proxy?.upstreamSocks = parseSocks(s.upstreamSocks)
                web?.readOnly = s.readOnly
                web?.credentials = if (s.webAuth) s.smbUser to s.smbPassword else null
                smb?.config = smbConfig()
            }
        }
    }

    private fun onAp(ap: ApInfo) {
        Homelab.setStatus { it.copy(ap = ap, state = if (ap.ip.isNotEmpty()) RunState.RUNNING else RunState.STARTING) }
        val ip = ap.ip.ifEmpty { return }
        if (ip == boundIp) {
            updateNotification(ap)
            return
        }
        boundIp = ip
        stopServers()
        scope.launch { startServers(ip) }
        updateNotification(ap)
    }

    private fun updateNotification(ap: ApInfo) {
        getSystemService(NotificationManager::class.java)
            .notify(1, notification("${ap.ssid} · ${ap.clients.size} Gerät(e) · ${ap.ip}"))
    }

    private fun smbConfig() = Homelab.settings.value.let { s ->
        SmbConfig(
            root = Homelab.shareDir(this), shareName = s.shareName,
            users = mapOf(s.smbUser to s.smbPassword), allowGuest = s.smbGuest, readOnly = s.readOnly,
        )
    }

    private fun startServers(ip: String) {
        val s = Homelab.settings.value
        val subnet = ip.substringBeforeLast('.') + "."
        val filter: (String) -> Boolean = { it.startsWith(subnet) }
        if (s.smbEnabled) runCatching {
            smb = SmbServer(smbConfig(), object : SmbListener {
                override fun onLog(msg: String) = Homelab.log(msg)
                override fun onSessionCount(count: Int) = Homelab.setStatus { it.copy(smbSessions = count) }
                override fun onTransfer(client: String, read: Long, written: Long) = Homelab.monitor.addBytes(client, written, read)
            }).also { it.start(s.smbPort, ip) }
        }.onFailure { Homelab.log("SMB-Start fehlgeschlagen: ${it.message}") }

        if (s.proxyEnabled) runCatching {
            proxy = ProxyServer(Homelab.blocklist, Homelab.monitor) { Homelab.log(it) }.also {
                it.blockingEnabled = s.blocking
                it.upstreamSocks = parseSocks(s.upstreamSocks)
                it.clientFilter = filter
                it.start(s.proxyPort, ip)
            }
        }.onFailure { Homelab.log("Proxy-Start fehlgeschlagen: ${it.message}") }

        if (s.webEnabled) runCatching {
            web = HttpFileServer(Homelab.shareDir(this)) { Homelab.log(it) }.also {
                it.readOnly = s.readOnly
                it.credentials = if (s.webAuth) s.smbUser to s.smbPassword else null
                it.clientFilter = filter
                it.onTransfer = { c, d, u -> Homelab.monitor.addBytes(c, u, d) }
                it.pac = pac(ip, s.proxyPort)
                it.start(s.webPort, ip)
            }
        }.onFailure { Homelab.log("Web-Server-Start fehlgeschlagen: ${it.message}") }
    }

    private fun pac(ip: String, port: Int) = """
        function FindProxyForURL(url, host) {
          if (isPlainHostName(host) || isInNet(host, "${ip.substringBeforeLast('.')}.0", "255.255.255.0") || host == "$ip")
            return "DIRECT";
          return "PROXY $ip:$port";
        }
    """.trimIndent()

    private fun parseSocks(v: String): InetSocketAddress? {
        val t = v.trim(); if (t.isEmpty()) return null
        val host = t.substringBeforeLast(':'); val port = t.substringAfterLast(':').toIntOrNull() ?: return null
        return runCatching { InetSocketAddress(host, port) }.getOrNull()
    }

    private fun upstreamType(): String {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return "offline"
        if (!caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) return "offline"
        val validated = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
        val t = when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "WLAN"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "Mobilfunk"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "Ethernet"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) -> "VPN"
            else -> "online"
        }
        return if (validated) t else "$t (ohne Internet / Login nötig)"
    }

    private fun stopServers() {
        smb?.stop(); smb = null
        proxy?.stop(); proxy = null
        web?.stop(); web = null
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        // App was swiped away -> shut everything down.
        stopSelf()
    }

    override fun onDestroy() {
        scope.cancel()
        stopServers()
        hotspot?.stop(); hotspot = null
        boundIp = null
        DnsVpnService.stop(this)
        Homelab.setStatus { it.copy(state = RunState.STOPPED, ap = ApInfo(), smbSessions = 0, error = null) }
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
