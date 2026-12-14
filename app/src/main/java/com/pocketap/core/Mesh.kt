package com.pocketap.core

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * Client for the Reticulum node that runs in the app's ":mesh" process (Python, see
 * service/MeshService.kt and src/main/python/meshsvc.py): JSON over 127.0.0.1 with a random token.
 */
object Mesh {
    @Volatile var port = 0
    @Volatile var token = ""
    val active: Boolean get() = port > 0

    /** Settings and interfaces the running node was started with; a change restarts it. */
    data class Config(val enabled: Boolean, val json: String, val ifaces: List<String>)

    fun config(s: Settings, ifaces: List<String>, listenIp: String?): Config {
        val j = JSONObject()
            .put("rnsTransport", s.rnsTransport).put("rnsAutoInterface", s.rnsAutoInterface)
            .put("rnsTcpPort", s.rnsTcpPort).put("rnsTestnet", s.rnsTestnet).put("rnsConnect", s.rnsConnect)
            .put("rnsDisplayName", s.rnsDisplayName.ifBlank { "PocketAP" }).put("rnsPropagation", s.rnsPropagation)
            .put("rnodeEnabled", false)
            .put("rnsShareInstance", false)  // no local port that could clash with Sideband & co.
            .put("rnsListenIp", listenIp ?: "::")
        return Config(s.rnsEnabled, j.toString(), ifaces.sorted())
    }

    class Error(msg: String) : Exception(msg)

    @Throws(IOException::class, Error::class)
    fun get(path: String): JSONObject = call("GET", path, null)

    @Throws(IOException::class, Error::class)
    fun post(path: String, body: JSONObject = JSONObject()): JSONObject = call("POST", path, body)

    private fun call(method: String, path: String, body: JSONObject?): JSONObject {
        if (!active) throw Error("Reticulum ist aus")
        val c = URL("http://127.0.0.1:$port$path").openConnection() as HttpURLConnection
        c.connectTimeout = 2000; c.readTimeout = 15000
        c.requestMethod = method
        c.setRequestProperty("X-Token", token)
        if (body != null) {
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json")
            c.outputStream.use { it.write(body.toString().toByteArray()) }
        }
        val code = c.responseCode
        val text = (if (code < 400) c.inputStream else c.errorStream)?.use { String(it.readBytes()) } ?: "{}"
        val j = runCatching { JSONObject(text) }.getOrElse { JSONObject() }
        if (code >= 400) throw Error(j.optString("error", "HTTP $code"))
        return j
    }
}
