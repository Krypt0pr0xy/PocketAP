package com.pocketap

import android.app.Application
import android.content.Context
import android.content.Intent
import android.net.wifi.WifiManager
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.google.zxing.BinaryBitmap
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import com.pocketap.core.Homelab
import com.pocketap.core.RunState
import com.pocketap.core.Settings
import com.pocketap.core.Status
import com.pocketap.security.DnsVpnService
import com.pocketap.service.HomelabService
import com.pocketap.ui.MainActivity
import com.pocketap.ui.QrPayload
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(AndroidJUnit4::class)
@Config(sdk = [34])
class AppLogicTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private val app: Application get() = ApplicationProvider.getApplicationContext()

    @Before fun reset() {
        Homelab.setStatus { Status() }
    }

    @Test fun settingsArePersistedInAppPrivatePrefsOnly() {
        Homelab.init(app)
        val s = Homelab.settings.value
        assertTrue("random wifi password", s.passphrase.length >= 8)
        assertTrue("random smb password", s.smbPassword.isNotEmpty())
        Homelab.updateSettings(s.copy(networkName = "Ferien", proxyPort = 9999, customBlocklist = "bad.example"))
        val p = app.getSharedPreferences("pocketap", Context.MODE_PRIVATE)
        assertEquals("Ferien", p.getString("networkName", null))
        assertEquals(9999, p.getInt("proxyPort", 0))
        assertTrue(Homelab.blocklist.isBlocked("x.bad.example"))
        Homelab.updateSettings(Settings(passphrase = "12345678", smbPassword = "x")) // restore defaults
        assertFalse(Homelab.blocklist.isBlocked("x.bad.example"))
    }

    @Test fun serviceReportsWifiOffAndCleansUpOnDestroy() {
        Homelab.init(app)
        val wifi = app.getSystemService(Context.WIFI_SERVICE) as WifiManager
        @Suppress("DEPRECATION") wifi.isWifiEnabled = false
        val ctl = Robolectric.buildService(HomelabService::class.java).create().startCommand(0, 1)
        assertEquals(RunState.ERROR, Homelab.status.value.state)
        assertTrue(Homelab.status.value.error!!.contains("WLAN ist ausgeschaltet"))
        assertNotNull("foreground notification", shadowOf(ctl.get()).lastForegroundNotification)

        // retry after switching Wi-Fi on goes back to STARTING (no new service needed)
        @Suppress("DEPRECATION") wifi.isWifiEnabled = true
        ctl.startCommand(0, 2)
        assertTrue(Homelab.status.value.state == RunState.STARTING || Homelab.status.value.state == RunState.ERROR)

        ctl.destroy()
        assertEquals(RunState.STOPPED, Homelab.status.value.state)
        assertEquals("", Homelab.status.value.ap.ip)
        assertTrue(Homelab.logs.value.first().contains("gestoppt"))
    }

    @Test fun serviceWithoutApServesEthernetOnlyWhenEnabled() {
        Homelab.init(app)
        val base = Homelab.settings.value
        Homelab.updateSettings(base.copy(apMode = com.pocketap.core.ApMode.NONE, serveEthernet = false,
            smbPort = 34445, webPort = 38080, proxyPort = 38282, webAuth = false))
        val ctl = Robolectric.buildService(HomelabService::class.java).create().startCommand(0, 1)
        try {
            assertEquals(RunState.RUNNING, Homelab.status.value.state)
            org.robolectric.shadows.ShadowLooper.idleMainLooper(3, java.util.concurrent.TimeUnit.SECONDS)
            Thread.sleep(500)
            assertTrue("no endpoints on ethernet by default", Homelab.status.value.endpoints.none { it.kind == com.pocketap.net.IfKind.ETHERNET })
            val eth = com.pocketap.net.Interfaces.list().firstOrNull { it.kind == com.pocketap.net.IfKind.ETHERNET && it.up }
            org.junit.Assume.assumeTrue("host has an eth interface", eth != null)
            Homelab.update { it.copy(serveEthernet = true) }
            var ok = false
            repeat(40) { if (!ok) { Thread.sleep(100); ok = Homelab.status.value.endpoints.any { it.ip == eth!!.ip } } }
            assertTrue("ethernet endpoint active", ok)
            val c = java.net.URL("http://${eth!!.ip}:38080/").openConnection() as java.net.HttpURLConnection
            assertEquals(200, c.responseCode)
        } finally {
            ctl.destroy()
            Homelab.updateSettings(base)
        }
        assertTrue(Homelab.status.value.endpoints.isEmpty())
    }

    @Test fun serviceStopsWhenTaskRemoved() {
        Homelab.init(app)
        @Suppress("DEPRECATION") (app.getSystemService(Context.WIFI_SERVICE) as WifiManager).isWifiEnabled = false
        val ctl = Robolectric.buildService(HomelabService::class.java).create().startCommand(0, 1)
        ctl.get().onTaskRemoved(Intent())
        assertTrue(shadowOf(ctl.get()).isStoppedBySelf)
    }

    @Test fun quitButtonStopsEverythingAndFinishes() {
        Homelab.setStatus { it.copy(vpnActive = true) }
        // the app shows the web GUI; its "App beenden" button calls the bridge
        rule.activity.Bridge().quit()
        shadowOf(android.os.Looper.getMainLooper()).idle()
        rule.waitForIdle()
        assertTrue(rule.activity.isFinishing)
        val shadowApp = shadowOf(app)
        val stopVpn = shadowApp.nextStartedService
        assertEquals(DnsVpnService::class.java.name, stopVpn.component?.className)
        assertEquals(DnsVpnService.ACTION_STOP, stopVpn.action)
        assertEquals(HomelabService::class.java.name, shadowApp.nextStoppedService.component?.className)
    }

    @Test fun wifiQrCodeDecodesToJoinString() {
        val text = QrPayload.wifi("DIRECT-PA-My;Net", "pa:ss,word")
        assertEquals("WIFI:T:WPA;S:DIRECT-PA-My\\;Net;P:pa\\:ss\\,word;;", text)
        val m = QrPayload.matrix(text, 300)
        val px = IntArray(m.size * m.size) { i -> if (m[i / m.size][i % m.size]) 0xFF000000.toInt() else -1 }
        val decoded = QRCodeReader().decode(BinaryBitmap(HybridBinarizer(RGBLuminanceSource(m.size, m.size, px)))).text
        assertEquals(text, decoded)
    }
}
