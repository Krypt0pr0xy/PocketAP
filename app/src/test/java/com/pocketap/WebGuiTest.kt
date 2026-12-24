package com.pocketap

import com.pocketap.files.HttpFileServer
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.nio.file.Files

/** Web GUI (shared with the Linux edition) + JSON API of the app's web server. Robolectric for real org.json. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class WebGuiTest {
    private val webui = listOf(File("../webui"), File("webui")).first { File(it, "index.html").exists() }

    private class Resp(val code: Int, val body: String, val cookie: String?)

    private fun call(base: String, method: String, path: String, body: ByteArray? = null, cookie: String? = null, header: Boolean = true): Resp {
        val c = URL(base + path).openConnection() as HttpURLConnection
        c.requestMethod = method
        if (header) c.setRequestProperty("X-PocketAP", "1")
        cookie?.let { c.setRequestProperty("Cookie", it) }
        if (body != null) { c.doOutput = true; c.outputStream.use { it.write(body) } }
        val code = c.responseCode
        val text = (if (code < 400) c.inputStream else c.errorStream)?.use { String(it.readBytes()) } ?: ""
        return Resp(code, text, c.getHeaderField("Set-Cookie")?.substringBefore(';'))
    }

    @Test fun guiLoginFilesAndProtection() {
        val root = Files.createTempDirectory("gui").toFile().apply { File(this, "Ferien").mkdirs(); File(this, "a.txt").writeText("hallo") }
        val outside = File(root.parentFile, "geheim-${System.nanoTime()}.txt").apply { writeText("x") }
        val srv = HttpFileServer(root).apply {
            credentials = "pocket" to "foto1234"; version = "0.4.0"
            assets = { n -> File(webui, n).takeIf { it.isFile }?.readBytes() }
            start(0, "127.0.0.1")
        }
        val b = "http://127.0.0.1:${srv.port}"
        try {
            assertTrue(call(b, "GET", "/").body.contains("<!DOCTYPE html>"))
            assertTrue(call(b, "GET", "/app.js").body.contains("loginView"))
            assertTrue(call(b, "GET", "/../../etc/passwd").body.contains("<!DOCTYPE html>"))
            val info = JSONObject(call(b, "GET", "/api/info").body)
            assertEquals("android", info.getString("platform")); assertEquals("pocket", info.getString("defaultUser"))
            assertTrue(JSONObject(call(b, "GET", "/api/me").body).isNull("role"))
            assertEquals(401, call(b, "GET", "/api/files").code)
            assertEquals(401, call(b, "POST", "/api/login", """{"user":"pocket","password":"falsch"}""".toByteArray()).code)
            assertEquals(403, call(b, "POST", "/api/login", """{"user":"pocket","password":"foto1234"}""".toByteArray(), header = false).code)
            val login = call(b, "POST", "/api/login", """{"user":"pocket","password":"foto1234"}""".toByteArray())
            assertEquals(200, login.code)
            val ck = login.cookie!!
            assertEquals("files", JSONObject(call(b, "GET", "/api/me", cookie = ck).body).getString("role"))
            val list = JSONObject(call(b, "GET", "/api/files", cookie = ck).body).getJSONArray("files")
            assertEquals(listOf("Ferien", "a.txt"), (0 until list.length()).map { list.getJSONObject(it).getString("name") })
            assertEquals(200, call(b, "PUT", "/api/file?path=Ferien/bild%20eins.jpg", ByteArray(5000) { 1 }, ck).code)
            assertEquals(5000L, File(root, "Ferien/bild eins.jpg").length())
            val sub = JSONObject(call(b, "GET", "/api/files?path=Ferien", cookie = ck).body)
            assertEquals("Ferien", sub.getString("path"))
            assertEquals(5000, call(b, "GET", "/api/file?path=Ferien/bild%20eins.jpg", cookie = ck).body.length)
            assertEquals(403, call(b, "GET", "/api/file?path=../${outside.name}", cookie = ck).code)
            assertEquals(403, call(b, "PUT", "/api/file?path=../boese.txt", "x".toByteArray(), ck).code)
            assertFalse(File(root.parentFile, "boese.txt").exists())
            assertEquals(403, call(b, "POST", "/api/mkdir?path=Neu", cookie = ck, header = false).code)
            assertEquals(200, call(b, "POST", "/api/mkdir?path=Neu/Unter", cookie = ck).code)
            assertTrue(File(root, "Neu/Unter").isDirectory)
            assertEquals(200, call(b, "DELETE", "/api/file?path=Neu", cookie = ck).code)
            assertEquals(403, call(b, "DELETE", "/api/file?path=", cookie = ck).code)
            srv.readOnly = true
            assertTrue(JSONObject(call(b, "GET", "/api/files", cookie = ck).body).getBoolean("readOnly"))
            assertEquals(403, call(b, "PUT", "/api/file?path=x.txt", "x".toByteArray(), ck).code)
            srv.readOnly = false
            assertEquals(200, call(b, "POST", "/api/logout", ByteArray(0), ck).code)
            assertEquals(401, call(b, "GET", "/api/files", cookie = ck).code)   // token is gone on the server
            val ck2 = call(b, "POST", "/api/login", """{"user":"pocket","password":"foto1234"}""".toByteArray()).cookie!!
            assertEquals(200, call(b, "GET", "/api/files", cookie = ck2).code)
            srv.credentials = "pocket" to "neues-passwort"                       // password change logs everyone out
            assertEquals(401, call(b, "GET", "/api/files", cookie = ck2).code)
        } finally { srv.stop(); root.deleteRecursively(); outside.delete() }
    }

    @Test fun adminUsersAndSettings() {
        val root = Files.createTempDirectory("adm").toFile()
        com.pocketap.core.Homelab.updateSettings(com.pocketap.core.Settings(smbUser = "pocket", smbPassword = "foto1234", adminPassword = "admin12345"))
        val srv = HttpFileServer(root).apply {
            credentials = "pocket" to "foto1234"; backend = com.pocketap.service.WebAdmin(null)
            start(0, "127.0.0.1")
        }
        val b = "http://127.0.0.1:${srv.port}"
        fun json(s: String) = s.toByteArray()
        try {
            assertEquals("admin", JSONObject(call(b, "GET", "/api/info").body).getString("defaultUser"))
            assertEquals(401, call(b, "POST", "/api/login", json("""{"user":"admin","password":"falsch"}""")).code)
            val a = call(b, "POST", "/api/login", json("""{"user":"admin","password":"admin12345"}""")).cookie!!
            assertEquals("admin", JSONObject(call(b, "GET", "/api/me", cookie = a).body).getString("role"))
            assertEquals("STOPPED", JSONObject(call(b, "GET", "/api/status", cookie = a).body).getString("state"))
            val st = JSONObject(call(b, "GET", "/api/settings", cookie = a).body)
            assertEquals("WIFI_DIRECT", st.getString("apMode")); assertFalse(st.has("adminPassword"))
            val ch = JSONObject(call(b, "POST", "/api/settings", json("""{"ssid":"Ferien","passphrase":"kurz","rnsTcpPort":0}"""), a).body)
            assertEquals(listOf("rnsTcpPort", "ssid"), (0 until ch.getJSONArray("changed").length()).map { ch.getJSONArray("changed").getString(it) })
            assertEquals("Ferien", com.pocketap.core.Homelab.settings.value.networkName)
            // users
            assertEquals(400, call(b, "POST", "/api/users", json("""{"name":"admin","password":"langgenug1"}"""), a).code)
            assertEquals(400, call(b, "POST", "/api/users", json("""{"name":"max","password":"kurz"}"""), a).code)
            val u = JSONObject(call(b, "POST", "/api/users", json("""{"name":"max","password":"max-pass1","display":"Max Mustermann"}"""), a).body)
            assertEquals("Max Mustermann", u.getJSONArray("users").getJSONObject(0).getString("display"))
            assertFalse(call(b, "GET", "/api/settings", cookie = a).body.contains("pbkdf2"))
            val ua = call(b, "POST", "/api/login", json("""{"user":"max","password":"max-pass1"}"""))
            assertEquals("user", JSONObject(ua.body).getString("role"))
            val uc = ua.cookie!!
            assertEquals(200, call(b, "GET", "/api/files", cookie = uc).code)
            assertEquals(401, call(b, "GET", "/api/status", cookie = uc).code)
            assertEquals(409, call(b, "GET", "/api/mesh/conversations", cookie = uc).code)  // Reticulum off
            assertEquals(403, call(b, "POST", "/api/me/password", json("""{"old":"falsch","password":"neues-pass2"}"""), uc).code)
            assertEquals(200, call(b, "POST", "/api/me/password", json("""{"old":"max-pass1","password":"neues-pass2"}"""), uc).code)
            assertEquals(401, call(b, "GET", "/api/files", cookie = uc).code)
            val uc2 = call(b, "POST", "/api/login", json("""{"user":"max","password":"neues-pass2"}""")).cookie!!
            assertEquals(200, call(b, "DELETE", "/api/users?name=max", cookie = a).code)
            assertEquals(401, call(b, "GET", "/api/files", cookie = uc2).code)
            // share user: files only
            val f = call(b, "POST", "/api/login", json("""{"user":"pocket","password":"foto1234"}""")).cookie!!
            assertEquals("files", JSONObject(call(b, "GET", "/api/me", cookie = f).body).getString("role"))
            assertEquals(401, call(b, "GET", "/api/settings", cookie = f).code)
            // admin password change ends every session
            assertEquals(200, call(b, "POST", "/api/settings", json("""{"adminPassword":"anderes-pw1"}"""), a).code)
            assertEquals(401, call(b, "GET", "/api/status", cookie = a).code)
        } finally { srv.stop(); root.deleteRecursively() }
    }
}
