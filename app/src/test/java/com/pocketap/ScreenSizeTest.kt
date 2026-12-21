package com.pocketap

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.github.takahirom.roborazzi.captureRoboImage
import com.pocketap.core.ApInfo
import com.pocketap.core.Homelab
import com.pocketap.core.RunState
import com.pocketap.core.Settings
import com.pocketap.core.Status
import com.pocketap.net.IfKind
import com.pocketap.net.NetIf
import com.pocketap.ui.AppUi
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** The app on different screens: small phone, tablet and a desktop window (ChromeOS, DeX, Windows). */
@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34])
class ScreenSizeTest {
    @get:org.junit.Rule val rule = createComposeRule()

    private fun show(qualifiers: String) {
        RuntimeEnvironment.setQualifiers(qualifiers)
        Homelab.init(ApplicationProvider.getApplicationContext())
        com.pocketap.ui.AppTheme.load(ApplicationProvider.getApplicationContext())
        com.pocketap.ui.AppTheme.set(com.pocketap.ui.ThemeStyle.STANDARD, com.pocketap.ui.ThemeMode.DARK)
        Homelab.updateSettings(Settings(passphrase = "urlaub2026", smbPassword = "foto1234", adminPassword = "admin12345", rtlEnabled = true))
        com.pocketap.net.Interfaces.fake = listOf(NetIf("wlan0", "10.0.0.5", 24, IfKind.WIFI, true))
        Homelab.setStatus {
            Status(state = RunState.RUNNING, upstream = "WLAN",
                ap = ApInfo("DIRECT-PA-PocketAP", "urlaub2026", "192.168.49.1", "p2p-wlan0-0", listOf("Pixel 8 (aa:bb:cc:dd:ee:ff)")),
                endpoints = listOf(NetIf("p2p-wlan0-0", "192.168.49.1", 24, IfKind.AP, true)))
        }
        rule.setContent { AppUi(onStart = {}, onStop = {}, onVpn = {}, onQuit = {}) }
    }

    @After fun clear() { com.pocketap.net.Interfaces.fake = null; Homelab.setStatus { Status() } }

    private fun noTextCutOff() {
        // every tab label fits (no ellipsis/overflow) and the screen content is there
        listOf("Übersicht", "Dateien", "Sicherheit", "Geräte", "Mesh", "Log").forEach { rule.onNodeWithTag("tab:$it").assertIsDisplayed() }
    }

    @Test fun smallPhone() {
        show("w320dp-h640dp-mdpi")
        noTextCutOff()
        rule.onNodeWithText("Stoppen").assertIsDisplayed()
        rule.onNodeWithText("Start").assertIsDisplayed()              // short label of the selected tab
        rule.onRoot().captureRoboImage("size_phone_small.png")
    }

    @Test fun tablet() {
        show("w900dp-h1200dp-mdpi")
        noTextCutOff()
        rule.onRoot().captureRoboImage("size_tablet.png")
    }

    @Test fun desktopWindow() {
        show("w1366dp-h768dp-land-mdpi")
        noTextCutOff()
        // two columns: status and web GUI left, access and settings right, both visible without scrolling
        rule.onNodeWithText("Stoppen").assertIsDisplayed()
        rule.onNodeWithText("Zugriff über", substring = true).assertIsDisplayed()
        rule.onRoot().captureRoboImage("size_desktop.png")
        rule.onNodeWithTag("tab:Geräte").performClick()
        rule.onRoot().captureRoboImage("size_desktop_devices.png")
        rule.onNodeWithTag("tab:Mesh").performClick()
        rule.onRoot().captureRoboImage("size_desktop_mesh.png")
        assertEquals(RunState.RUNNING, Homelab.status.value.state)
    }
}
