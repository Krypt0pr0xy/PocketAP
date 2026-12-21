package com.pocketap.update

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Self update for test builds published with scripts/publish-apk.sh (branch "apk" on GitHub).
 * Active only when the APK declares REQUEST_INSTALL_PACKAGES, which only builds made with
 * -PselfUpdate do (src/selfupdate/AndroidManifest.xml). Store and F-Droid builds never ask.
 */
object Updater {
    private const val VERSION_URL = "https://raw.githubusercontent.com/Krypt0pr0xy/PocketAP/apk/version.json"

    data class Release(val versionCode: Long, val buildId: Long, val versionName: String, val commit: String, val sha256: String, val url: String)

    fun enabled(ctx: Context): Boolean = runCatching {
        @Suppress("DEPRECATION")
        val info = ctx.packageManager.getPackageInfo(ctx.packageName, PackageManager.GET_PERMISSIONS)
        info.requestedPermissions?.contains(android.Manifest.permission.REQUEST_INSTALL_PACKAGES) == true
    }.getOrDefault(false)

    fun installedCode(ctx: Context): Long = runCatching {
        ctx.packageManager.getPackageInfo(ctx.packageName, 0).longVersionCode
    }.getOrDefault(0L)

    /** Publish time of this test build (seconds), 0 if unknown. Bundle.get: the value may be an Int or a String. */
    @Suppress("DEPRECATION")
    fun installedBuildId(ctx: Context): Long = runCatching {
        val ai = ctx.packageManager.getApplicationInfo(ctx.packageName, PackageManager.GET_META_DATA)
        ai.metaData?.get("pocketap.buildId")?.toString()?.toLong() ?: 0L
    }.getOrDefault(0L)

    /** Release on the server if it is newer than the installed one, else null. Throws on network errors. */
    suspend fun check(ctx: Context): Release? = withContext(Dispatchers.IO) {
        val c = URL("$VERSION_URL?t=${System.currentTimeMillis()}").openConnection() as HttpURLConnection
        c.connectTimeout = 10_000; c.readTimeout = 10_000; c.useCaches = false
        try {
            if (c.responseCode != 200) error("HTTP ${c.responseCode}")
            val j = JSONObject(c.inputStream.bufferedReader().readText())
            val r = Release(j.getLong("versionCode"), j.optLong("buildId"), j.getString("versionName"), j.optString("commit"), j.optString("sha256"), j.getString("url"))
            if (!r.url.startsWith("https://")) error("bad url")
            val code = installedCode(ctx)
            if (r.versionCode > code || (r.versionCode == code && r.buildId > installedBuildId(ctx))) r else null
        } finally { c.disconnect() }
    }

    /** Downloads the APK into the cache, checks its SHA-256, reports progress 0..1. */
    suspend fun download(ctx: Context, r: Release, progress: (Float) -> Unit): File = withContext(Dispatchers.IO) {
        val dir = File(ctx.cacheDir, "update").apply { deleteRecursively(); mkdirs() }
        val out = File(dir, "PocketAP.apk")
        var url = URL(r.url)
        var c: HttpURLConnection
        var hops = 0
        while (true) {  // GitHub redirects raw downloads to another host
            c = url.openConnection() as HttpURLConnection
            c.connectTimeout = 15_000; c.readTimeout = 30_000; c.instanceFollowRedirects = false
            val code = c.responseCode
            if (code in 300..399 && hops++ < 5) {
                val loc = c.getHeaderField("Location") ?: error("redirect without location")
                c.disconnect(); url = URL(url, loc)
                if (url.protocol != "https") error("insecure redirect")
                continue
            }
            if (code != 200) { c.disconnect(); error("HTTP $code") }
            break
        }
        val total = c.contentLengthLong
        val md = MessageDigest.getInstance("SHA-256")
        try {
            c.inputStream.use { inp ->
                out.outputStream().use { os ->
                    val buf = ByteArray(64 * 1024)
                    var done = 0L
                    while (true) {
                        val n = inp.read(buf); if (n < 0) break
                        os.write(buf, 0, n); md.update(buf, 0, n); done += n
                        if (total > 0) progress(done.toFloat() / total)
                    }
                }
            }
        } finally { c.disconnect() }
        val sha = md.digest().joinToString("") { "%02x".format(it) }
        if (r.sha256.isNotEmpty() && !sha.equals(r.sha256, ignoreCase = true)) { out.delete(); error("SHA-256") }
        out
    }

    /** Hands the APK to the system installer (asks once for "install unknown apps"). */
    fun install(ctx: Context, apk: File) {
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", apk)
        @Suppress("DEPRECATION")
        val i = Intent(Intent.ACTION_INSTALL_PACKAGE).setData(uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
        ctx.startActivity(i)
    }
}
