package com.pocketap

import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import com.pocketap.core.ApInfo
import com.pocketap.core.Homelab
import com.pocketap.core.RtlInfo
import com.pocketap.core.RunState
import com.pocketap.core.Settings
import com.pocketap.core.Status
import com.pocketap.net.ConnRecord
import com.pocketap.net.IfKind
import com.pocketap.net.Interfaces
import com.pocketap.net.NetIf
import com.pocketap.net.ScanHost
import com.pocketap.ui.AppTheme
import com.pocketap.ui.AppUi
import com.pocketap.ui.ThemeMode
import com.pocketap.ui.ThemeStyle
import org.junit.After
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/**
 * Screenshots for the GitHub page (docs/). Demo data only, no real addresses.
 * scripts/make-docs.py turns them into docs/screens.png and docs/themes.png.
 */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w360dp-h740dp-xhdpi")
class DocsTest {
    @get:Rule val rule = createComposeRule()

    private val eps = listOf(
        NetIf("p2p-wlan0-0", "192.168.49.1", 24, IfKind.AP, true),
        NetIf("p2p-wlan0-0", "fe80::1%p2p-wlan0-0", 64, IfKind.AP, true),
        NetIf("rndis0", "192.168.42.129", 24, IfKind.USB_TETHER, true),
    )

    @Before fun setUp() {
        val ctx = ApplicationProvider.getApplicationContext<android.content.Context>()
        Homelab.init(ctx)
        AppTheme.load(ctx)
        AppTheme.set(ThemeStyle.STANDARD, ThemeMode.DARK)
        Interfaces.fake = eps + listOf(NetIf("wlan0", "10.0.0.5", 24, IfKind.WIFI, true))
        Homelab.updateSettings(Settings(passphrase = "urlaub2026", smbPassword = "foto1234", rtlEnabled = true))
        Homelab.setStatus {
            Status(
                state = RunState.RUNNING, upstream = "WLAN", smbSessions = 1,
                ap = ApInfo("DIRECT-PA-PocketAP", "urlaub2026", "192.168.49.1", "p2p-wlan0-0", listOf("Pixel 8", "MacBook Air", "iPhone 15")),
                endpoints = eps,
                rtl = RtlInfo(stick = "R820T", client = "192.168.49.23", bytesPerSec = 4_096_000),
            )
        }
        val dir = Homelab.shareDir(ctx)
        dir.listFiles()?.forEach { it.deleteRecursively() }
        File(dir, "Ferien").mkdir()
        File(dir, "Dokumente").mkdir()
        File(dir, "strand_2026.jpg").writeBytes(ByteArray(3_400_000))
        File(dir, "berg_panorama.jpg").writeBytes(ByteArray(5_100_000))
        File(dir, "reiseplan.pdf").writeBytes(ByteArray(240_000))
        File(dir, "video_see.mp4").writeBytes(ByteArray(48_000_000))
        Homelab.monitor.clear()
        Homelab.setScan(listOf(
            ScanHost("192.168.49.23", "pixel-8", null, listOf(), 3),
            ScanHost("192.168.49.57", "macbook-air", null, listOf(22, 445, 7000), 5),
            ScanHost("192.168.49.88", "iphone", null, listOf(62078, 7000), 4),
        ))
        val now = System.currentTimeMillis()
        Homelab.monitor.record(ConnRecord(now, "192.168.49.57", "ads.doubleclick.net", 443, "CONNECT", true))
        Homelab.monitor.record(ConnRecord(now, "192.168.49.57", "www.srf.ch", 443, "CONNECT", false))
        Homelab.monitor.record(ConnRecord(now, "192.168.49.88", "tracker.example", 443, "CONNECT", true))
        Homelab.monitor.addBytes("192.168.49.57", 120_000, 18_000_000)
        Homelab.monitor.addBytes("192.168.49.88", 40_000, 3_200_000)
        rule.setContent { AppUi(onStart = {}, onStop = {}, onVpn = {}, onQuit = {}) }
    }

    @After fun tearDown() { Interfaces.fake = null }

    private fun shot(name: String) = rule.onRoot().captureRoboImage("docs/$name.png")

    @Test fun screens() {
        shot("s1_overview")
        rule.onNodeWithText("Auf dem anderen Gerät", substring = true).performScrollTo()
        shot("s2_access_rtl")
        rule.onNodeWithText("Dateien").performClick()
        rule.waitUntil(3000) { rule.onAllNodes(hasText("strand_2026.jpg")).fetchSemanticsNodes().isNotEmpty() }
        shot("s3_files")
        rule.onNodeWithText("Sicherheit").performClick()
        shot("s4_security")
        rule.onNodeWithText("Geräte").performClick()
        Homelab.tick.value = System.nanoTime()
        rule.onNode(androidx.compose.ui.test.hasScrollAction()).performScrollToNode(hasText("Traffic pro Gerät"))
        shot("s5_devices")
    }

    @Test fun themes() {
        for (mode in listOf(ThemeMode.LIGHT, ThemeMode.DARK)) for (style in ThemeStyle.entries) {
            AppTheme.set(style, mode)
            rule.waitForIdle()
            shot("t_${mode.name.lowercase()}_${style.ordinal}_${style.name.lowercase()}")
        }
    }
}
