package com.pocketap.core

import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import org.json.JSONArray
import org.json.JSONObject

/** Web GUI user besides "admin": shared folder (web) and an own LXMF address with own chats. */
data class WebUser(val name: String, val pw: String, val display: String = "")

/** Accounts of the web GUI; same rules and hash format as the Linux edition (pbkdf2$rounds$salt$hex). */
object Users {
    val NAME = Regex("[a-z_][a-z0-9_-]{0,23}")

    fun hash(pw: String, salt: String = randomSalt(), rounds: Int = 120_000): String {
        val spec = PBEKeySpec(pw.toCharArray(), salt.toByteArray(), rounds, 256)
        val h = SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        return "pbkdf2$$rounds$$salt$${h.joinToString("") { "%02x".format(it) }}"
    }

    fun check(pw: String, stored: String): Boolean = runCatching {
        val p = stored.split('$')
        MessageDigest.isEqual(hash(pw, p[2], p[1].toInt()).toByteArray(), stored.toByteArray())
    }.getOrDefault(false)

    private fun randomSalt() = ByteArray(8).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }

    fun toJson(list: List<WebUser>): String = JSONArray(list.map { JSONObject().put("name", it.name).put("pw", it.pw).put("display", it.display) }).toString()

    fun fromJson(s: String?): List<WebUser> = runCatching {
        val a = JSONArray(s ?: "[]")
        (0 until a.length()).map { a.getJSONObject(it).let { o -> WebUser(o.getString("name"), o.getString("pw"), o.optString("display")) } }
    }.getOrDefault(emptyList())

    /** Creates or changes a user (password null: keep). Returns the new list; throws IllegalArgumentException. */
    fun set(list: List<WebUser>, rawName: String, password: String?, display: String?, shareUser: String): Pair<List<WebUser>, Boolean> {
        val name = rawName.trim().lowercase()
        require(NAME.matches(name) && name !in setOf("admin", "root", shareUser.lowercase())) {
            "Ungültiger Benutzername (a–z, 0–9, _ und -, nicht admin oder der Freigabe-Benutzer)"
        }
        require(display == null || (display.length <= 40 && display.none { it.code < 32 })) { "Anzeigename zu lang" }
        require(password == null || password.length >= 8) { "Passwort: mindestens 8 Zeichen" }
        val old = list.firstOrNull { it.name == name }
        if (old == null) {
            require(password != null) { "Passwort: mindestens 8 Zeichen" }
            require(list.size < 50) { "Höchstens 50 Benutzer" }
        }
        val u = WebUser(name, password?.let { hash(it) } ?: old!!.pw, display?.trim() ?: old?.display ?: "")
        return (if (old == null) list + u else list.map { if (it.name == name) u else it }) to (old == null)
    }
}
