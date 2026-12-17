package com.pocketap.net

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.wifi.WifiManager
import android.net.wifi.p2p.WifiP2pConfig
import android.net.wifi.p2p.WifiP2pGroup
import android.net.wifi.p2p.WifiP2pManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.core.content.ContextCompat
import com.pocketap.core.ApInfo
import com.pocketap.core.ApMode
import com.pocketap.core.Settings
import java.net.Inet4Address
import java.net.NetworkInterface

/**
 * Creates the access point without touching system settings:
 *  - WIFI_DIRECT: a Wi-Fi Direct group acting as a normal WPA2 AP. Coexists with an existing Wi-Fi
 *    connection (hotel Wi-Fi) and works fully offline. Removed when the app stops.
 *  - LOCAL_ONLY: Android's LocalOnlyHotspot (random SSID chosen by the system on most devices).
 */
@SuppressLint("MissingPermission")
class HotspotController(private val ctx: Context, private val log: (String) -> Unit) {

    var onUpdate: (ApInfo) -> Unit = {}
    var onError: (String) -> Unit = {}

    private val handler = Handler(Looper.getMainLooper())
    private var p2p: WifiP2pManager? = null
    private var channel: WifiP2pManager.Channel? = null
    private var receiver: BroadcastReceiver? = null
    private var reservation: WifiManager.LocalOnlyHotspotReservation? = null
    private var info = ApInfo()
    private var stopped = false

    fun start(s: Settings) {
        stopped = false
        if (s.apMode == ApMode.NONE) return
        val wifi = ctx.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
        if (!wifi.isWifiEnabled) {
            onError("WLAN ist ausgeschaltet. Bitte WLAN einschalten (es muss mit keinem Netz verbunden sein).")
            return
        }
        when (s.apMode) {
            ApMode.WIFI_DIRECT -> startP2p(s)
            ApMode.LOCAL_ONLY -> startLocalOnly(wifi)
            ApMode.NONE -> {}
        }
    }

    // ---------------------------------------------------------------- Wi-Fi Direct
    private fun startP2p(s: Settings) {
        val mgr = ctx.getSystemService(Context.WIFI_P2P_SERVICE) as? WifiP2pManager
        if (mgr == null) { onError("Wi-Fi Direct wird von diesem Gerät nicht unterstützt."); return }
        p2p = mgr
        val ch = mgr.initialize(ctx, Looper.getMainLooper()) { log("Wi-Fi-Direct-Kanal getrennt") }
        channel = ch

        val r = object : BroadcastReceiver() {
            override fun onReceive(c: Context, i: Intent) {
                if (i.action == WifiP2pManager.WIFI_P2P_CONNECTION_CHANGED_ACTION) {
                    @Suppress("DEPRECATION")
                    val g: WifiP2pGroup? = i.getParcelableExtra(WifiP2pManager.EXTRA_WIFI_P2P_GROUP)
                    if (g != null) applyGroup(g)
                }
            }
        }
        receiver = r
        ContextCompat.registerReceiver(ctx, r, IntentFilter(WifiP2pManager.WIFI_P2P_CONNECTION_CHANGED_ACTION), ContextCompat.RECEIVER_NOT_EXPORTED)

        // Remove a stale group of ours first (ignore failures), then create.
        mgr.removeGroup(ch, object : WifiP2pManager.ActionListener {
            override fun onSuccess() = create(mgr, ch, s)
            override fun onFailure(reason: Int) = create(mgr, ch, s)
        })
    }

    private fun create(mgr: WifiP2pManager, ch: WifiP2pManager.Channel, s: Settings) {
        if (stopped) return
        val name = p2pName(s.networkName)
        val cfg = WifiP2pConfig.Builder()
            .setNetworkName(name)
            .setPassphrase(s.passphrase)
            .setGroupOperatingBand(if (s.band5GHz) WifiP2pConfig.GROUP_OWNER_BAND_5GHZ else WifiP2pConfig.GROUP_OWNER_BAND_2GHZ)
            .enablePersistentMode(false)
            .build()
        try { mgr.createGroup(ch, cfg, object : WifiP2pManager.ActionListener {
            override fun onSuccess() {
                log("Access Point wird erstellt: $name")
                pollGroup(mgr, ch, 0)
            }
            override fun onFailure(reason: Int) {
                val why = when (reason) {
                    WifiP2pManager.P2P_UNSUPPORTED -> "nicht unterstützt"
                    WifiP2pManager.BUSY -> "WLAN-Chip beschäftigt – kurz warten und erneut versuchen"
                    else -> "Fehlercode $reason"
                }
                onError("Access Point konnte nicht erstellt werden ($why).")
            }
        }) } catch (e: Exception) {
            onError("Access Point konnte nicht erstellt werden (${e.javaClass.simpleName}).")
        }
    }

    private fun pollGroup(mgr: WifiP2pManager, ch: WifiP2pManager.Channel, attempt: Int) {
        if (stopped) return
        mgr.requestGroupInfo(ch) { g ->
            if (g != null && g.isGroupOwner) applyGroup(g)
            if (info.ip.isEmpty() && attempt < 30) handler.postDelayed({ pollGroup(mgr, ch, attempt + 1) }, 500)
            else if (info.ip.isEmpty()) onError("Access Point aktiv, aber keine IP-Adresse gefunden.")
        }
    }

    private fun applyGroup(g: WifiP2pGroup) {
        if (stopped || !g.isGroupOwner) return
        val iface = g.`interface` ?: ""
        val ip = ipOf(iface) ?: info.ip
        info = ApInfo(
            ssid = g.networkName ?: "",
            passphrase = g.passphrase ?: "",
            ip = ip,
            iface = iface,
            clients = g.clientList.map { d -> (d.deviceName.ifBlank { "Gerät" }) + " (" + d.deviceAddress + ")" },
        )
        onUpdate(info)
    }

    // ---------------------------------------------------------------- LocalOnlyHotspot
    private fun startLocalOnly(wifi: WifiManager) {
        wifi.startLocalOnlyHotspot(object : WifiManager.LocalOnlyHotspotCallback() {
            override fun onStarted(res: WifiManager.LocalOnlyHotspotReservation) {
                if (stopped) { res.close(); return }
                reservation = res
                var ssid = ""; var pass = ""
                if (Build.VERSION.SDK_INT >= 30) {
                    val c = res.softApConfiguration
                    @Suppress("DEPRECATION")
                    ssid = c.ssid ?: ""; pass = c.passphrase ?: ""
                } else {
                    @Suppress("DEPRECATION")
                    res.wifiConfiguration?.let { ssid = it.SSID ?: ""; pass = it.preSharedKey ?: "" }
                }
                log("Local-Only-Hotspot aktiv: $ssid")
                findApIp(ssid, pass, 0)
            }
            override fun onStopped() { log("Local-Only-Hotspot wurde vom System beendet"); if (!stopped) onError("Hotspot vom System beendet") }
            override fun onFailed(reason: Int) { onError("Local-Only-Hotspot fehlgeschlagen (Code $reason). Mobiler Hotspot evtl. aktiv?") }
        }, handler)
    }

    private fun findApIp(ssid: String, pass: String, attempt: Int) {
        if (stopped) return
        val found = NetworkInterface.getNetworkInterfaces()?.toList().orEmpty()
            .filter { it.isUp && (it.name.startsWith("ap") || it.name.startsWith("swlan") || it.name.startsWith("softap") || it.name == "wlan1" || it.name == "wlan2") }
            .firstNotNullOfOrNull { ni -> ipOf(ni.name)?.let { ni.name to it } }
        if (found != null) {
            info = ApInfo(ssid.trim('"'), pass.trim('"'), found.second, found.first)
            onUpdate(info)
        } else if (attempt < 30) handler.postDelayed({ findApIp(ssid, pass, attempt + 1) }, 500)
        else onError("Hotspot-IP nicht gefunden")
    }

    // ---------------------------------------------------------------- stop
    fun stop() {
        stopped = true
        handler.removeCallbacksAndMessages(null)
        receiver?.let { runCatching { ctx.unregisterReceiver(it) } }
        receiver = null
        val mgr = p2p; val ch = channel
        if (mgr != null && ch != null) {
            mgr.removeGroup(ch, null)
            runCatching { ch.close() }
        }
        p2p = null; channel = null
        reservation?.close()
        reservation = null
        info = ApInfo()
        log("Access Point beendet")
    }

    companion object {
        /**
         * SSID of the Wi-Fi Direct group. Android requires the form "DIRECT-xy…": a name that already has it
         * is used as is, otherwise "DIRECT-PA-" is put in front (max. 32 bytes).
         */
        fun p2pName(name: String): String {
            val clean = name.trim().filter { it.isLetterOrDigit() || it in " -_.+" }
            if (Regex("DIRECT-[A-Za-z0-9]{2}.*").matches(clean)) return clean.take(32)
            return "DIRECT-PA-" + clean.ifEmpty { "PocketAP" }.take(22)
        }

        fun ipOf(iface: String): String? = runCatching {
            NetworkInterface.getByName(iface)?.inetAddresses?.toList()?.firstOrNull { it is Inet4Address }?.hostAddress
        }.getOrNull()
    }
}
