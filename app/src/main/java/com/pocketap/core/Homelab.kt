package com.pocketap.core

import android.content.Context
import com.pocketap.net.NetIf
import com.pocketap.net.ScanHost
import com.pocketap.net.TrafficMonitor
import com.pocketap.security.DomainBlocklist
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import java.io.File
import java.security.SecureRandom
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

enum class ApMode { WIFI_DIRECT, LOCAL_ONLY, NONE }

data class Settings(
    val apMode: ApMode = ApMode.WIFI_DIRECT,
    val networkName: String = "PocketAP",
    val passphrase: String = "",
    val band5GHz: Boolean = false,
    val smbEnabled: Boolean = true,
    val smbPort: Int = 4445,
    val smbUser: String = "pocket",
    val smbPassword: String = "",
    val smbGuest: Boolean = false,
    val shareName: String = "share",
    val readOnly: Boolean = false,
    val webEnabled: Boolean = true,
    val webPort: Int = 8080,
    val webAuth: Boolean = true,
    val proxyEnabled: Boolean = true,
    val proxyPort: Int = 8282,
    val blocking: Boolean = true,
    val customBlocklist: String = "",
    val useDefaultBlocklist: Boolean = true,
    val upstreamSocks: String = "",
    val serveUsb: Boolean = true,
    val serveEthernet: Boolean = false,
    val rtlEnabled: Boolean = false,
    val rtlPort: Int = 1234,
    // Reticulum (RNS) + LXMF, see service/MeshService.kt
    val rnsEnabled: Boolean = false,
    val rnsTransport: Boolean = true,
    val rnsAutoInterface: Boolean = true,
    val rnsTcpPort: Int = 4242,
    val rnsTestnet: Boolean = false,
    val rnsConnect: String = "",
    val rnsDisplayName: String = "PocketAP",
    val rnsPropagation: Boolean = false,
    // web GUI: "admin" with this password; further accounts in users (see core/Users.kt)
    val adminPassword: String = "",
    val users: List<WebUser> = emptyList(),
)

data class ApInfo(
    val ssid: String = "",
    val passphrase: String = "",
    val ip: String = "",
    val iface: String = "",
    val clients: List<String> = emptyList(),
)

enum class RunState { STOPPED, STARTING, RUNNING, ERROR }

data class Status(
    val state: RunState = RunState.STOPPED,
    val ap: ApInfo = ApInfo(),
    val error: String? = null,
    val upstream: String = "offline",
    val smbSessions: Int = 0,
    val vpnActive: Boolean = false,
    val endpoints: List<NetIf> = emptyList(),
    val rtl: RtlInfo = RtlInfo(),
)

/** rtl_tcp server state: stick (tuner name) or null, connected client, data rate. */
data class RtlInfo(
    val stick: String? = null,
    val client: String? = null,
    val bytesPerSec: Long = 0,
    val note: String? = null,
)

/** Process-wide state. Everything lives inside the app; nothing is written to system settings. */
@android.annotation.SuppressLint("StaticFieldLeak") // holds only the application context
object Homelab {
    private val _status = MutableStateFlow(Status())
    val status: StateFlow<Status> = _status

    private val _settings = MutableStateFlow(Settings())
    val settings: StateFlow<Settings> = _settings

    private val _logs = MutableStateFlow<List<String>>(emptyList())
    val logs: StateFlow<List<String>> = _logs

    private val _scan = MutableStateFlow<List<ScanHost>>(emptyList())
    val scan: StateFlow<List<ScanHost>> = _scan
    val scanProgress = MutableStateFlow(-1)

    val monitor = TrafficMonitor()
    val blocklist = DomainBlocklist()
    val tick = MutableStateFlow(0L)

    private var prefsCtx: Context? = null
    private val fmt = SimpleDateFormat("HH:mm:ss", Locale.GERMANY)

    fun init(ctx: Context) {
        if (prefsCtx != null) return
        prefsCtx = ctx.applicationContext
        val p = ctx.getSharedPreferences("pocketap", Context.MODE_PRIVATE)
        var s = Settings(
            apMode = runCatching { ApMode.valueOf(p.getString("apMode", ApMode.WIFI_DIRECT.name)!!) }.getOrDefault(ApMode.WIFI_DIRECT),
            networkName = p.getString("networkName", "PocketAP")!!,
            passphrase = p.getString("passphrase", "")!!,
            band5GHz = p.getBoolean("band5", false),
            smbEnabled = p.getBoolean("smbEnabled", true),
            smbPort = p.getInt("smbPort", 4445),
            smbUser = p.getString("smbUser", "pocket")!!,
            smbPassword = p.getString("smbPassword", "")!!,
            smbGuest = p.getBoolean("smbGuest", false),
            shareName = p.getString("shareName", "share")!!,
            readOnly = p.getBoolean("readOnly", false),
            webEnabled = p.getBoolean("webEnabled", true),
            webPort = p.getInt("webPort", 8080),
            webAuth = p.getBoolean("webAuth", true),
            proxyEnabled = p.getBoolean("proxyEnabled", true),
            proxyPort = p.getInt("proxyPort", 8282),
            blocking = p.getBoolean("blocking", true),
            customBlocklist = p.getString("customBlocklist", "")!!,
            useDefaultBlocklist = p.getBoolean("useDefaultBlocklist", true),
            upstreamSocks = p.getString("upstreamSocks", "")!!,
            serveUsb = p.getBoolean("serveUsb", true),
            serveEthernet = p.getBoolean("serveEthernet", false),
            rtlEnabled = p.getBoolean("rtlEnabled", false),
            rtlPort = p.getInt("rtlPort", 1234),
            rnsEnabled = p.getBoolean("rnsEnabled", false),
            rnsTransport = p.getBoolean("rnsTransport", true),
            rnsAutoInterface = p.getBoolean("rnsAutoInterface", true),
            rnsTcpPort = p.getInt("rnsTcpPort", 4242),
            rnsTestnet = p.getBoolean("rnsTestnet", false),
            rnsConnect = p.getString("rnsConnect", "")!!,
            rnsDisplayName = p.getString("rnsDisplayName", "PocketAP")!!,
            rnsPropagation = p.getBoolean("rnsPropagation", false),
            adminPassword = p.getString("adminPassword", "")!!,
            users = Users.fromJson(p.getString("webUsers", "[]")),
        )
        if (s.adminPassword.length < 8) s = s.copy(adminPassword = randomSecret(10))
        if (s.passphrase.length < 8) s = s.copy(passphrase = randomSecret(10))
        if (s.smbPassword.isEmpty()) s = s.copy(smbPassword = randomSecret(8))
        updateSettings(s)
    }

    fun updateSettings(s: Settings) {
        _settings.value = s
        rebuildBlocklist()
        prefsCtx?.getSharedPreferences("pocketap", Context.MODE_PRIVATE)?.edit()?.apply {
            putString("apMode", s.apMode.name); putString("networkName", s.networkName); putString("passphrase", s.passphrase)
            putBoolean("band5", s.band5GHz); putBoolean("smbEnabled", s.smbEnabled); putInt("smbPort", s.smbPort)
            putString("smbUser", s.smbUser); putString("smbPassword", s.smbPassword); putBoolean("smbGuest", s.smbGuest)
            putString("shareName", s.shareName); putBoolean("readOnly", s.readOnly); putBoolean("webEnabled", s.webEnabled)
            putInt("webPort", s.webPort); putBoolean("webAuth", s.webAuth); putBoolean("proxyEnabled", s.proxyEnabled)
            putInt("proxyPort", s.proxyPort); putBoolean("blocking", s.blocking); putString("customBlocklist", s.customBlocklist)
            putBoolean("useDefaultBlocklist", s.useDefaultBlocklist); putString("upstreamSocks", s.upstreamSocks)
            putBoolean("serveUsb", s.serveUsb); putBoolean("serveEthernet", s.serveEthernet)
            putBoolean("rtlEnabled", s.rtlEnabled); putInt("rtlPort", s.rtlPort)
            putBoolean("rnsEnabled", s.rnsEnabled); putBoolean("rnsTransport", s.rnsTransport)
            putBoolean("rnsAutoInterface", s.rnsAutoInterface); putInt("rnsTcpPort", s.rnsTcpPort)
            putBoolean("rnsTestnet", s.rnsTestnet); putString("rnsConnect", s.rnsConnect)
            putString("rnsDisplayName", s.rnsDisplayName); putBoolean("rnsPropagation", s.rnsPropagation)
            putString("adminPassword", s.adminPassword); putString("webUsers", Users.toJson(s.users))
            apply()
        }
    }

    fun update(f: (Settings) -> Settings) = updateSettings(f(_settings.value))

    private fun rebuildBlocklist() {
        val s = _settings.value
        blocklist.clear()
        if (s.useDefaultBlocklist) DomainBlocklist.DEFAULTS.forEach { blocklist.add(it) }
        blocklist.load(s.customBlocklist)
    }

    fun setStatus(f: (Status) -> Status) = _status.update(f)

    fun log(msg: String) {
        val line = "${fmt.format(Date())}  $msg"
        _logs.update { (listOf(line) + it).take(400) }
    }

    fun setScan(list: List<ScanHost>) { _scan.value = list }

    fun shareDir(ctx: Context): File {
        val d = File(ctx.getExternalFilesDir(null) ?: ctx.filesDir, "Share")
        d.mkdirs()
        return d
    }

    fun randomSecret(len: Int): String {
        val chars = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        val r = SecureRandom()
        return (1..len).map { chars[r.nextInt(chars.length)] }.joinToString("")
    }
}
