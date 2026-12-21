package com.pocketap.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.material3.NavigationRail
import androidx.compose.material3.NavigationRailItem
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.unit.Dp
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Hub
import androidx.compose.material.icons.automirrored.filled.InsertDriveFile
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.Settings as SettingsIcon
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.TextButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import com.pocketap.core.ApMode
import com.pocketap.core.Settings
import com.pocketap.net.IfKind
import com.pocketap.net.Interfaces
import com.pocketap.net.NetIf
import com.pocketap.net.UsbAdapters
import com.pocketap.net.UsbInfo
import kotlinx.coroutines.delay
import com.pocketap.core.Homelab
import com.pocketap.core.RunState
import com.pocketap.files.HttpFileServer
import com.pocketap.net.NetworkScanner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

internal val Ok: Color get() = Good

/** Wide window (tablet, ChromeOS/desktop window, landscape foldable): side rail, centred content, two columns. */
internal val LocalWide = compositionLocalOf { false }
internal val WIDE = 840.dp
/** Tab labels for very narrow phones (< 360 dp), where the full words do not fit. */
private val SHORT = mapOf("Übersicht" to "Start", "Sicherheit" to "Schutz")

/** Screen content: on wide windows centred with a readable maximum width. */
@Composable
internal fun Centered(maxWidth: Dp = 900.dp, content: @Composable () -> Unit) {
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Box(Modifier.widthIn(max = if (LocalWide.current) maxWidth else Dp.Unspecified).fillMaxSize()) { content() }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppUi(onStart: () -> Unit, onStop: () -> Unit, onVpn: (Boolean) -> Unit, onQuit: () -> Unit) {
    PocketAPTheme {
        UpdateCheck(auto = true)
        var showSettings by remember { mutableStateOf(false) }
        if (showSettings) SettingsDialog { showSettings = false }
        var tab by remember { mutableIntStateOf(0) }
        val tabs = listOf("Übersicht" to Icons.Default.Home, "Dateien" to Icons.Default.Folder, "Sicherheit" to Icons.Default.Security,
            "Geräte" to Icons.Default.Devices, "Mesh" to Icons.Default.Hub, "Log" to Icons.AutoMirrored.Filled.List)
        BoxWithConstraints(Modifier.fillMaxSize()) {
        val wide = maxWidth >= WIDE
        val labels = maxWidth >= 360.dp
        Scaffold(
            topBar = {
                TopAppBar(title = { Text("PocketAP") }, actions = {
                    IconButton(onClick = { showSettings = true }) { Icon(Icons.Default.SettingsIcon, "Einstellungen") }
                    IconButton(onClick = onQuit) { Icon(Icons.Default.PowerSettingsNew, "Beenden", tint = Bad) }
                })
            },
            bottomBar = {
                if (!wide) NavigationBar {
                    tabs.forEachIndexed { i, (label, icon) ->
                        // narrow phones (< 360 dp): only the selected tab shows its label, so nothing is cut off
                        NavigationBarItem(selected = tab == i, onClick = { tab = i }, icon = { Icon(icon, label) }, alwaysShowLabel = labels,
                            modifier = Modifier.testTag("tab:$label"),
                            label = { Text(if (labels) label else SHORT[label] ?: label, fontSize = if (labels) 11.sp else 10.sp, maxLines = 1, softWrap = false) })
                    }
                }
            },
        ) { pad ->
            Row(Modifier.padding(pad).fillMaxSize()) {
                if (wide) NavigationRail {
                    tabs.forEachIndexed { i, (label, icon) ->
                        NavigationRailItem(selected = tab == i, onClick = { tab = i }, icon = { Icon(icon, label) },
                            modifier = Modifier.testTag("tab:$label"),
                            label = { Text(label, fontSize = 11.sp, maxLines = 1, softWrap = false) })
                    }
                }
                CompositionLocalProvider(LocalWide provides wide) {
                    Box(Modifier.weight(1f).fillMaxSize()) {
                        when (tab) {
                            0 -> Centered(1400.dp) { OverviewScreen(onStart, onStop) }
                            1 -> Centered { FilesScreen() }
                            2 -> Centered { SecurityScreen(onVpn) }
                            3 -> Centered { DevicesScreen() }
                            4 -> Centered { MeshScreen() }
                            5 -> Centered { LogScreen() }
                        }
                    }
                }
            }
        }
        }
    }
}

/** One scrolling column on phones; two independent columns on wide windows. */
@Composable
internal fun TwoColumns(left: @Composable () -> Unit, right: @Composable () -> Unit) {
    if (LocalWide.current) Row(Modifier.fillMaxSize()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(bottom = 16.dp)) { left() }
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(bottom = 16.dp)) { right() }
    } else Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp)) { left(); right() }
}

@Composable
internal fun Section(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp), colors = CardDefaults.cardColors(containerColor = Surface1)) {
        Column(Modifier.padding(14.dp)) {
            Text(title, fontWeight = FontWeight.Bold, color = Accent)
            Spacer(Modifier.height(8.dp))
            content()
        }
    }
}

@Composable
internal fun CopyRow(label: String, value: String) {
    val ctx = LocalContext.current
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.weight(1f)) {
            Text(label, fontSize = 12.sp, color = TextDim)
            Text(value, fontFamily = FontFamily.Monospace, fontSize = 15.sp)
        }
        IconButton(onClick = { copy(ctx, value) }) { Icon(Icons.Default.ContentCopy, "Kopieren") }
    }
}

private fun copy(ctx: Context, v: String) {
    (ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager).setPrimaryClip(ClipData.newPlainText("PocketAP", v))
    Toast.makeText(ctx, "Kopiert", Toast.LENGTH_SHORT).show()
}

@Composable
internal fun SwitchRow(label: String, checked: Boolean, sub: String? = null, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Column(Modifier.weight(1f)) {
            Text(label)
            if (sub != null) Text(sub, fontSize = 12.sp, color = TextDim)
        }
        Switch(checked = checked, onCheckedChange = onChange, modifier = Modifier.testTag("switch:$label"))
    }
}

// ============================================================ Übersicht
@Composable
private fun OverviewScreen(onStart: () -> Unit, onStop: () -> Unit) {
    val st by Homelab.status.collectAsState()
    val s by Homelab.settings.collectAsState()
    val running = st.state == RunState.RUNNING || st.state == RunState.STARTING
    TwoColumns(left = {
        Section("Status") {
            val (txt, col) = when (st.state) {
                RunState.STOPPED -> "Gestoppt" to TextDim
                RunState.STARTING -> "Startet …" to Warn
                RunState.RUNNING -> "Aktiv" to Ok
                RunState.ERROR -> "Fehler" to Bad
            }
            Text(txt, color = col, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            st.error?.let { Text(it, color = Bad) }
            Text("Internet (Uplink): ${st.upstream}", color = if (st.upstream == "offline") Warn else Ok)
            if (st.upstream == "offline") Text("Offline-Modus: Dateiaustausch funktioniert trotzdem.", fontSize = 12.sp, color = TextDim)
            Spacer(Modifier.height(10.dp))
            if (!running) {
                Button(onClick = onStart, modifier = Modifier.fillMaxWidth().height(52.dp)) { Text("Access Point starten", fontSize = 17.sp) }
            } else {
                Button(onClick = onStop, modifier = Modifier.fillMaxWidth().height(52.dp), colors = ButtonDefaults.buttonColors(containerColor = Bad)) {
                    Text("Stoppen", fontSize = 17.sp)
                }
            }
        }
        WebSection(st, s, running)
        if (st.ap.ssid.isNotEmpty()) {
            Section("WLAN beitreten") {
                CopyRow("Netzwerkname (SSID)", st.ap.ssid)
                CopyRow("Passwort", st.ap.passphrase)
                CopyRow("IP des Handys", st.ap.ip)
                Text("${st.ap.clients.size} Gerät(e) verbunden", color = Ok)
                Spacer(Modifier.height(8.dp))
                Text("Mit der Kamera scannen zum Verbinden:", fontSize = 12.sp, color = TextDim)
                Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) { QrCode(QrPayload.wifi(st.ap.ssid, st.ap.passphrase), tag = "qr_wifi") }
            }
        }
        if (running && st.endpoints.isEmpty() && st.state != RunState.STARTING) Section("Warte auf Netzwerk") {
            Text("Noch keine Schnittstelle aktiv. USB-Tethering in Android einschalten oder eine USB-Netzwerkkarte anschliessen.", fontSize = 13.sp)
        }
    }, right = {
        st.endpoints.groupBy { it.name }.values.forEach { g -> EndpointSection(g, s, st.smbSessions) }
        RtlSection(st, s, running)
        SettingsSection(running)
    })
}

/** Where and how the web server runs, with a button that opens it in the phone's browser. */
@Composable
private fun WebSection(st: com.pocketap.core.Status, s: Settings, running: Boolean) {
    val ctx = LocalContext.current
    Section("Web-GUI (Browser)") {
        if (!s.webEnabled) {
            Text("Der Web-Server ist ausgeschaltet.", color = Warn)
            SwitchRow("Web-Server einschalten", s.webEnabled, "Port ${s.webPort}") { v -> Homelab.update { it.copy(webEnabled = v) } }
            return@Section
        }
        val ep = st.endpoints.filter { !it.v6 }.sortedBy { if (it.kind == IfKind.AP) 0 else 1 }
        if (!running || ep.isEmpty()) {
            Text(if (running) "Startet, sobald ein PocketAP-Netz bereit ist …" else "Startet zusammen mit PocketAP.", color = TextDim)
            Text("Der Web-Server läuft im Handy auf Port ${s.webPort} – auf dem eigenen WLAN und (falls eingeschaltet) über USB/Ethernet, nie im Hotel-WLAN oder Mobilfunk.",
                fontSize = 12.sp, color = TextDim)
            return@Section
        }
        val url = "http://${ep.first().urlHost}:${s.webPort}"
        Text("Läuft auf Port ${s.webPort} · ${ep.joinToString { "${it.kind.label.substringBefore(' ')} ${it.ip}" }}", color = Ok, fontSize = 13.sp)
        @OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
        androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(vertical = 6.dp)) {
            Button(onClick = { runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url))) } }) { Text("Im Browser öffnen") }
            OutlinedButton(onClick = {
                ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, url), "Link teilen"))
            }) { Text("Link teilen") }
        }
        ep.forEach { e -> CopyRow("Adresse über ${e.kind.label}", "http://${e.urlHost}:${s.webPort}") }
        CopyRow("Admin-Anmeldung (Benutzer / Passwort)", "admin / ${s.adminPassword}")
        Text("So geht's: Gerät mit dem PocketAP-WLAN verbinden (QR-Code unten), dann die Adresse im Browser öffnen. " +
            "Admin sieht alles; Benutzer (im Web-GUI unter „Sicherheit“ anlegen) sehen Dateien und ihren eigenen Mesh-Chat; " +
            "der Freigabe-Benutzer ${s.smbUser} nur die Dateien.", fontSize = 12.sp, color = TextDim)
    }
}

/** Access to the services over one interface: URLs for its IPv4 address, then its IPv6 addresses. */
@Composable
private fun EndpointSection(group: List<NetIf>, s: Settings, sessions: Int) {
    val main = group.firstOrNull { !it.v6 } ?: group.firstOrNull { !it.linkLocal } ?: group.first()
    val ip = main.urlHost
    Section("Zugriff über ${main.kind.label} · ${main.ip.substringBefore('%')}") {
        if (s.webEnabled) CopyRow("Browser (alle Geräte, auch iPhone)", "http://$ip:${s.webPort}")
        if (s.smbEnabled) {
            CopyRow("SMB (macOS/Linux/Android-Dateimanager)", "smb://$ip:${s.smbPort}/${s.shareName}")
            CopyRow("SMB Benutzer / Passwort", "${s.smbUser} / ${s.smbPassword}")
            Text("Windows: Netzlaufwerk über Port ${s.smbPort} erfordert eine Portweiterleitung – einfacher per Browser.", fontSize = 12.sp, color = TextDim)
            Text("Aktive SMB-Sitzungen: $sessions", fontSize = 13.sp)
        }
        if (s.proxyEnabled) {
            Spacer(Modifier.height(6.dp))
            Text(if (main.kind == IfKind.USB_TETHER) "Internet hat der PC über USB-Tethering bereits. Proxy nur für Werbe-Blocking nötig:"
                else "Internet teilen – auf dem Gerät unter „Proxy“ eintragen:", fontSize = 13.sp)
            CopyRow("Proxy manuell (Host:Port)", "$ip:${s.proxyPort}")
            if (s.webEnabled) CopyRow("oder Proxy automatisch (PAC-URL)", "http://$ip:${s.webPort}/proxy.pac")
        }
        val v6 = group.filter { it.v6 && it !== main }
        if (v6.isNotEmpty()) {
            Spacer(Modifier.height(6.dp))
            Text("IPv6", fontSize = 12.sp, color = TextDim)
            v6.forEach { e ->
                val h = if (e.linkLocal) "[${e.ip.substringBefore('%')}%…]" else e.urlHost
                if (s.webEnabled && !e.linkLocal) CopyRow("Browser (IPv6)", "http://$h:${s.webPort}")
                else CopyRow(if (e.linkLocal) "Link-Local (mit eigener Schnittstelle, z. B. %wlan0)" else "IPv6-Adresse", e.ip.substringBefore('%'))
            }
        }
    }
}

/** rtl_tcp server for an RTL-SDR stick on the USB port. */
@Composable
private fun RtlSection(st: com.pocketap.core.Status, s: Settings, running: Boolean) {
    val ctx = LocalContext.current
    Section("RTL-SDR-Server (rtl_tcp)") {
        SwitchRow("RTL-SDR-Stick im Netz freigeben", s.rtlEnabled, "Stick per USB-OTG anstecken · Port ${s.rtlPort}") { v -> Homelab.update { it.copy(rtlEnabled = v) } }
        if (!s.rtlEnabled) return@Section
        val r = st.rtl
        if (running) {
            Text(r.stick?.let { "Stick bereit · Tuner $it" } ?: (r.note ?: "Suche Stick …"), color = if (r.stick != null) Ok else Warn, fontSize = 13.sp)
            if (r.client != null) Text("Verbunden: ${r.client} · ${fmtSize(r.bytesPerSec)}/s", color = Ok, fontSize = 13.sp)
            else if (r.stick != null) Text("Wartet auf Client (ein Client gleichzeitig)", fontSize = 13.sp, color = TextDim)
            st.endpoints.filter { !it.linkLocal }.forEach { e -> CopyRow("rtl_tcp über ${e.kind.label}${if (e.v6) " (IPv6)" else ""}", "${e.urlHost}:${s.rtlPort}") }
            if (r.stick == null) OutlinedButton(onClick = {
                com.pocketap.net.RtlTcpServer.init(ctx); com.pocketap.net.RtlTcpServer.ensureStick()
            }) { Text("Stick erneut suchen") }
        } else Text("Startet zusammen mit PocketAP.", fontSize = 12.sp, color = TextDim)
        Text("Auf dem anderen Gerät z. B. SDR++, SDR#, GQRX oder eine rtl_tcp-App: Quelle „RTL-TCP“, Adresse und Port von oben eintragen.",
            fontSize = 12.sp, color = TextDim)
        PortField("rtl_tcp-Port", s.rtlPort, setOf(s.smbPort, s.webPort, s.proxyPort)) { p -> Homelab.update { it.copy(rtlPort = p) } }
    }
}

@Composable
private fun SettingsSection(running: Boolean) {
    val s by Homelab.settings.collectAsState()
    val ctx = LocalContext.current
    Section("Access-Point-Einstellungen") {
        Text("Modus", fontSize = 12.sp, color = TextDim)
        @OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
        androidx.compose.foundation.layout.FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = s.apMode == ApMode.WIFI_DIRECT, onClick = { Homelab.update { it.copy(apMode = ApMode.WIFI_DIRECT) } }, label = { Text("Wi-Fi Direct (empfohlen)") })
            FilterChip(selected = s.apMode == ApMode.LOCAL_ONLY, onClick = { Homelab.update { it.copy(apMode = ApMode.LOCAL_ONLY) } }, label = { Text("Local-Only") })
            FilterChip(selected = s.apMode == ApMode.NONE, onClick = { Homelab.update { it.copy(apMode = ApMode.NONE) } }, label = { Text("Ohne AP", maxLines = 1, softWrap = false) })
        }
        Text(
            when (s.apMode) {
                ApMode.WIFI_DIRECT -> "Eigener Name + Passwort, funktioniert parallel zum Hotel-WLAN und komplett offline."
                ApMode.LOCAL_ONLY -> "Vom System verwaltet; SSID/Passwort werden zufällig vergeben. Kann bestehendes WLAN trennen."
                ApMode.NONE -> "Kein WLAN-AP – Dienste nur über USB-Tethering und/oder USB-Netzwerkkarte (Ethernet)."
            },
            fontSize = 12.sp, color = TextDim,
        )
        if (s.apMode == ApMode.WIFI_DIRECT) {
            var name by remember(s.networkName) { mutableStateOf(s.networkName) }
            var pass by remember(s.passphrase) { mutableStateOf(s.passphrase) }
            var band by remember(s.band5GHz) { mutableStateOf(s.band5GHz) }
            val ssid = com.pocketap.net.HotspotController.p2pName(name)
            OutlinedTextField(name, { name = it.take(32) }, label = { Text("WLAN-Name (SSID)") }, singleLine = true,
                modifier = Modifier.fillMaxWidth().testTag("ssid"),
                supportingText = { Text("Sichtbar als „$ssid“ – Android verlangt bei Wi-Fi Direct den Anfang DIRECT-xy. Eigener Anfang möglich, z. B. DIRECT-Ab-Ferien.") })
            OutlinedTextField(pass, { pass = it.take(63) }, label = { Text("WLAN-Passwort (8–63 Zeichen)") }, singleLine = true,
                modifier = Modifier.fillMaxWidth().testTag("pass"), isError = pass.length < 8,
                supportingText = if (pass.length < 8) ({ Text("Mindestens 8 Zeichen") }) else null)
            TextButton(onClick = { pass = Homelab.randomSecret(10) }) { Text("Zufälliges Passwort") }
            SwitchRow("5 GHz verwenden", band, "Schneller, aber nicht jedes Gerät/Land unterstützt es") { band = it }
            val dirty = name != s.networkName || pass != s.passphrase || band != s.band5GHz
            Button(enabled = dirty && pass.length >= 8 && name.isNotBlank(), modifier = Modifier.fillMaxWidth(), onClick = {
                Homelab.update { it.copy(networkName = name.trim(), passphrase = pass, band5GHz = band) }
                if (running) com.pocketap.service.HomelabService.restartAp(ctx)
            }) { Text(if (running) "Übernehmen und WLAN neu starten" else "Übernehmen") }
            if (running && dirty) Text("Verbundene Geräte müssen sich danach neu verbinden.", fontSize = 12.sp, color = TextDim)
        }
        if (running) Text("Modus-Wechsel gilt beim nächsten Start von PocketAP.", fontSize = 12.sp, color = TextDim)
    }
    if (running) return
    Section("Dienste") {
        SwitchRow("SMB-Server", s.smbEnabled, "Port ${s.smbPort}") { v -> Homelab.update { it.copy(smbEnabled = v) } }
        SwitchRow("Web-Dateiserver", s.webEnabled, "Port ${s.webPort}") { v -> Homelab.update { it.copy(webEnabled = v) } }
        SwitchRow("Internet teilen (Proxy)", s.proxyEnabled, "Port ${s.proxyPort}") { v -> Homelab.update { it.copy(proxyEnabled = v) } }
        SwitchRow("Über USB-Tethering anbieten", s.serveUsb, "Wenn USB-Tethering in Android aktiv ist") { v -> Homelab.update { it.copy(serveUsb = v) } }
        SwitchRow("Über Ethernet / USB-Netzwerkkarte anbieten", s.serveEthernet, "Nur in vertrauenswürdigen Netzen einschalten") { v -> Homelab.update { it.copy(serveEthernet = v) } }
        SwitchRow("Nur lesen", s.readOnly, "Andere Geräte können nichts ändern/löschen") { v -> Homelab.update { it.copy(readOnly = v) } }
        var user by remember(s.smbUser) { mutableStateOf(s.smbUser) }
        var pw by remember(s.smbPassword) { mutableStateOf(s.smbPassword) }
        OutlinedTextField(user, { user = it; if (it.isNotBlank()) Homelab.update { c -> c.copy(smbUser = it.trim()) } }, label = { Text("Benutzer (SMB + Web)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(pw, { pw = it; if (it.isNotEmpty()) Homelab.update { c -> c.copy(smbPassword = it) } }, label = { Text("Passwort (SMB + Web)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        SwitchRow("Gastzugang SMB (ohne Passwort)", s.smbGuest) { v -> Homelab.update { it.copy(smbGuest = v) } }
        SwitchRow("Web-Login verlangen", s.webAuth) { v -> Homelab.update { it.copy(webAuth = v) } }
        CopyRow("Web-GUI Admin (alle Einstellungen, Benutzer, Mesh)", "admin / ${s.adminPassword}")
        Text("${s.users.size} Benutzer · Benutzer verwaltest du im Web-GUI unter „Sicherheit“ (jeder mit eigenem Mesh-Chat).", fontSize = 12.sp, color = TextDim)
        TextButton(onClick = { Homelab.update { it.copy(adminPassword = Homelab.randomSecret(10)) }; com.pocketap.files.HttpFileServer.logoutAll() }) {
            Text("Neues Admin-Passwort erzeugen")
        }
        PortField("SMB-Port", s.smbPort, setOf(s.webPort, s.proxyPort, s.rtlPort)) { p -> Homelab.update { it.copy(smbPort = p) } }
        PortField("Web-Port", s.webPort, setOf(s.smbPort, s.proxyPort, s.rtlPort)) { p -> Homelab.update { it.copy(webPort = p) } }
        PortField("Proxy-Port", s.proxyPort, setOf(s.smbPort, s.webPort, s.rtlPort)) { p -> Homelab.update { it.copy(proxyPort = p) } }
    }
}

@Composable
private fun PortField(label: String, value: Int, taken: Set<Int>, onChange: (Int) -> Unit) {
    var t by remember(value) { mutableStateOf(value.toString()) }
    fun valid(v: String) = v.toIntOrNull()?.let { it in 1025..65535 && it !in taken } ?: false
    OutlinedTextField(t, { v -> t = v; if (valid(v)) onChange(v.toInt()) }, label = { Text(label) },
        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth(),
        isError = !valid(t), supportingText = if (!valid(t)) ({ Text("1025–65535, nicht doppelt belegt") }) else null)
}

// ============================================================ Dateien
@Composable
private fun FilesScreen() {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val dir = remember { Homelab.shareDir(ctx) }
    var cwd by remember { mutableStateOf(dir) }
    var files by remember { mutableStateOf(listOf<File>()) }
    val tick by Homelab.tick.collectAsState()
    var refresh by remember { mutableIntStateOf(0) }
    var toDelete by remember { mutableStateOf<File?>(null) }
    toDelete?.let { f ->
        AlertDialog(
            onDismissRequest = { toDelete = null },
            title = { Text("Löschen?") },
            text = { Text(if (f.isDirectory) "Ordner „${f.name}“ mit allen Inhalten löschen?" else "„${f.name}“ löschen?") },
            confirmButton = { TextButton(onClick = { if (f.isDirectory) f.deleteRecursively() else f.delete(); toDelete = null; refresh++ }) { Text("Löschen", color = Bad) } },
            dismissButton = { TextButton(onClick = { toDelete = null }) { Text("Abbrechen") } },
        )
    }
    LaunchedEffect(cwd, tick, refresh) {
        files = withContext(Dispatchers.IO) { (cwd.listFiles() ?: emptyArray()).sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() })) }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        scope.launch(Dispatchers.IO) {
            uris.forEach { importUri(ctx, it, cwd) }
            withContext(Dispatchers.Main) { refresh++; Toast.makeText(ctx, "${uris.size} Datei(en) importiert", Toast.LENGTH_SHORT).show() }
        }
    }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { picker.launch("*/*") }) { Text("＋ Importieren") }
            OutlinedButton(onClick = { picker.launch("image/*") }) { Text("Fotos") }
            if (cwd != dir) OutlinedButton(onClick = { cwd = cwd.parentFile ?: dir }) { Text("⬆ Zurück") }
        }
        Text("Freigabe: /${cwd.path.removePrefix(dir.path).trim('/')}", Modifier.padding(horizontal = 12.dp), fontSize = 12.sp, color = TextDim)
        if (files.isEmpty()) Text("Noch keine Dateien. Importiere Fotos oder lade sie von einem anderen Gerät hoch.", Modifier.padding(16.dp), color = TextDim)
        LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
            items(files, key = { it.path }) { f ->
                Row(Modifier.fillMaxWidth().clickable { if (f.isDirectory) cwd = f else open(ctx, f) }.padding(horizontal = 12.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(if (f.isDirectory) Icons.Default.Folder else Icons.AutoMirrored.Filled.InsertDriveFile, null, tint = Accent)
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(f.name, maxLines = 1)
                        if (f.isFile) Text("${fmtSize(f.length())} · ${SimpleDateFormat("dd.MM. HH:mm", Locale.GERMANY).format(Date(f.lastModified()))}", fontSize = 12.sp, color = TextDim)
                    }
                    if (f.isFile) {
                        IconButton(onClick = { scope.launch(Dispatchers.IO) { val ok = exportToDownloads(ctx, f); withContext(Dispatchers.Main) {
                            Toast.makeText(ctx, if (ok) "In Downloads/PocketAP gespeichert" else "Export fehlgeschlagen", Toast.LENGTH_SHORT).show() } } }) {
                            Icon(Icons.Default.Save, "Speichern")
                        }
                        IconButton(onClick = { share(ctx, f) }) { Icon(Icons.Default.Share, "Teilen") }
                    }
                    IconButton(onClick = { toDelete = f }) { Icon(Icons.Default.Delete, "Löschen", tint = Bad) }
                }
                HorizontalDivider(color = OutlineVariant)
            }
        }
    }
}

private fun openTetherSettings(ctx: Context) {
    // Only opens Android's own screen – the user decides; the app changes nothing itself.
    val candidates = listOf(
        Intent().setClassName("com.android.settings", "com.android.settings.Settings\$TetherSettingsActivity"),
        Intent().setClassName("com.android.settings", "com.android.settings.TetherSettings"),
        Intent(android.provider.Settings.ACTION_WIRELESS_SETTINGS),
    )
    val ok = candidates.any { i -> runCatching { ctx.startActivity(i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isSuccess }
    if (!ok) Toast.makeText(ctx, "Bitte in den Android-Einstellungen „Hotspot & Tethering“ öffnen", Toast.LENGTH_LONG).show()
}

internal fun fmtSize(b: Long) = when { b < 1024 -> "$b B"; b < 1 shl 20 -> "${b / 1024} KB"; b < 1 shl 30 -> "%.1f MB".format(b / 1048576.0); else -> "%.2f GB".format(b / 1073741824.0) }

private fun importUri(ctx: Context, uri: Uri, dir: File) {
    var name = "datei_${System.currentTimeMillis()}"
    ctx.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
        if (c.moveToFirst()) c.getString(0)?.let { name = it.replace('/', '_') }
    }
    var target = File(dir, name)
    var i = 1
    while (target.exists()) { target = File(dir, name.substringBeforeLast('.') + " ($i)" + (if (name.contains('.')) "." + name.substringAfterLast('.') else "")); i++ }
    ctx.contentResolver.openInputStream(uri)?.use { inp -> target.outputStream().use { inp.copyTo(it, 64 * 1024) } }
}

private fun exportToDownloads(ctx: Context, f: File): Boolean = runCatching {
    val values = ContentValues().apply {
        put(MediaStore.MediaColumns.DISPLAY_NAME, f.name)
        put(MediaStore.MediaColumns.MIME_TYPE, HttpFileServer.mimeOf(f.name).substringBefore(';'))
        put(MediaStore.MediaColumns.RELATIVE_PATH, "Download/PocketAP")
    }
    val uri = ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return false
    ctx.contentResolver.openOutputStream(uri)?.use { o -> f.inputStream().use { it.copyTo(o, 64 * 1024) } }
    true
}.getOrDefault(false)

private fun uriFor(ctx: Context, f: File) = FileProvider.getUriForFile(ctx, "com.pocketap.files", f)

private fun open(ctx: Context, f: File) {
    runCatching {
        ctx.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uriFor(ctx, f), HttpFileServer.mimeOf(f.name).substringBefore(';'))
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
    }.onFailure { Toast.makeText(ctx, "Keine App zum Öffnen gefunden", Toast.LENGTH_SHORT).show() }
}

private fun share(ctx: Context, f: File) {
    val i = Intent(Intent.ACTION_SEND).setType(HttpFileServer.mimeOf(f.name).substringBefore(';'))
        .putExtra(Intent.EXTRA_STREAM, uriFor(ctx, f)).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    ctx.startActivity(Intent.createChooser(i, "Teilen"))
}

// ============================================================ Sicherheit
@Composable
private fun SecurityScreen(onVpn: (Boolean) -> Unit) {
    val s by Homelab.settings.collectAsState()
    val st by Homelab.status.collectAsState()
    Homelab.tick.collectAsState().value
    Column(Modifier.verticalScroll(rememberScrollState()).padding(bottom = 16.dp)) {
        Section("Werbe- & Tracker-Blocking") {
            SwitchRow("Domain-Blocking aktiv", s.blocking, "${Homelab.blocklist.size} Domains in der Sperrliste") { v -> Homelab.update { it.copy(blocking = v) } }
            SwitchRow("Eingebaute Liste verwenden", s.useDefaultBlocklist) { v -> Homelab.update { it.copy(useDefaultBlocklist = v) } }
            var txt by remember(s.customBlocklist) { mutableStateOf(s.customBlocklist) }
            OutlinedTextField(txt, { txt = it }, label = { Text("Eigene Sperrliste (eine Domain pro Zeile, hosts-Format ok)") },
                modifier = Modifier.fillMaxWidth().height(160.dp))
            Button(onClick = { Homelab.update { it.copy(customBlocklist = txt) } }) { Text("Liste übernehmen") }
            Text("Gilt für alle Geräte, die über den Proxy surfen, und – mit DNS-Filter – für dieses Handy.", fontSize = 12.sp, color = TextDim)
        }
        Section("DNS-Filter / VPN für dieses Handy") {
            SwitchRow("DNS-Filter-VPN", st.vpnActive, "Lokales VPN, filtert DNS-Anfragen aller Apps. Endet automatisch beim Schliessen.") { onVpn(it) }
            Text("Hinweis: „Privates DNS“ in den Android-Einstellungen umgeht den Filter. Es wird keine Systemeinstellung verändert.", fontSize = 12.sp, color = TextDim)
        }
        Section("VPN-Kette für verbundene Geräte") {
            var socks by remember(s.upstreamSocks) { mutableStateOf(s.upstreamSocks) }
            OutlinedTextField(socks, { socks = it }, label = { Text("Upstream-SOCKS5 (host:port), z. B. 127.0.0.1:9050") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            Button(onClick = { Homelab.update { it.copy(upstreamSocks = socks.trim()) } }) { Text("Übernehmen") }
            Text("Leitet den gesamten Proxy-Verkehr deiner Geräte über einen SOCKS5-Tunnel (z. B. Orbot/Tor, SSH-Tunnel oder eine VPN-App mit SOCKS). " +
                "Läuft auf dem Handy eine andere VPN-App, nutzt der Proxy diese automatisch.", fontSize = 12.sp, color = TextDim)
        }
        Section("Abschottung") {
            Text("• Dienste lauschen nur im eigenen Access-Point-Netz – nicht im Hotel-WLAN.\n" +
                "• SMB mit NTLMv2-Login und Signierung, Web-Zugang mit Passwort.\n" +
                "• Beim Beenden/Wegwischen der App werden AP, Server und VPN entfernt – keine Android-Einstellung bleibt verändert.", fontSize = 13.sp)
        }
    }
}

// ============================================================ Geräte
@Composable
private fun DevicesScreen() {
    val st by Homelab.status.collectAsState()
    val scan by Homelab.scan.collectAsState()
    val progress by Homelab.scanProgress.collectAsState()
    val tick by Homelab.tick.collectAsState()
    val monitorVersion = Homelab.monitor.version
    val clients = remember(tick, monitorVersion) { Homelab.monitor.clients.values.sortedByDescending { it.up.get() + it.down.get() } }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    var ifs by remember { mutableStateOf(listOf<NetIf>()) }
    var usb by remember { mutableStateOf(listOf<UsbInfo>()) }
    LaunchedEffect(Unit) {
        while (true) {
            ifs = withContext(Dispatchers.IO) { Interfaces.list() }
            usb = withContext(Dispatchers.IO) { UsbAdapters.list(ctx) }
            delay(2000)
        }
    }
    var scanTarget by remember { mutableStateOf<String?>(null) }
    val scanEps = st.endpoints.filter { !it.v6 }  // IPv6 subnets are far too large to sweep
    val target = scanEps.firstOrNull { it.ip == scanTarget } ?: scanEps.firstOrNull()
    LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
        item {
            Section("Schnittstellen & USB") {
                ifs.filter { it.kind != IfKind.OTHER }.forEach { n ->
                    val served = st.endpoints.any { it.ip == n.ip }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("${n.kind.label} · ${n.name}", fontWeight = FontWeight.Bold)
                            Text("${n.cidr}${if (!n.up) " (down)" else ""}", fontSize = 12.sp, color = TextDim)
                        }
                        Text(if (served) "Dienste aktiv" else "–", color = if (served) Ok else TextDim, fontSize = 12.sp)
                    }
                }
                if (ifs.none { it.kind == IfKind.USB_TETHER || it.kind == IfKind.ETHERNET })
                    Text("Keine USB-/Ethernet-Schnittstelle aktiv.", fontSize = 12.sp, color = TextDim)
                Spacer(Modifier.height(6.dp))
                Text("USB-Geräte (OTG)", fontSize = 12.sp, color = TextDim)
                if (usb.isEmpty()) Text("Keine angeschlossen", fontSize = 13.sp)
                usb.forEach { u ->
                    val hasIf = ifs.any { it.kind == IfKind.ETHERNET }
                    Text("• ${u.name} (${u.ids}) – ${u.detail}" + if (u.isNetwork) (if (hasIf) ", von Android eingebunden" else ", kein Android-Treiber aktiv") else "",
                        fontSize = 13.sp, color = if (u.isNetwork && !hasIf) Warn else TextMain)
                }
                Spacer(Modifier.height(6.dp))
                OutlinedButton(onClick = { openTetherSettings(ctx) }) { Text("USB-Tethering in Android öffnen") }
                Text("USB-Tethering schaltest du selbst in Android ein. Android beendet es automatisch beim Abstecken. USB-Netzwerkkarten bindet Android selbst als Ethernet ein.",
                    fontSize = 12.sp, color = TextDim)
            }
        }
        item {
            Section("Verbundene Geräte (Wi-Fi Direct)") {
                if (st.ap.clients.isEmpty()) Text("Keine", color = TextDim)
                st.ap.clients.forEach { Text("• $it") }
            }
        }
        item {
            Section("Netzwerkscan") {
                if (scanEps.size > 1) Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    scanEps.forEach { e -> FilterChip(selected = e == target, onClick = { scanTarget = e.ip }, label = { Text(e.kind.label.substringBefore(' ')) }) }
                }
                Button(enabled = target != null && progress < 0, onClick = {
                    val ip = target?.ip ?: return@Button
                    scope.launch(Dispatchers.IO) {
                        Homelab.scanProgress.value = 0
                        val res = NetworkScanner.scan(ip) { Homelab.scanProgress.value = it }
                        Homelab.setScan(res)
                        Homelab.log("Netzwerkscan: ${res.size} Gerät(e) gefunden")
                        Homelab.scanProgress.value = -1
                    }
                }) { Text(if (progress >= 0) "Scanne … $progress%" else "Netz scannen") }
                if (progress >= 0) LinearProgressIndicator(progress = { progress / 100f }, modifier = Modifier.fillMaxWidth().padding(top = 6.dp))
                if (target == null) Text("Erst PocketAP starten.", fontSize = 12.sp, color = TextDim)
                else Text("Scannt das IPv4-Subnetz (IPv6-Netze sind zu gross für einen Scan).", fontSize = 12.sp, color = TextDim)
                scan.forEach { h ->
                    Spacer(Modifier.height(8.dp))
                    Text("${h.ip}${h.hostname?.let { " · $it" } ?: ""}  (${h.latencyMs} ms)", fontWeight = FontWeight.Bold)
                    h.mac?.let { Text("MAC $it", fontSize = 12.sp, color = TextDim) }
                    Text(if (h.openPorts.isEmpty()) "keine offenen Ports" else h.openPorts.joinToString { p -> "$p ${NetworkScanner.PORT_NAMES[p] ?: ""}".trim() },
                        fontSize = 13.sp, color = if (h.openPorts.any { it in listOf(21, 23, 445, 3389) }) Warn else TextMain)
                }
            }
        }
        item {
            Section("Traffic pro Gerät") {
                if (clients.isEmpty()) Text("Noch kein Verkehr.", color = TextDim)
                clients.forEach { c ->
                    Text(c.ip, fontWeight = FontWeight.Bold)
                    Text("↑ ${fmtSize(c.up.get())}  ↓ ${fmtSize(c.down.get())}  · ${c.requests.get()} Verb. · ${c.blocked.get()} blockiert", fontSize = 13.sp)
                    val top = c.hosts.entries.sortedByDescending { it.value }.take(5).joinToString { "${it.key} (${it.value})" }
                    if (top.isNotEmpty()) Text("Top: $top", fontSize = 12.sp, color = TextDim)
                    Spacer(Modifier.height(6.dp))
                }
                if (clients.isNotEmpty()) OutlinedButton(onClick = { Homelab.monitor.clear() }) { Text("Zurücksetzen") }
            }
        }
    }
}

// ============================================================ Log
@Composable
private fun LogScreen() {
    val logs by Homelab.logs.collectAsState()
    val tick by Homelab.tick.collectAsState()
    val monitorVersion = Homelab.monitor.version
    val recent = remember(tick, monitorVersion) { Homelab.monitor.recent() }
    var showConn by remember { mutableStateOf(true) }
    Column {
        Row(Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = showConn, onClick = { showConn = true }, label = { Text("Verbindungen") })
            FilterChip(selected = !showConn, onClick = { showConn = false }, label = { Text("Ereignisse") })
        }
        val fmt = remember { SimpleDateFormat("HH:mm:ss", Locale.GERMANY) }
        LazyColumn(contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp)) {
            if (showConn) {
                items(recent) { r ->
                    Text("${fmt.format(Date(r.time))} ${r.client} ${r.kind} ${r.host}:${r.port}" +
                        (if (r.blocked) "  ⛔ blockiert" else "  ↑${fmtSize(r.up)} ↓${fmtSize(r.down)}"),
                        fontFamily = FontFamily.Monospace, fontSize = 11.sp, color = if (r.blocked) Bad else TextMain)
                }
            } else {
                items(logs) { Text(it, fontFamily = FontFamily.Monospace, fontSize = 11.sp) }
            }
        }
    }
}

/** App settings: theme (same styles as the other Pocket apps) and update check. */
@OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)
@Composable
private fun SettingsDialog(onClose: () -> Unit) {
    val ctx = LocalContext.current
    androidx.compose.material3.AlertDialog(
        onDismissRequest = onClose,
        title = { Text("Einstellungen") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                Text("Design", fontSize = 12.sp, color = TextDim)
                androidx.compose.foundation.layout.FlowRow(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp)) {
                    ThemeStyle.entries.forEach { s ->
                        androidx.compose.material3.FilterChip(selected = AppTheme.style == s, onClick = { AppTheme.set(style = s) },
                            label = { Text(s.title, maxLines = 1, softWrap = false) })
                    }
                }
                androidx.compose.foundation.layout.FlowRow(horizontalArrangement = androidx.compose.foundation.layout.Arrangement.spacedBy(6.dp)) {
                    ThemeMode.entries.forEach { m ->
                        androidx.compose.material3.FilterChip(selected = AppTheme.mode == m, onClick = { AppTheme.set(mode = m) },
                            label = { Text(m.title, maxLines = 1, softWrap = false) })
                    }
                }
                Spacer(Modifier.height(12.dp))
                val ver = remember { runCatching { ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName }.getOrNull() ?: "" }
                Text("Version $ver", fontSize = 12.sp, color = TextDim)
                UpdateCheck(auto = false)
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text("Schliessen") } },
    )
}
