package com.pocketap.service

import android.content.Context
import com.pocketap.core.ApMode
import com.pocketap.core.Homelab
import com.pocketap.core.Mesh
import com.pocketap.core.Settings
import com.pocketap.core.Users
import com.pocketap.files.HttpFileServer
import com.pocketap.files.WebBackend
import com.pocketap.files.WebError
import com.pocketap.net.IfKind
import com.pocketap.net.Interfaces
import com.pocketap.net.NetIf
import com.pocketap.net.NetworkScanner
import com.pocketap.net.UsbAdapters
import java.net.URLEncoder
import org.json.JSONArray
import org.json.JSONObject

/**
 * Admin and user part of the web API in the app: the same paths and JSON shapes as the Linux
 * edition (linux/pocketapd/web.py), so one web GUI serves both. Settings use the Linux key names
 * where the meaning is the same (ssid, passphrase …) and Android keys (apMode, proxy …) otherwise;
 * the GUI shows only what the settings contain.
 */
class WebAdmin(private val ctx: Context?, private val onStop: () -> Unit = {}, private val onApChanged: () -> Unit = {},
               private val onStart: () -> Unit = {}) : WebBackend {

    override fun login(user: String, password: String): String? {
        val s = Homelab.settings.value
        if (user == "admin") return if (same(password, s.adminPassword)) "admin" else null
        val u = s.users.firstOrNull { it.name == user } ?: return null
        return if (Users.check(password, u.pw)) "user" else null
    }

    override fun userExists(name: String) = Homelab.settings.value.users.any { it.name == name }

    override fun features(): JSONObject = JSONObject().put("ap", true).put("nat", false).put("smb", true).put("rtl", true)
        .put("mesh", true).put("dnsFilter", true).put("proxy", true).put("update", false).put("scan", true)

    private fun same(a: String, b: String) = b.isNotEmpty() && java.security.MessageDigest.isEqual(a.toByteArray(), b.toByteArray())

    override fun handle(role: String, user: String, method: String, path: String, query: Map<String, String>, body: String): JSONObject? {
        if (path.startsWith("/api/mesh/")) return mesh(role, user, method, path.removePrefix("/api/mesh"), query, body)
        if (method to path == "POST" to "/api/me/password") return ownPassword(role, user, body)
        if (role != "admin") throw WebError(401, "Anmeldung nötig")
        return when (method to path) {
            "GET" to "/api/status" -> status()
            "GET" to "/api/settings" -> settingsJson(Homelab.settings.value)
            "POST" to "/api/settings" -> {
                val changed = apply(JSONObject(body.ifBlank { "{}" }))
                JSONObject().put("changed", JSONArray(changed.sorted())).put("settings", settingsJson(Homelab.settings.value))
            }
            "POST" to "/api/stop" -> { Homelab.log("Stopp über das Web-GUI"); onStop(); JSONObject().put("ok", true) }
            "POST" to "/api/start" -> { onStart(); JSONObject().put("ok", true) }  // only the app's own web view can start
            "GET" to "/api/logs" -> logs()
            "GET" to "/api/interfaces" -> interfaces()
            "GET" to "/api/scan" -> scanState()
            "POST" to "/api/scan" -> startScan()
            "GET" to "/api/users" -> users()
            "POST" to "/api/users" -> setUser(JSONObject(body.ifBlank { "{}" }))
            "DELETE" to "/api/users" -> deleteUser(query["name"] ?: "")
            else -> null
        }
    }

    // ------------------------------------------------------------ status
    private fun kind(k: IfKind) = when (k) {
        IfKind.AP -> "AP"; IfKind.USB_TETHER -> "USB"; IfKind.ETHERNET -> "ETHERNET"; IfKind.WIFI -> "WIFI"
        IfKind.MOBILE -> "MOBILE"; IfKind.VPN -> "VPN"; else -> "OTHER"
    }

    private fun ifJson(n: NetIf) = JSONObject().put("name", n.name).put("ip", n.ip).put("prefix", n.prefix).put("kind", kind(n.kind))
        .put("up", n.up).put("v6", n.v6).put("linkLocal", n.linkLocal)

    fun status(): JSONObject {
        val st = Homelab.status.value
        val s = Homelab.settings.value
        val ap = if (st.ap.ssid.isEmpty()) JSONObject() else JSONObject().put("ssid", st.ap.ssid).put("passphrase", st.ap.passphrase)
            .put("ip", st.ap.ip).put("iface", st.ap.iface).put("clients", JSONArray(st.ap.clients))
            .put("clientList", JSONArray(st.ap.clients.map { JSONObject().put("name", it) }))
        val mesh = if (!s.rnsEnabled) JSONObject().put("running", false)
            else runCatching { Mesh.get("/status") }.getOrElse { JSONObject().put("running", false).put("error", it.message) }
        return JSONObject().put("state", st.state.name).put("error", st.error ?: JSONObject.NULL).put("upstream", st.upstream)
            .put("ap", ap).put("endpoints", JSONArray(st.endpoints.map { ifJson(it) }))
            .put("smb", JSONObject().put("port", s.smbPort).put("sessions", st.smbSessions))
            .put("rtl", JSONObject().put("stick", st.rtl.stick ?: JSONObject.NULL).put("client", st.rtl.client ?: JSONObject.NULL)
                .put("bytesPerSec", st.rtl.bytesPerSec).put("note", st.rtl.note ?: JSONObject.NULL))
            .put("mesh", mesh).put("vpnActive", st.vpnActive)
    }

    private fun logs(): JSONObject {
        val m = Homelab.monitor
        val conns = m.recent().take(300).map {
            JSONObject().put("time", it.time / 1000).put("client", it.client).put("host", it.host).put("type", it.kind).put("blocked", it.blocked)
        }
        val traffic = m.clients.values.sortedByDescending { it.requests.get() }.map { c ->
            JSONObject().put("ip", c.ip).put("requests", c.requests.get()).put("blocked", c.blocked.get())
                .put("up", c.up.get()).put("down", c.down.get())
                .put("top", JSONArray(c.hosts.entries.sortedByDescending { it.value }.take(5).map { JSONObject().put("host", it.key).put("count", it.value) }))
        }
        return JSONObject().put("logs", JSONArray(Homelab.logs.value)).put("conns", JSONArray(conns)).put("traffic", JSONArray(traffic))
    }

    private fun interfaces(): JSONObject {
        val served = Homelab.status.value.endpoints.map { it.ip }.toSet()
        val ifs = Interfaces.list().map { ifJson(it).put("label", it.kind.label).put("served", it.ip in served) }
        val usb = ctx?.let { UsbAdapters.list(it) }.orEmpty().map { JSONObject().put("ids", it.ids).put("name", it.name) }
        // no root: Android decides routing itself, so no interface roles (Linux edition only)
        return JSONObject().put("interfaces", JSONArray(ifs)).put("usb", JSONArray(usb)).put("wifi", JSONArray()).put("roles", false)
    }

    private fun scanState(): JSONObject = JSONObject().put("progress", Homelab.scanProgress.value).put("hosts", JSONArray(Homelab.scan.value.map {
        JSONObject().put("ip", it.ip).put("hostname", it.hostname ?: "").put("mac", it.mac ?: "").put("latencyMs", it.latencyMs)
            .put("openPorts", JSONArray(it.openPorts))
    }))

    private fun startScan(): JSONObject {
        val ip = Homelab.status.value.endpoints.firstOrNull { !it.v6 }?.ip ?: throw WebError(409, "Erst PocketAP starten")
        if (Homelab.scanProgress.value < 0) {
            Homelab.scanProgress.value = 0
            Thread {
                try {
                    val res = NetworkScanner.scan(ip) { Homelab.scanProgress.value = it }
                    Homelab.setScan(res)
                    Homelab.log("Netzwerkscan: ${res.size} Gerät(e) gefunden")
                } finally { Homelab.scanProgress.value = -1 }
            }.apply { isDaemon = true }.start()
        }
        return scanState()
    }

    // ------------------------------------------------------------ settings
    fun settingsJson(s: Settings): JSONObject = JSONObject()
        .put("apMode", s.apMode.name).put("apEnabled", s.apMode != ApMode.NONE)
        .put("ssid", s.networkName).put("passphrase", s.passphrase).put("band5GHz", s.band5GHz)
        .put("smbEnabled", s.smbEnabled).put("smbPort", s.smbPort).put("smbUser", s.smbUser).put("smbPassword", s.smbPassword)
        .put("smbGuest", s.smbGuest).put("shareName", s.shareName).put("readOnly", s.readOnly)
        .put("shareDir", ctx?.let { Homelab.shareDir(it).path } ?: "Share")
        .put("webAuth", s.webAuth).put("webPort", s.webPort)
        .put("proxyEnabled", s.proxyEnabled).put("proxyPort", s.proxyPort).put("upstreamSocks", s.upstreamSocks)
        .put("blocking", s.blocking).put("useDefaultBlocklist", s.useDefaultBlocklist).put("customBlocklist", s.customBlocklist)
        .put("serveUsb", s.serveUsb).put("serveEthernet", s.serveEthernet)
        .put("rtlEnabled", s.rtlEnabled).put("rtlPort", s.rtlPort)
        .put("rnsEnabled", s.rnsEnabled).put("rnsTransport", s.rnsTransport).put("rnsAutoInterface", s.rnsAutoInterface)
        .put("rnsTcpPort", s.rnsTcpPort).put("rnsTestnet", s.rnsTestnet).put("rnsConnect", s.rnsConnect)
        .put("rnsDisplayName", s.rnsDisplayName).put("rnsPropagation", s.rnsPropagation)
        .put("users", JSONArray(s.users.map { JSONObject().put("name", it.name).put("display", it.display) }))

    /** Applies valid values; returns the changed keys (invalid ones are left out, like on Linux). */
    fun apply(j: JSONObject): Set<String> {
        val changed = mutableSetOf<String>()
        var s = Homelab.settings.value
        val old = s
        fun port(v: Any?, min: Int = 1) = (v as? Number)?.toInt()?.takeIf { it in min..65535 }
        fun str(v: Any?, max: Int, ok: (String) -> Boolean = { true }) = (v as? String)?.takeIf { it.length <= max && it.none { c -> c.code < 32 } && ok(it) }
        for (k in j.keys()) {
            val v = j.get(k)
            val b = v as? Boolean
            val n = s
            s = when (k) {
                "apMode" -> runCatching { ApMode.valueOf(v as String) }.getOrNull()?.let { s.copy(apMode = it) }
                "ssid" -> str(v, 32) { it.isNotBlank() }?.let { s.copy(networkName = it) }
                "passphrase" -> str(v, 63) { it.length >= 8 }?.let { s.copy(passphrase = it) }
                "band5GHz" -> b?.let { s.copy(band5GHz = it) }
                "smbEnabled" -> b?.let { s.copy(smbEnabled = it) }
                "smbPort" -> port(v, 1024)?.let { s.copy(smbPort = it) }
                "smbUser" -> str(v, 32) { Regex("[A-Za-z0-9_.-]+").matches(it) && it != "admin" && s.users.none { u -> u.name == it.lowercase() } }?.let { s.copy(smbUser = it) }
                "smbPassword" -> str(v, 64) { it.length >= 4 }?.let { s.copy(smbPassword = it) }
                "smbGuest" -> b?.let { s.copy(smbGuest = it) }
                "shareName" -> str(v, 32) { Regex("[A-Za-z0-9_.-]+").matches(it) }?.let { s.copy(shareName = it) }
                "readOnly" -> b?.let { s.copy(readOnly = it) }
                "webAuth" -> b?.let { s.copy(webAuth = it) }
                "webPort" -> port(v, 1024)?.let { s.copy(webPort = it) }
                "proxyEnabled" -> b?.let { s.copy(proxyEnabled = it) }
                "proxyPort" -> port(v, 1024)?.let { s.copy(proxyPort = it) }
                "upstreamSocks" -> str(v, 100) { it.isEmpty() || ServerSet.parseSocks(it) != null }?.let { s.copy(upstreamSocks = it) }
                "blocking" -> b?.let { s.copy(blocking = it) }
                "useDefaultBlocklist" -> b?.let { s.copy(useDefaultBlocklist = it) }
                "customBlocklist" -> (v as? String)?.takeIf { it.length < 500_000 }?.let { s.copy(customBlocklist = it) }
                "serveUsb" -> b?.let { s.copy(serveUsb = it) }
                "serveEthernet" -> b?.let { s.copy(serveEthernet = it) }
                "rtlEnabled" -> b?.let { s.copy(rtlEnabled = it) }
                "rtlPort" -> port(v, 1024)?.let { s.copy(rtlPort = it) }
                "rnsEnabled" -> b?.let { s.copy(rnsEnabled = it) }
                "rnsTransport" -> b?.let { s.copy(rnsTransport = it) }
                "rnsAutoInterface" -> b?.let { s.copy(rnsAutoInterface = it) }
                "rnsTcpPort" -> port(v, 0)?.takeIf { it == 0 || it >= 1024 }?.let { s.copy(rnsTcpPort = it) }
                "rnsTestnet" -> b?.let { s.copy(rnsTestnet = it) }
                "rnsConnect" -> str(v, 500) { c -> c.split(',').map { it.trim() }.filter { it.isNotEmpty() }.all { Interfaces.splitHostPort(it).second != null } }
                    ?.let { s.copy(rnsConnect = it) }
                "rnsDisplayName" -> str(v, 40)?.let { s.copy(rnsDisplayName = it) }
                "rnsPropagation" -> b?.let { s.copy(rnsPropagation = it) }
                "adminPassword" -> str(v, 64) { it.length >= 8 }?.let { s.copy(adminPassword = it) }
                "theme", "themeMode" -> { changed += k; s }  // the app keeps its own design
                else -> null
            } ?: n
            if (s != n) changed += k
        }
        if (s != old) {
            Homelab.updateSettings(s)
            if (s.adminPassword != old.adminPassword) HttpFileServer.logoutAll()
            if (s.networkName != old.networkName || s.passphrase != old.passphrase || s.band5GHz != old.band5GHz || s.apMode != old.apMode) {
                Homelab.log("WLAN-Einstellungen geändert – Access Point startet neu")
                onApChanged()
            }
            if (s.webPort != old.webPort || s.smbPort != old.smbPort || s.proxyPort != old.proxyPort || s.smbEnabled != old.smbEnabled ||
                s.proxyEnabled != old.proxyEnabled || s.serveUsb != old.serveUsb || s.serveEthernet != old.serveEthernet)
                Homelab.log("Einstellungen geändert – gilt nach dem nächsten Start von PocketAP")
        }
        return changed
    }

    // ------------------------------------------------------------ users
    private fun users(): JSONObject {
        val addr = runCatching { Mesh.get("/accounts").getJSONObject("accounts") }.getOrNull()
        return JSONObject().put("users", JSONArray(Homelab.settings.value.users.map {
            JSONObject().put("name", it.name).put("display", it.display).put("address", addr?.optString(it.name, "") ?: "")
        }))
    }

    private fun setUser(j: JSONObject): JSONObject {
        val pw = j.optString("password").ifEmpty { null }
        val display = if (j.has("display")) j.optString("display") else null
        val s = Homelab.settings.value
        val (list, new) = Users.set(s.users, j.optString("name"), pw, display, s.smbUser)
        Homelab.updateSettings(s.copy(users = list))
        val name = j.optString("name").trim().lowercase()
        if (pw != null) HttpFileServer.logoutUser(name)
        Homelab.log("Benutzer $name ${if (new) "angelegt" else "geändert"}")
        return users()
    }

    private fun deleteUser(name: String): JSONObject {
        val s = Homelab.settings.value
        if (s.users.none { it.name == name }) throw WebError(400, "Benutzer nicht gefunden")
        Homelab.updateSettings(s.copy(users = s.users.filter { it.name != name }))
        HttpFileServer.logoutUser(name)
        Homelab.log("Benutzer $name gelöscht")
        return users()
    }

    private fun ownPassword(role: String, user: String, body: String): JSONObject {
        if (role != "user") throw WebError(403, "nur für Benutzerkonten")
        val j = JSONObject(body.ifBlank { "{}" })
        val s = Homelab.settings.value
        val u = s.users.firstOrNull { it.name == user } ?: throw WebError(401, "Anmeldung nötig")
        if (!Users.check(j.optString("old"), u.pw)) { Thread.sleep(1000); throw WebError(403, "altes Passwort falsch") }
        Homelab.updateSettings(s.copy(users = Users.set(s.users, user, j.optString("password"), null, s.smbUser).first))
        HttpFileServer.logoutUser(user)
        return JSONObject().put("ok", true)
    }

    // ------------------------------------------------------------ mesh: admin = node address, user = own address
    private fun mesh(role: String, user: String, method: String, sub: String, query: Map<String, String>, body: String): JSONObject {
        if (role != "admin" && role != "user") throw WebError(401, "Anmeldung nötig")
        if (!Homelab.settings.value.rnsEnabled || !Mesh.active) throw WebError(409, "Reticulum ist aus")
        val acc = if (role == "user") user else ""
        val q = "account=" + enc(acc) + (query["peer"]?.let { "&peer=" + enc(it) } ?: "")
        return try {
            when (method to sub) {
                "GET" to "/status", "GET" to "/conversations", "GET" to "/messages", "GET" to "/peers" -> Mesh.get("$sub?$q")
                "POST" to "/send", "POST" to "/announce" -> Mesh.post("$sub?$q", JSONObject(body.ifBlank { "{}" }))
                else -> throw WebError(404, "unbekannt")
            }
        } catch (e: Mesh.Error) {
            throw WebError(if (e.message?.contains("LXMF-Konto") == true || e.message?.contains("läuft nicht") == true) 409 else 400, e.message ?: "Fehler")
        } catch (e: java.io.IOException) {
            throw WebError(409, "Reticulum startet …")
        }
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")
}
