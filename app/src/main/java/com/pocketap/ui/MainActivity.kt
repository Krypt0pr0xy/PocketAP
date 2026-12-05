package com.pocketap.ui

import android.Manifest
import android.content.pm.PackageManager
import android.net.VpnService
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import com.pocketap.core.Homelab
import com.pocketap.security.DnsVpnService
import com.pocketap.service.HomelabService
import android.content.Intent

class MainActivity : ComponentActivity() {

    private var pendingStart = false

    private val permLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { res ->
        if (pendingStart) {
            pendingStart = false
            if (missingPermissions().isEmpty()) HomelabService.start(this)
            else Homelab.log("Berechtigung verweigert – Access Point kann nicht erstellt werden")
        }
    }

    private val vpnLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        if (r.resultCode == RESULT_OK) startService(Intent(this, DnsVpnService::class.java))
        else Homelab.log("VPN-Freigabe abgelehnt")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Homelab.init(this)
        AppTheme.load(this)
        AppTheme.systemDark = (resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK) ==
            android.content.res.Configuration.UI_MODE_NIGHT_YES
        applySystemBars()
        setContent {
            // status and navigation bar icons follow the theme's brightness
            val dark = AppTheme.isDark
            androidx.compose.runtime.LaunchedEffect(dark) { applySystemBars() }
            AppUi(
                onStart = ::requestStart,
                onStop = { HomelabService.stop(this) },
                onVpn = { on -> if (on) startVpn() else DnsVpnService.stop(this) },
                onQuit = ::quit,
            )
        }
    }

    private fun applySystemBars() {
        val style = if (AppTheme.isDark) androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
        else androidx.activity.SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
        enableEdgeToEdge(statusBarStyle = style, navigationBarStyle = style)
    }

    private fun missingPermissions(): List<String> {
        val wanted = buildList {
            if (Build.VERSION.SDK_INT >= 33) {
                add(Manifest.permission.NEARBY_WIFI_DEVICES)
                add(Manifest.permission.POST_NOTIFICATIONS)
            } else add(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        return wanted.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
    }

    private fun requestStart() {
        val missing = missingPermissions()
        if (missing.isEmpty()) HomelabService.start(this)
        else { pendingStart = true; permLauncher.launch(missing.toTypedArray()) }
    }

    private fun startVpn() {
        val i = VpnService.prepare(this)
        if (i != null) vpnLauncher.launch(i) else startService(Intent(this, DnsVpnService::class.java))
    }

    /** Fully exit: stops AP, servers and VPN, nothing remains active. */
    private fun quit() {
        stopAll()
        finishAndRemoveTask()
    }

    private fun stopAll() {
        DnsVpnService.stop(this)
        HomelabService.stop(this)
    }

    override fun onDestroy() {
        // Closing the app (back / swipe away) ends everything; rotation does not.
        if (isFinishing) stopAll()
        super.onDestroy()
    }
}
