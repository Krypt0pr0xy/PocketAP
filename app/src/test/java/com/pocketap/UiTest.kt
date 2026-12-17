package com.pocketap

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import com.pocketap.core.ApInfo
import com.pocketap.core.ApMode
import com.pocketap.core.Homelab
import com.pocketap.core.RunState
import com.pocketap.core.Settings
import com.pocketap.core.Status
import com.pocketap.net.ConnRecord
import com.pocketap.net.ScanHost
import com.pocketap.net.IfKind
import com.pocketap.net.NetIf
import com.pocketap.ui.AppUi
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w411dp-h1500dp-xhdpi")
class UiTest {
    @get:Rule val rule = createComposeRule()

    private var started = 0
    private var stopped = 0
    private var quit = 0
    private val vpnCalls = mutableListOf<Boolean>()

    @Before fun reset() {
        Homelab.init(ApplicationProvider.getApplicationContext())
        com.pocketap.ui.AppTheme.load(ApplicationProvider.getApplicationContext())
        com.pocketap.ui.AppTheme.set(com.pocketap.ui.ThemeStyle.STANDARD, com.pocketap.ui.ThemeMode.DARK)
        Homelab.updateSettings(Settings(passphrase = "urlaub2026", smbPassword = "foto1234", rtlEnabled = true))
        Homelab.setStatus { Status() }
        Homelab.setScan(emptyList())
        Homelab.monitor.clear()
        // never the build machine's real interfaces in screenshots
        com.pocketap.net.Interfaces.fake = listOf(NetIf("wlan0", "10.0.0.5", 24, IfKind.WIFI, true),
            NetIf("rndis0", "192.168.42.129", 24, IfKind.USB_TETHER, true))
        Homelab.shareDir(ApplicationProvider.getApplicationContext()).listFiles()?.forEach { it.deleteRecursively() }
        rule.setContent {
            AppUi(onStart = { started++ }, onStop = { stopped++ }, onVpn = { vpnCalls += it }, onQuit = { quit++ })
        }
    }

    @org.junit.After fun clearFake() { com.pocketap.net.Interfaces.fake = null }

    private fun shot(name: String) = rule.onRoot().captureRoboImage("$name.png")

    private fun running() = Homelab.setStatus {
        it.copy(
            state = RunState.RUNNING, upstream = "WLAN", smbSessions = 1,
            ap = ApInfo("DIRECT-PA-PocketAP", "urlaub2026", "192.168.49.1", "p2p-wlan0-0", listOf("Pixel 8 (aa:bb:cc:dd:ee:ff)")),
            endpoints = listOf(NetIf("p2p-wlan0-0", "192.168.49.1", 24, IfKind.AP, true), NetIf("p2p-wlan0-0", "fe80::1%p2p-wlan0-0", 64, IfKind.AP, true)),
            rtl = com.pocketap.core.RtlInfo(stick = "R820T", client = "192.168.49.23", bytesPerSec = 4_096_000),
        )
    }

    // ------------------------------------------------------------ Einstellungen / Themes
    @Test fun settingsSwitchTheme() {
        rule.onNodeWithContentDescription("Einstellungen").performClick()
        rule.onNodeWithText("Magazin").performClick()
        rule.onNodeWithText("Hell").performClick()
        assertEquals(com.pocketap.ui.ThemeStyle.MAGAZIN, com.pocketap.ui.AppTheme.style)
        assertEquals(com.pocketap.ui.ThemeMode.LIGHT, com.pocketap.ui.AppTheme.mode)
        rule.onNodeWithText("Schliessen").performClick()
        shot("00_theme_magazin_light")
        rule.onNodeWithContentDescription("Einstellungen").performClick()
        rule.onNodeWithText("Terminal").performClick()
        rule.onNodeWithText("Dunkel").performClick()
        rule.onNodeWithText("Schliessen").performClick()
        shot("00_theme_terminal_dark")
    }

    // ------------------------------------------------------------ Übersicht
    @Test fun overviewStoppedShowsStartAndSettings() {
        rule.onNodeWithText("Gestoppt").assertIsDisplayed()
        rule.onNodeWithText("Access Point starten").performClick()
        assertEquals(1, started)
        rule.onNodeWithText("Access-Point-Einstellungen").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Dienste").performScrollTo().assertIsDisplayed()
        shot("01_overview_stopped")
    }

    @Test fun overviewModeAndSettingsEditing() {
        rule.onNodeWithText("Local-Only").performScrollTo().performClick()
        assertEquals(ApMode.LOCAL_ONLY, Homelab.settings.value.apMode)
        rule.onNodeWithText("Wi-Fi Direct (empfohlen)").performClick()
        assertEquals(ApMode.WIFI_DIRECT, Homelab.settings.value.apMode)

        // own name and password, saved only with "Übernehmen" and only if valid
        rule.onNodeWithTag("ssid").performScrollTo().performTextClearance()
        rule.onNodeWithTag("ssid").performTextInput("Ferienhaus")
        rule.onNodeWithText("DIRECT-PA-Ferienhaus", substring = true).assertExists()
        rule.onNodeWithTag("pass").performScrollTo().performTextClearance()
        rule.onNodeWithTag("pass").performTextInput("kurz")
        rule.onNodeWithText("Übernehmen").performScrollTo().assertIsNotEnabled()
        assertEquals("urlaub2026", Homelab.settings.value.passphrase)
        rule.onNodeWithTag("pass").performTextInput("genug")
        rule.onNodeWithText("Übernehmen").performScrollTo().assertIsEnabled().performClick()
        assertEquals("kurzgenug", Homelab.settings.value.passphrase)
        assertEquals("Ferienhaus", Homelab.settings.value.networkName)
        assertEquals("DIRECT-Ab-Garten", com.pocketap.net.HotspotController.p2pName("DIRECT-Ab-Garten"))

        // invalid port ignored, valid accepted
        rule.onNodeWithText("4445").performScrollTo().performTextClearance()
        rule.onNodeWithText("SMB-Port").performTextInput("80")
        assertEquals(4445, Homelab.settings.value.smbPort)
        rule.onNodeWithText("80").performTextInput("80")
        assertEquals("port taken by web server", 4445, Homelab.settings.value.smbPort)
        rule.onNodeWithText("SMB-Port", substring = true).performTextClearance()
        rule.onNodeWithText("SMB-Port", substring = true).performTextInput("8088")
        assertEquals(8088, Homelab.settings.value.smbPort)

        toggleFor("Nur lesen").performScrollTo().assertIsOff().performClick()
        assertTrue(Homelab.settings.value.readOnly)
        shot("02_overview_settings")
    }

    private fun toggleFor(label: String) = rule.onNodeWithTag("switch:$label")

    @Test fun overviewRunningShowsJoinInfoAndQr() {
        running()
        rule.onNodeWithText("Aktiv").assertIsDisplayed()
        rule.onNodeWithText("DIRECT-PA-PocketAP").assertIsDisplayed()
        rule.onAllNodesWithText("urlaub2026")[0].assertIsDisplayed()
        rule.onNodeWithTag("qr_wifi").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Im Browser öffnen").performScrollTo().assertIsDisplayed()
        rule.onAllNodesWithText("http://192.168.49.1:8080")[0].performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("smb://192.168.49.1:4445/share").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("192.168.49.1:8282").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("http://192.168.49.1:8080/proxy.pac").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Access-Point-Einstellungen").assertExists()  // name/password changeable while running
        rule.onNodeWithText("Dienste").assertDoesNotExist()
        shot("03_overview_running")
        rule.onNodeWithText("Stoppen").performScrollTo().performClick()
        assertEquals(1, stopped)
    }

    @Test fun overviewUsbTetherAndNoApMode() {
        rule.onNodeWithText("Ohne AP").performScrollTo().performClick()
        assertEquals(ApMode.NONE, Homelab.settings.value.apMode)
        rule.onNodeWithText("Kein WLAN-AP", substring = true).assertIsDisplayed()
        rule.onNodeWithTag("ssid").assertDoesNotExist()
        toggleFor("Über USB-Tethering anbieten").performScrollTo().assertIsOn()
        toggleFor("Über Ethernet / USB-Netzwerkkarte anbieten").performScrollTo().assertIsOff().performClick()
        assertTrue(Homelab.settings.value.serveEthernet)

        Homelab.setStatus { it.copy(state = RunState.RUNNING) }
        rule.onNodeWithText("Warte auf Netzwerk").assertIsDisplayed()
        Homelab.setStatus {
            it.copy(endpoints = listOf(
                NetIf("rndis0", "192.168.42.129", 24, IfKind.USB_TETHER, true),
                NetIf("eth0", "192.168.1.50", 24, IfKind.ETHERNET, true),
            ))
        }
        rule.onNodeWithText("Zugriff über USB-Tethering · 192.168.42.129").assertIsDisplayed()
        rule.onNodeWithText("smb://192.168.42.129:4445/share").assertIsDisplayed()
        rule.onNodeWithText("Internet hat der PC über USB-Tethering bereits", substring = true).assertIsDisplayed()
        rule.onNodeWithText("Zugriff über Ethernet / USB-Netzwerkkarte · 192.168.1.50").performScrollTo().assertIsDisplayed()
        rule.onAllNodesWithText("http://192.168.1.50:8080")[0].performScrollTo().assertIsDisplayed()
        shot("04b_overview_usb_ethernet")
    }

    @Test fun overviewErrorAllowsRetry() {
        Homelab.setStatus { it.copy(state = RunState.ERROR, error = "WLAN ist ausgeschaltet.") }
        rule.onNodeWithText("Fehler").assertIsDisplayed()
        rule.onNodeWithText("WLAN ist ausgeschaltet.").assertIsDisplayed()
        rule.onNodeWithText("Access Point starten").performClick()
        assertEquals(1, started)
        shot("04_overview_error")
    }

    @Test fun quitButton() {
        rule.onNodeWithContentDescription("Beenden").performClick()
        assertEquals(1, quit)
    }

    // ------------------------------------------------------------ Dateien
    @Test fun filesListNavigateDelete() {
        val dir = Homelab.shareDir(ApplicationProvider.getApplicationContext())
        File(dir, "strand.jpg").writeBytes(ByteArray(2048))
        File(dir, "Ferien").mkdir()
        File(dir, "Ferien/berg.jpg").writeBytes(ByteArray(10))
        rule.onNodeWithText("Dateien").performClick()
        rule.waitUntil(3000) { rule.onAllNodes(hasText("strand.jpg")).fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("2 KB", substring = true).assertIsDisplayed()
        shot("05_files")

        rule.onNodeWithText("Ferien").performClick()
        rule.waitUntil(3000) { rule.onAllNodes(hasText("berg.jpg")).fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("⬆ Zurück").performClick()
        rule.waitUntil(3000) { rule.onAllNodes(hasText("strand.jpg")).fetchSemanticsNodes().isNotEmpty() }

        rule.onAllNodes(androidx.compose.ui.test.hasContentDescription("Löschen"))[1].performClick() // sorted: Ferien, strand.jpg
        rule.onNodeWithText("Abbrechen").performClick()
        assertTrue(File(dir, "strand.jpg").exists())
        rule.onAllNodes(androidx.compose.ui.test.hasContentDescription("Löschen"))[1].performClick()
        rule.onNodeWithText("„strand.jpg“ löschen?").assertIsDisplayed()
        rule.onAllNodes(androidx.compose.ui.test.isRoot()).onLast().captureRoboImage("05b_files_delete_dialog.png")
        rule.onNode(hasText("Löschen") and androidx.compose.ui.test.hasClickAction()).performClick()
        rule.waitUntil(3000) { rule.onAllNodes(hasText("strand.jpg")).fetchSemanticsNodes().isEmpty() }
        assertFalse(File(dir, "strand.jpg").exists())
    }

    @Test fun filesEmptyState() {
        rule.onNodeWithText("Dateien").performClick()
        rule.onNodeWithText("Noch keine Dateien", substring = true).assertIsDisplayed()
        rule.onNodeWithText("＋ Importieren").assertIsDisplayed()
    }

    // ------------------------------------------------------------ Sicherheit
    @Test fun securityBlockingListAndVpn() {
        rule.onNodeWithText("Sicherheit").performClick()
        rule.onNodeWithText("Werbe- & Tracker-Blocking").assertIsDisplayed()
        toggleFor("Domain-Blocking aktiv").assertIsOn().performClick()
        assertFalse(Homelab.settings.value.blocking)
        toggleFor("Domain-Blocking aktiv").performClick()
        assertTrue(Homelab.settings.value.blocking)

        rule.onNodeWithText("Eigene Sperrliste", substring = true).performTextInput("evil.example\n0.0.0.0 tracker.test")
        rule.onNodeWithText("Liste übernehmen").performClick()
        assertTrue(Homelab.blocklist.isBlocked("sub.evil.example"))
        assertTrue(Homelab.blocklist.isBlocked("tracker.test"))

        toggleFor("DNS-Filter-VPN").performScrollTo().assertIsOff().performClick()
        assertEquals(listOf(true), vpnCalls)
        Homelab.setStatus { it.copy(vpnActive = true) }
        toggleFor("DNS-Filter-VPN").assertIsOn().performClick()
        assertEquals(listOf(true, false), vpnCalls)

        rule.onNodeWithText("Upstream-SOCKS5", substring = true).performScrollTo().performTextInput("127.0.0.1:9050")
        rule.onNodeWithText("Übernehmen").performScrollTo().performClick()
        assertEquals("127.0.0.1:9050", Homelab.settings.value.upstreamSocks)
        shot("06_security")
    }

    // ------------------------------------------------------------ Geräte
    @Test fun devicesShowsClientsScanAndTraffic() {
        rule.onNodeWithText("Geräte").performClick()
        rule.onNodeWithText("Schnittstellen & USB").assertIsDisplayed()
        rule.onNodeWithText("USB-Tethering in Android öffnen").assertIsDisplayed()
        rule.onNodeWithText("Erst PocketAP starten.").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Netz scannen").assertExists()
        running()
        Homelab.setScan(listOf(ScanHost("192.168.49.23", "iphone", null, listOf(62078, 7000), 4)))
        Homelab.monitor.record(ConnRecord(System.currentTimeMillis(), "192.168.49.23", "example.com", 443, "CONNECT", false))
        Homelab.monitor.addBytes("192.168.49.23", 5000, 2_000_000)
        Homelab.tick.value = System.nanoTime()
        rule.onNodeWithText("Pixel 8", substring = true).performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("192.168.49.23 · iphone", substring = true).performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("62078 iPhone-Sync, 7000 AirPlay").performScrollTo().assertIsDisplayed()
        shot("07_devices")
        rule.onNodeWithText("Top: example.com (1)").performScrollTo().assertIsDisplayed()
        rule.onNodeWithText("Zurücksetzen").performScrollTo().performClick()
        Homelab.tick.value = System.nanoTime()
        rule.onNodeWithText("Noch kein Verkehr.").performScrollTo().assertIsDisplayed()
    }

    // ------------------------------------------------------------ Log
    @Test fun logShowsConnectionsAndEvents() {
        Homelab.monitor.record(ConnRecord(System.currentTimeMillis(), "192.168.49.5", "ads.doubleclick.net", 443, "CONNECT", true))
        Homelab.log("Test-Ereignis 42")
        rule.onNodeWithText("Log").performClick()
        rule.onNodeWithText("ads.doubleclick.net", substring = true).assertIsDisplayed()
        shot("08_log_connections")
        rule.onNodeWithText("Ereignisse").performClick()
        rule.onNodeWithText("Test-Ereignis 42", substring = true).assertIsDisplayed()
        shot("09_log_events")
    }

    @Test fun meshTabShowsNodeAndChat() {
        com.pocketap.ui.MeshPreview.status = org.json.JSONObject("""{"running":true,"address":"412f99b73340bb48444054b1e9826377",
            "transport":true,"propagation":false,"paths":3,"peers":1,
            "interfaces":[{"name":"PocketAP TCP","type":"TCPServerInterface","online":true,"rx":1024,"tx":2048,"clients":1}]}""")
        com.pocketap.ui.MeshPreview.conversations = org.json.JSONArray("""[{"peer":"ab12ab12ab12ab12ab12ab12ab12ab12","name":"Hütte","last":"Grüezi","time":1,"count":1,"unread":1}]""")
        com.pocketap.ui.MeshPreview.peers = org.json.JSONArray("""[{"hash":"ab12ab12ab12ab12ab12ab12ab12ab12","name":"Hütte","heard":1}]""")
        try {
            Homelab.updateSettings(Homelab.settings.value.copy(rnsEnabled = true))
            Homelab.setStatus { it.copy(state = RunState.RUNNING) }
            rule.onNodeWithText("Mesh").performClick()
            rule.onNodeWithText("412f99b73340bb48444054b1e9826377").assertIsDisplayed()
            rule.onNodeWithText("PocketAP TCP").assertIsDisplayed()
            rule.onNodeWithText("1 neu").assertIsDisplayed()
            shot("09_mesh")
            rule.onNodeWithText("Neue Nachricht").performClick()
            rule.onNodeWithText("LXMF-Adresse des Empfängers (32 Hex-Zeichen)").assertIsDisplayed()
        } finally {
            com.pocketap.ui.MeshPreview.status = null
            com.pocketap.ui.MeshPreview.conversations = null
            com.pocketap.ui.MeshPreview.peers = null
        }
    }
}
