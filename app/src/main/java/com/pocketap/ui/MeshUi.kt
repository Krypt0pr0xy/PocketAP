package com.pocketap.ui

import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.pocketap.core.Homelab
import com.pocketap.core.Mesh
import com.pocketap.core.RunState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private fun JSONArray?.objects(): List<JSONObject> = if (this == null) emptyList() else (0 until length()).map { getJSONObject(it) }

/** Test hook: fixed node data instead of the :mesh process (screenshots). */
internal object MeshPreview {
    @Volatile var status: JSONObject? = null
    @Volatile var conversations: JSONArray? = null
    @Volatile var peers: JSONArray? = null
}

// ============================================================ Mesh (Reticulum / LXMF)
@Composable
internal fun MeshScreen() {
    val s by Homelab.settings.collectAsState()
    val st by Homelab.status.collectAsState()
    val running = st.state != RunState.STOPPED
    var status by remember { mutableStateOf(MeshPreview.status) }
    var convs by remember { mutableStateOf(MeshPreview.conversations.objects()) }
    var peers by remember { mutableStateOf(MeshPreview.peers.objects()) }
    var chat by remember { mutableStateOf<String?>(null) }   // peer hash, "" = new message
    var reload by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    LaunchedEffect(reload) {
        while (MeshPreview.status == null) {
            withContext(Dispatchers.IO) {
                status = runCatching { Mesh.get("/status") }.getOrNull()
                if (status?.optBoolean("running") == true) {
                    convs = runCatching { Mesh.get("/conversations").getJSONArray("conversations").objects() }.getOrDefault(convs)
                    peers = runCatching { Mesh.get("/peers").getJSONArray("peers").objects() }.getOrDefault(peers)
                }
            }
            delay(2500)
        }
    }
    chat?.let { peer -> ChatView(peer, peers) { chat = null; reload++ }; return }
    val up = status?.optBoolean("running") == true
    LazyColumn(contentPadding = PaddingValues(bottom = 16.dp)) {
        item {
            Section("Reticulum-Knoten") {
                SwitchRow("Reticulum aktiv", s.rnsEnabled, "Transport-Knoten und LXMF-Nachrichten (Sideband, NomadNet, MeshChat)") { v ->
                    Homelab.update { it.copy(rnsEnabled = v) }
                }
                when {
                    !s.rnsEnabled -> Text("Aus. Reticulum ist ein verschlüsseltes Mesh-Netz, das auch ohne Internet funktioniert.", fontSize = 12.sp, color = TextDim)
                    !running -> Text("Startet zusammen mit PocketAP.", fontSize = 12.sp, color = TextDim)
                    !up -> Text(status?.optString("error")?.takeIf { it.isNotBlank() && it != "null" } ?: "Startet …", fontSize = 13.sp, color = Warn)
                    else -> {
                        CopyRow("Meine LXMF-Adresse", status!!.optString("address"))
                        Text(listOfNotNull(
                            if (status!!.optBoolean("transport")) "Transport-Knoten (leitet für andere weiter)" else "Endpunkt",
                            if (status!!.optBoolean("propagation")) "Propagation-Node aktiv" else null,
                        ).joinToString(" · "), fontSize = 13.sp)
                        Text("${status!!.optInt("paths")} bekannte Pfade · ${status!!.optInt("peers")} LXMF-Teilnehmer gehört", fontSize = 12.sp, color = TextDim)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 6.dp)) {
                            Button(onClick = { chat = "" }) { Text("Neue Nachricht") }
                            OutlinedButton(onClick = {
                                scope.launch(Dispatchers.IO) {
                                    val ok = runCatching { Mesh.post("/announce") }.isSuccess
                                    withContext(Dispatchers.Main) { Toast.makeText(ctx, if (ok) "Announce gesendet" else "Fehlgeschlagen", Toast.LENGTH_SHORT).show() }
                                }
                            }) { Text("Announce senden") }
                        }
                    }
                }
            }
        }
        if (up) {
            item {
                Section("Schnittstellen") {
                    val ifs = status!!.optJSONArray("interfaces").objects()
                    if (ifs.isEmpty()) Text("Keine. TCP-Port, Testnetz oder andere Knoten in den Einstellungen unten.", fontSize = 12.sp, color = TextDim)
                    ifs.forEach { i ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(i.optString("name"), fontWeight = FontWeight.Bold)
                                Text("↓ ${fmtSize(i.optLong("rx"))} · ↑ ${fmtSize(i.optLong("tx"))}" +
                                    (if (!i.isNull("clients")) " · ${i.optInt("clients")} verbunden" else ""), fontSize = 12.sp, color = TextDim)
                            }
                            Text(if (i.optBoolean("online")) "online" else "offline", fontSize = 12.sp, color = if (i.optBoolean("online")) Ok else Warn)
                        }
                    }
                }
            }
            item {
                Section("Unterhaltungen") {
                    if (convs.isEmpty()) Text("Noch keine Nachrichten.", fontSize = 13.sp, color = TextDim)
                    convs.forEach { c ->
                        Column(Modifier.fillMaxWidth().clickable { chat = c.optString("peer") }.padding(vertical = 6.dp)) {
                            Row {
                                Text(c.optString("name").ifBlank { c.optString("peer").take(12) + "…" }, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                                if (c.optInt("unread") > 0) Text("${c.optInt("unread")} neu", color = Accent, fontSize = 12.sp)
                            }
                            Text(c.optString("last"), fontSize = 13.sp, color = TextDim, maxLines = 1)
                        }
                    }
                }
            }
            item {
                Section("Gehörte Teilnehmer") {
                    if (peers.isEmpty()) Text("Noch keine Announces empfangen.", fontSize = 13.sp, color = TextDim)
                    peers.take(50).forEach { p ->
                        Column(Modifier.fillMaxWidth().clickable { chat = p.optString("hash") }.padding(vertical = 6.dp)) {
                            Text(p.optString("name").ifBlank { "Unbenannt" }, fontWeight = FontWeight.Bold)
                            Text(p.optString("hash"), fontFamily = FontFamily.Monospace, fontSize = 12.sp, color = TextDim)
                        }
                    }
                }
            }
        }
        item { MeshSettings() }
    }
}

@Composable
private fun MeshSettings() {
    val s by Homelab.settings.collectAsState()
    Section("Reticulum-Einstellungen") {
        Text("Änderungen starten den Reticulum-Knoten neu.", fontSize = 12.sp, color = TextDim)
        SwitchRow("Transport-Knoten", s.rnsTransport, "Leitet Pakete für andere Reticulum-Geräte weiter") { v -> Homelab.update { it.copy(rnsTransport = v) } }
        SwitchRow("Im PocketAP-Netz automatisch finden", s.rnsAutoInterface, "AutoInterface auf Access Point und USB") { v -> Homelab.update { it.copy(rnsAutoInterface = v) } }
        SwitchRow("LXMF-Propagation-Node", s.rnsPropagation, "Speichert Nachrichten für Teilnehmer, die gerade offline sind") { v -> Homelab.update { it.copy(rnsPropagation = v) } }
        SwitchRow("Mit dem öffentlichen Testnetz verbinden", s.rnsTestnet, "Über das Internet (Amsterdam-Knoten)") { v -> Homelab.update { it.copy(rnsTestnet = v) } }
        var name by remember(s.rnsDisplayName) { mutableStateOf(s.rnsDisplayName) }
        OutlinedTextField(name, { name = it; Homelab.update { c -> c.copy(rnsDisplayName = it.take(40)) } }, label = { Text("Anzeigename") },
            singleLine = true, modifier = Modifier.fillMaxWidth())
        var connect by remember(s.rnsConnect) { mutableStateOf(s.rnsConnect) }
        OutlinedTextField(connect, { connect = it; Homelab.update { c -> c.copy(rnsConnect = it) } },
            label = { Text("Andere Knoten (Host:Port, mit Komma getrennt)") }, placeholder = { Text("z. B. 10.0.0.5:4242") },
            singleLine = true, modifier = Modifier.fillMaxWidth())
        var port by remember(s.rnsTcpPort) { mutableStateOf(s.rnsTcpPort.toString()) }
        fun valid(v: String) = v.toIntOrNull()?.let { it == 0 || it in 1025..65535 } ?: false
        OutlinedTextField(port, { v -> port = v; if (valid(v)) Homelab.update { it.copy(rnsTcpPort = v.toInt()) } },
            label = { Text("TCP-Port für andere Knoten (0 = aus)") }, singleLine = true, isError = !valid(port),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth())
        Text("Der TCP-Server lauscht im PocketAP-WLAN (ohne Access Point auf allen Netzen). LoRa per RNode gibt es in der Linux-Version (Raspberry Pi, BeagleBone).",
            fontSize = 12.sp, color = TextDim)
    }
}

@Composable
private fun ChatView(initialPeer: String, peers: List<JSONObject>, onBack: () -> Unit) {
    var peer by remember { mutableStateOf(initialPeer) }
    var to by remember { mutableStateOf("") }
    var text by remember { mutableStateOf("") }
    var msgs by remember { mutableStateOf(listOf<JSONObject>()) }
    var name by remember { mutableStateOf(peers.firstOrNull { it.optString("hash") == initialPeer }?.optString("name").orEmpty()) }
    var sending by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    val list = rememberLazyListState()
    LaunchedEffect(peer) {
        while (peer.isNotEmpty()) {
            withContext(Dispatchers.IO) {
                runCatching { Mesh.get("/messages?peer=$peer") }.getOrNull()?.let { j ->
                    msgs = j.optJSONArray("messages").objects()
                    j.optString("name").takeIf { it.isNotBlank() }?.let { name = it }
                }
            }
            if (msgs.isNotEmpty()) list.scrollToItem(msgs.size - 1)
            delay(2000)
        }
    }
    val fmt = remember { SimpleDateFormat("dd.MM. HH:mm", Locale.GERMANY) }
    Column(Modifier.fillMaxSize()) {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(horizontal = 4.dp)) {
            IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Zurück") }
            Column {
                Text(if (peer.isEmpty()) "Neue Nachricht" else name.ifBlank { "Unbenannt" }, fontWeight = FontWeight.Bold)
                if (peer.isNotEmpty()) Text(peer, fontFamily = FontFamily.Monospace, fontSize = 11.sp, color = TextDim)
            }
        }
        if (peer.isEmpty()) OutlinedTextField(to, { to = it.trim() }, label = { Text("LXMF-Adresse des Empfängers (32 Hex-Zeichen)") },
            singleLine = true, modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp))
        LazyColumn(Modifier.weight(1f).fillMaxWidth(), state = list, contentPadding = PaddingValues(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (msgs.isEmpty()) item { Text("Noch keine Nachrichten.", fontSize = 13.sp, color = TextDim) }
            items(msgs) { m ->
                val out = m.optString("dir") == "out"
                Box(Modifier.fillMaxWidth(), contentAlignment = if (out) Alignment.CenterEnd else Alignment.CenterStart) {
                    Column(Modifier.widthIn(max = 300.dp).background(if (out) Selected else Surface2, RoundedCornerShape(14.dp)).padding(10.dp)) {
                        Text(m.optString("content"))
                        Text(fmt.format(Date((m.optDouble("time") * 1000).toLong())) + if (out) " · " + when (m.optString("state")) {
                            "delivered" -> "zugestellt"; "failed" -> "fehlgeschlagen"; else -> "wird gesendet"
                        } else "", fontSize = 11.sp, color = TextDim)
                    }
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(12.dp)) {
            OutlinedTextField(text, { text = it }, placeholder = { Text("Nachricht") }, modifier = Modifier.weight(1f), maxLines = 4)
            Spacer(Modifier.height(1.dp).padding(4.dp))
            IconButton(enabled = !sending && text.isNotBlank() && (peer.isNotEmpty() || to.length == 32), onClick = {
                val target = peer.ifEmpty { to.lowercase().trim('<', '>') }
                val body = JSONObject().put("to", target).put("content", text.trim())
                sending = true
                scope.launch(Dispatchers.IO) {
                    val r = runCatching { Mesh.post("/send", body) }
                    withContext(Dispatchers.Main) {
                        sending = false
                        r.onSuccess { text = ""; if (peer.isEmpty()) peer = target }
                            .onFailure { Toast.makeText(ctx, it.message ?: "Fehlgeschlagen", Toast.LENGTH_LONG).show() }
                    }
                }
            }) { Icon(Icons.AutoMirrored.Filled.Send, "Senden", tint = Accent) }
        }
    }
}
