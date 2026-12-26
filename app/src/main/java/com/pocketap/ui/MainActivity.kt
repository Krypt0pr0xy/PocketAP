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
import android.annotation.SuppressLint
import android.net.Uri
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.viewinterop.AndroidView
import com.pocketap.files.HttpFileServer
import com.pocketap.service.WebAdmin

/**
 * The app shows the same web GUI as the browser and the Linux edition: a small web server on
 * 127.0.0.1 (only reachable from this phone) with the app's own admin session, in a WebView.
 * Android-only actions (start with permissions, DNS-filter VPN, update, quit) go through [Bridge].
 */
class MainActivity : ComponentActivity() {

    private var pendingStart = false
    private var local: HttpFileServer? = null
    private var web: WebView? = null
    private var fileCb: ValueCallback<Array<Uri>>? = null
    private var updateReq by mutableIntStateOf(0)
    private var insetsJs = ""
    @Volatile private var insetsJson = "{}"

    /** Status bar, gesture bar and cutouts in CSS px, for the page (also read by the page itself via the bridge). */
    private fun takeInsets(ins: androidx.core.view.WindowInsetsCompat) {
        val t = androidx.core.view.WindowInsetsCompat.Type.systemBars() or androidx.core.view.WindowInsetsCompat.Type.displayCutout()
        val a = ins.getInsets(t)
        val b = ins.getInsetsIgnoringVisibility(androidx.core.view.WindowInsetsCompat.Type.navigationBars())
        val g = ins.getInsets(androidx.core.view.WindowInsetsCompat.Type.mandatorySystemGestures())
        val d = resources.displayMetrics.density
        val bottom = maxOf(a.bottom, b.bottom, g.bottom) / d
        insetsJson = "{\"t\":${a.top / d},\"b\":$bottom,\"l\":${a.left / d},\"r\":${a.right / d}}"
        insetsJs = "(function(s){s.setProperty('--sat','${a.top / d}px');s.setProperty('--sab','${bottom}px');" +
            "s.setProperty('--sal','${a.left / d}px');s.setProperty('--sar','${a.right / d}px')})(document.documentElement.style)"
    }

    private val pickFiles = registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
        fileCb?.onReceiveValue(uris.toTypedArray()); fileCb = null
    }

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
        val url = startLocalServer()
        setContent {
            val dark = AppTheme.isDark
            androidx.compose.runtime.LaunchedEffect(dark) { applySystemBars() }
            Box(Modifier.fillMaxSize().background(Color(0xFF0F1419))) {
                AndroidView(factory = { makeWebView(url) }, modifier = Modifier.fillMaxSize())
                key(updateReq) { UpdateCheck(auto = true) }
            }
        }
    }

    /** Loopback web server with the web GUI and the admin API; returns the URL with the app session set. */
    private fun startLocalServer(): String {
        val srv = HttpFileServer(Homelab.shareDir(this), Homelab::log).apply {
            assets = { name -> runCatching { this@MainActivity.assets.open("webui/$name").use { it.readBytes() } }.getOrNull() }
            version = runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull() ?: ""
            theme = getSharedPreferences("pocketap", MODE_PRIVATE).let {
                (it.getString("themeStyle", null) ?: "STANDARD") to (it.getString("themeMode", null) ?: "DARK") }
            backend = WebAdmin(this@MainActivity, onStop = { HomelabService.stop(this@MainActivity) },
                onStart = { runOnUiThread { requestStart() } })
            clientFilter = { it == "127.0.0.1" || it == "::1" }
            start(0, "127.0.0.1")
        }
        local = srv
        val base = "http://127.0.0.1:${srv.port}/"
        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setCookie(base, "pa=${HttpFileServer.appSession()}; Path=/")
            flush()
        }
        return base
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun makeWebView(url: String) = WebView(this).apply {
        // full size from the start: with the default "wrap content" the page gets a wrong height for vh units
        layoutParams = android.view.ViewGroup.LayoutParams(android.view.ViewGroup.LayoutParams.MATCH_PARENT, android.view.ViewGroup.LayoutParams.MATCH_PARENT)
        setBackgroundColor(android.graphics.Color.parseColor("#0f1419"))
        settings.javaScriptEnabled = true
        settings.domStorageEnabled = true
        settings.allowFileAccess = false
        webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView, url: String?) {
                view.post {
                    androidx.core.view.ViewCompat.getRootWindowInsets(view)?.let { takeInsets(it) }
                    view.evaluateJavascript(insetsJs, null)
                }
            }
            override fun shouldOverrideUrlLoading(view: WebView, req: android.webkit.WebResourceRequest): Boolean {
                if (req.url.host == "127.0.0.1") return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, req.url)) }  // external links in the browser
                return true
            }
        }
        webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(v: WebView, cb: ValueCallback<Array<Uri>>, p: FileChooserParams): Boolean {
                fileCb?.onReceiveValue(null); fileCb = cb
                runCatching { pickFiles.launch(arrayOf("*/*")) }.onFailure { fileCb = null; cb.onReceiveValue(null) }
                return true
            }
        }
        setDownloadListener { dl, _, disp, mime, _ ->
            runCatching {
                val dm = getSystemService(DOWNLOAD_SERVICE) as android.app.DownloadManager
                val name = android.webkit.URLUtil.guessFileName(dl, disp, mime)
                dm.enqueue(android.app.DownloadManager.Request(Uri.parse(dl))
                    .addRequestHeader("Cookie", CookieManager.getInstance().getCookie(dl) ?: "")
                    .setNotificationVisibility(android.app.DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                    .setDestinationInExternalPublicDir(android.os.Environment.DIRECTORY_DOWNLOADS, name))
                Homelab.log("Download: $name")
            }
        }
        addJavascriptInterface(Bridge(), "PocketAndroid")
        // The page draws edge to edge; status bar, gesture bar and cutouts go to it as CSS variables
        // (--sat/--sab/--sal/--sar), so the top bar and the bottom navigation stay fully visible.
        androidx.core.view.ViewCompat.setOnApplyWindowInsetsListener(this) { v, ins ->
            takeInsets(ins)
            (v as WebView).evaluateJavascript(insetsJs, null)
            ins
        }
        loadUrl(url)
        web = this
    }

    /** Called from the web GUI (only the app's own page is loaded in this WebView). */
    inner class Bridge {
        @JavascriptInterface fun vpn(on: Boolean) = runOnUiThread { if (on) startVpn() else DnsVpnService.stop(this@MainActivity) }
        @JavascriptInterface fun checkUpdate() = runOnUiThread { updateReq++ }
        @JavascriptInterface fun insets(): String = insetsJson
        @JavascriptInterface fun quit() = runOnUiThread { this@MainActivity.quit() }
        @JavascriptInterface fun tetherSettings() = runOnUiThread {
            runCatching { startActivity(Intent().setClassName("com.android.settings", "com.android.settings.TetherSettings")) }
                .onFailure { runCatching { startActivity(Intent(android.provider.Settings.ACTION_WIRELESS_SETTINGS)) } }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        val w = web
        if (w != null && w.canGoBack()) w.goBack() else @Suppress("DEPRECATION") super.onBackPressed()
    }

    private fun applySystemBars() {
        val style = if (AppTheme.isDark) androidx.activity.SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
        else androidx.activity.SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
        enableEdgeToEdge(statusBarStyle = style, navigationBarStyle = style)
        if (Build.VERSION.SDK_INT >= 29) window.isNavigationBarContrastEnforced = false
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
        local?.stop(); local = null
        web?.destroy(); web = null
        if (isFinishing) stopAll()
        super.onDestroy()
    }
}
