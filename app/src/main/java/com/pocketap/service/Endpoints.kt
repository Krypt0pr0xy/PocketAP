package com.pocketap.service

import com.pocketap.core.Settings
import com.pocketap.files.HttpFileServer
import com.pocketap.net.IfKind
import com.pocketap.net.Interfaces
import com.pocketap.net.NetIf
import com.pocketap.net.ProxyServer
import com.pocketap.net.TrafficMonitor
import com.pocketap.security.DomainBlocklist
import com.pocketap.smb.SmbConfig
import com.pocketap.smb.SmbListener
import com.pocketap.smb.SmbServer
import java.net.InetSocketAddress

/** Which interfaces the services should listen on, according to the settings. */
object EndpointPolicy {
    /** IPv4 and IPv6 addresses of the AP interface ([apIface]) count as AP endpoints. */
    fun desired(all: List<NetIf>, apIp: String?, s: Settings, apIface: String? = null): List<NetIf> = all.filter { nif ->
        nif.up && when {
            nif.ip == apIp -> true
            !apIface.isNullOrEmpty() && nif.name == apIface -> apIp != null
            nif.kind == IfKind.AP -> false
            nif.kind == IfKind.USB_TETHER -> s.serveUsb
            nif.kind == IfKind.ETHERNET -> s.serveEthernet
            else -> false // never on hotel Wi-Fi, mobile or VPN uplinks
        }
    } + (if (apIp != null && all.none { it.ip == apIp }) listOf(NetIf("ap", apIp, 24, IfKind.AP, true)) else emptyList())
}

/** Shared dependencies for every server set. */
class ServerDeps(
    val blocklist: DomainBlocklist,
    val monitor: TrafficMonitor,
    val log: (String) -> Unit,
    val smbConfig: () -> SmbConfig,
    val settings: () -> Settings,
    val webRoot: () -> java.io.File,
    val onSmbSessions: (Int) -> Unit = {},
    /** Web GUI files from the app assets (null: simple built-in page), app version, theme (style, mode). */
    val webAssets: ((String) -> ByteArray?)? = null,
    val version: String = "",
    val theme: () -> Pair<String, String> = { "STANDARD" to "DARK" },
    /** Admin/user part of the web API (null: file manager only). */
    val webBackend: com.pocketap.files.WebBackend? = null,
)

/** SMB + proxy + web server bound to a single interface address. */
class ServerSet(val nif: NetIf, private val d: ServerDeps) : AutoCloseable {
    var smb: SmbServer? = null; private set
    var proxy: ProxyServer? = null; private set
    var web: HttpFileServer? = null; private set
    private var rtlPort = -1

    fun start(): ServerSet {
        val s = d.settings()
        val filter: (String) -> Boolean = { Interfaces.inSubnet(it, nif.ip, nif.prefix) }
        val where = "${nif.kind.label} ${nif.ip}"
        if (s.smbEnabled) runCatching {
            smb = SmbServer(d.smbConfig(), object : SmbListener {
                override fun onLog(msg: String) = d.log(msg)
                override fun onSessionCount(count: Int) = d.onSmbSessions(count)
                override fun onTransfer(client: String, read: Long, written: Long) = d.monitor.addBytes(client, written, read)
            }).also { it.clientFilter = filter; it.start(s.smbPort, nif.ip) }
        }.onFailure { d.log("SMB auf $where fehlgeschlagen: ${it.message}") }

        if (s.proxyEnabled) runCatching {
            proxy = ProxyServer(d.blocklist, d.monitor, d.log).also {
                it.blockingEnabled = s.blocking
                it.upstreamSocks = parseSocks(s.upstreamSocks)
                it.clientFilter = filter
                it.start(s.proxyPort, nif.ip)
            }
        }.onFailure { d.log("Proxy auf $where fehlgeschlagen: ${it.message}") }

        if (s.webEnabled) runCatching {
            web = HttpFileServer(d.webRoot(), d.log).also {
                it.readOnly = s.readOnly
                it.credentials = if (s.webAuth) s.smbUser to s.smbPassword else null
                it.clientFilter = filter
                it.onTransfer = { c, down, up -> d.monitor.addBytes(c, up, down) }
                it.pac = pac(nif, s.proxyPort)
                it.assets = d.webAssets
                it.backend = d.webBackend
                it.version = d.version
                it.theme = d.theme()
                it.start(s.webPort, nif.ip)
            }
        }.onFailure { d.log("Web-Server auf $where fehlgeschlagen: ${it.message}") }
        if (s.rtlEnabled) runCatching {
            com.pocketap.net.RtlTcpServer.listen(nif.ip, s.rtlPort, filter)
            rtlPort = s.rtlPort
        }.onFailure { d.log("rtl_tcp auf $where fehlgeschlagen: ${it.message}") }
        d.log("Dienste aktiv auf $where")
        return this
    }

    /** Apply settings that can change at runtime without a restart. */
    fun apply(s: Settings) {
        proxy?.blockingEnabled = s.blocking
        proxy?.upstreamSocks = parseSocks(s.upstreamSocks)
        web?.readOnly = s.readOnly
        web?.credentials = if (s.webAuth) s.smbUser to s.smbPassword else null
        web?.theme = d.theme()
        smb?.config = d.smbConfig()
        // rtl_tcp can be switched on/off and moved to another port while running
        val want = if (s.rtlEnabled) s.rtlPort else -1
        if (want != rtlPort) {
            if (rtlPort > 0) com.pocketap.net.RtlTcpServer.unlisten(nif.ip, rtlPort)
            rtlPort = -1
            if (want > 0) runCatching {
                com.pocketap.net.RtlTcpServer.listen(nif.ip, want) { Interfaces.inSubnet(it, nif.ip, nif.prefix) }
                rtlPort = want
            }.onFailure { d.log("rtl_tcp auf ${nif.ip} fehlgeschlagen: ${it.message}") }
        }
    }

    override fun close() {
        smb?.stop(); proxy?.stop(); web?.stop()
        if (rtlPort > 0) com.pocketap.net.RtlTcpServer.unlisten(nif.ip, rtlPort)
        smb = null; proxy = null; web = null
        d.log("Dienste beendet auf ${nif.kind.label} ${nif.ip}")
    }

    companion object {
        fun pac(nif: NetIf, port: Int): String {
            if (nif.v6) {
                val ip = nif.ip.substringBefore('%')
                return """
                    function FindProxyForURL(url, host) {
                      if (isPlainHostName(host) || host == "$ip" || host == "[$ip]")
                        return "DIRECT";
                      return "PROXY ${nif.urlHost}:$port";
                    }
                """.trimIndent()
            }
            val mask = if (nif.prefix >= 32) "255.255.255.255" else {
                val m = -1 shl (32 - nif.prefix); "${(m ushr 24) and 255}.${(m ushr 16) and 255}.${(m ushr 8) and 255}.${m and 255}"
            }
            return """
                function FindProxyForURL(url, host) {
                  if (isPlainHostName(host) || host == "${nif.ip}" || isInNet(host, "${nif.ip}", "$mask"))
                    return "DIRECT";
                  return "PROXY ${nif.ip}:$port";
                }
            """.trimIndent()
        }

        fun parseSocks(v: String): InetSocketAddress? {
            val t = v.trim(); if (t.isEmpty()) return null
            val (host, p) = Interfaces.splitHostPort(t); val port = p ?: return null
            return runCatching { InetSocketAddress(host, port) }.getOrNull()
        }
    }
}

/** Keeps one [ServerSet] per desired interface address; starts/stops sets as interfaces come and go. */
class EndpointManager(private val factory: (NetIf) -> AutoCloseable) {
    private val active = LinkedHashMap<String, Pair<NetIf, AutoCloseable>>()

    @Synchronized fun sync(desired: List<NetIf>): Boolean {
        val want = desired.associateBy { it.ip }
        var changed = false
        val gone = active.keys.filter { ip -> want[ip]?.let { it.prefix == active[ip]!!.first.prefix } != true }
        gone.forEach { ip -> active.remove(ip)?.second?.let { runCatching { it.close() } }; changed = true }
        want.values.filter { it.ip !in active }.forEach { nif -> active[nif.ip] = nif to factory(nif); changed = true }
        return changed
    }

    @Synchronized fun endpoints(): List<NetIf> = active.values.map { it.first }
    @Synchronized fun <T> each(f: (AutoCloseable) -> T) = active.values.map { f(it.second) }
    @Synchronized fun closeAll() { active.values.forEach { runCatching { it.second.close() } }; active.clear() }
}
