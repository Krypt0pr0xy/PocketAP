package com.pocketap.smb

import java.io.ByteArrayOutputStream
import java.security.SecureRandom

/** Minimal SPNEGO (DER) wrapping for NTLMSSP. */
object Spnego {
    private val SPNEGO_OID = byteArrayOf(0x2b, 0x06, 0x01, 0x05, 0x05, 0x02)
    private val NTLM_OID = byteArrayOf(0x2b, 0x06, 0x01, 0x04, 0x01, 0x82.toByte(), 0x37, 0x02, 0x02, 0x0a)

    private fun len(n: Int): ByteArray = when {
        n < 0x80 -> byteArrayOf(n.toByte())
        n < 0x100 -> byteArrayOf(0x81.toByte(), n.toByte())
        else -> byteArrayOf(0x82.toByte(), (n shr 8).toByte(), n.toByte())
    }

    fun tlv(tag: Int, content: ByteArray) = byteArrayOf(tag.toByte()) + len(content.size) + content

    /** negTokenInit advertised in NEGOTIATE response. */
    fun negTokenInit(): ByteArray {
        val mechTypes = tlv(0xa0, tlv(0x30, tlv(0x06, NTLM_OID)))
        val init = tlv(0xa0, tlv(0x30, mechTypes))
        return tlv(0x60, tlv(0x06, SPNEGO_OID) + init)
    }

    fun negTokenResp(state: Int, token: ByteArray?, includeMech: Boolean, mic: ByteArray? = null): ByteArray {
        var body = tlv(0xa0, tlv(0x0a, byteArrayOf(state.toByte())))
        if (includeMech) body += tlv(0xa1, tlv(0x06, NTLM_OID))
        if (token != null) body += tlv(0xa2, tlv(0x04, token))
        if (mic != null) body += tlv(0xa3, tlv(0x04, mic))
        return tlv(0xa1, tlv(0x30, body))
    }

    private class Tlv(val tag: Int, val start: Int, val contentStart: Int, val end: Int)

    private fun readTlv(b: ByteArray, off: Int): Tlv? {
        if (off + 2 > b.size) return null
        val tag = b[off].toInt() and 0xff
        var l = b[off + 1].toInt() and 0xff
        var p = off + 2
        if (l and 0x80 != 0) {
            val n = l and 0x7f
            if (n > 3 || p + n > b.size) return null
            l = 0
            repeat(n) { l = (l shl 8) or (b[p++].toInt() and 0xff) }
        }
        if (p + l > b.size) return null
        return Tlv(tag, off, p, p + l)
    }

    /** DER bytes of the client's MechTypeList from a NegTokenInit (needed for mechListMIC), or null. */
    fun mechTypes(blob: ByteArray): ByteArray? {
        val app = readTlv(blob, 0)?.takeIf { it.tag == 0x60 } ?: return null
        val oid = readTlv(blob, app.contentStart)?.takeIf { it.tag == 0x06 } ?: return null
        val ctx = readTlv(blob, oid.end)?.takeIf { it.tag == 0xa0 } ?: return null
        val seq = readTlv(blob, ctx.contentStart)?.takeIf { it.tag == 0x30 } ?: return null
        var p = seq.contentStart
        while (p < seq.end) {
            val e = readTlv(blob, p) ?: return null
            if (e.tag == 0xa0) {
                val list = readTlv(blob, e.contentStart) ?: return null
                return blob.copyOfRange(list.start, list.end)
            }
            p = e.end
        }
        return null
    }

    /** Find the embedded NTLMSSP message; good enough for real-world clients. */
    fun extractNtlm(blob: ByteArray): ByteArray? {
        val sig = "NTLMSSP\u0000".toByteArray(Charsets.US_ASCII)
        outer@ for (i in 0..blob.size - sig.size) {
            for (j in sig.indices) if (blob[i + j] != sig[j]) continue@outer
            return blob.copyOfRange(i, blob.size)
        }
        return null
    }
}

class NtlmServer(private val serverName: String = "POCKETAP") {
    private val rnd = SecureRandom()
    val challenge = ByteArray(8).also { rnd.nextBytes(it) }
    private var negotiatedFlags = 0

    companion object {
        const val UNICODE = 0x00000001
        const val REQUEST_TARGET = 0x00000004
        const val SIGN = 0x00000010
        const val SEAL = 0x00000020
        const val NTLM = 0x00000200
        const val ANONYMOUS = 0x00000800
        const val ALWAYS_SIGN = 0x00008000
        const val TARGET_TYPE_SERVER = 0x00020000
        const val EXTENDED_SESSIONSECURITY = 0x00080000
        const val TARGET_INFO = 0x00800000
        const val VERSION = 0x02000000
        const val N128 = 0x20000000
        const val KEY_EXCH = 0x40000000
        const val N56 = 0x80000000.toInt()
    }

    fun buildChallenge(negotiateMsg: ByteArray): ByteArray {
        val clientFlags = if (negotiateMsg.size >= 16) le32(negotiateMsg, 12) else 0
        negotiatedFlags = UNICODE or REQUEST_TARGET or NTLM or ALWAYS_SIGN or TARGET_TYPE_SERVER or
            EXTENDED_SESSIONSECURITY or TARGET_INFO or VERSION or
            (clientFlags and (SIGN or SEAL or N128 or KEY_EXCH or N56))

        val name = utf16(serverName)
        val ti = ByteArrayOutputStream()
        fun av(id: Int, v: ByteArray) { w16(ti, id); w16(ti, v.size); ti.write(v) }
        av(2, name); av(1, name); av(4, utf16(serverName.lowercase())); av(3, utf16(serverName.lowercase()))
        av(7, le64(SmbTime.now()))
        av(0, ByteArray(0))
        val targetInfo = ti.toByteArray()

        val headerLen = 56
        val out = ByteArrayOutputStream()
        out.write("NTLMSSP\u0000".toByteArray(Charsets.US_ASCII))
        w32(out, 2)
        w16(out, name.size); w16(out, name.size); w32(out, headerLen)
        w32(out, negotiatedFlags)
        out.write(challenge)
        out.write(ByteArray(8))
        w16(out, targetInfo.size); w16(out, targetInfo.size); w32(out, headerLen + name.size)
        out.write(byteArrayOf(10, 0, 0x61, 0x4a, 0, 0, 0, 15)) // version 10.0.19041, NTLM rev 15
        out.write(name)
        out.write(targetInfo)
        return out.toByteArray()
    }

    data class AuthResult(
        val user: String,
        val domain: String,
        val anonymous: Boolean,
        val authenticated: Boolean,
        val sessionKey: ByteArray?,
    )

    /** @param passwords user(lowercase) -> password */
    fun verify(auth: ByteArray, passwords: Map<String, String>): AuthResult {
        fun field(off: Int): ByteArray {
            val l = le16(auth, off); val o = le32(auth, off + 4)
            if (l == 0 || o + l > auth.size) return ByteArray(0)
            return auth.copyOfRange(o, o + l)
        }
        val lm = field(12)
        val nt = field(20)
        val domain = String(field(28), Charsets.UTF_16LE)
        val user = String(field(36), Charsets.UTF_16LE)
        val encKey = field(52)
        val flags = if (auth.size >= 64) le32(auth, 60) else negotiatedFlags
        negotiatedFlags = flags

        if (user.isEmpty() && nt.isEmpty() && (lm.isEmpty() || lm.size == 1)) {
            return AuthResult("", domain, anonymous = true, authenticated = false, sessionKey = null)
        }
        val pw = passwords[user.lowercase()]
            ?: return AuthResult(user, domain, false, false, null)
        if (nt.size < 24) return AuthResult(user, domain, false, false, null)

        val ntHash = Crypto.md4(utf16(pw))
        val proof = nt.copyOfRange(0, 16)
        val blob = nt.copyOfRange(16, nt.size)
        for (dom in listOf(domain, domain.uppercase(), "")) {
            val ntowf = Crypto.hmacMd5(ntHash, utf16(user.uppercase() + dom))
            val calc = Crypto.hmacMd5(ntowf, challenge, blob)
            if (calc.contentEquals(proof)) {
                val base = Crypto.hmacMd5(ntowf, proof)
                val key = if ((flags and KEY_EXCH) != 0 && encKey.size == 16) Crypto.rc4(base, encKey) else base
                return AuthResult(user, domain, false, true, key)
            }
        }
        return AuthResult(user, domain, false, false, null)
    }

    /**
     * NTLMSSP message signature (server -> client, sequence 0) over [data],
     * used as SPNEGO mechListMIC. Extended session security is always negotiated by this server.
     */
    fun serverMic(sessionKey: ByteArray, data: ByteArray): ByteArray {
        val md5 = java.security.MessageDigest.getInstance("MD5")
        val signKey = md5.digest(sessionKey + "session key to server-to-client signing key magic constant\u0000".toByteArray(Charsets.US_ASCII))
        val sealKey = md5.digest(sessionKey + "session key to server-to-client sealing key magic constant\u0000".toByteArray(Charsets.US_ASCII))
        val seq = byteArrayOf(0, 0, 0, 0)
        var checksum = Crypto.hmacMd5(signKey, seq, data).copyOf(8)
        if ((negotiatedFlags and KEY_EXCH) != 0) checksum = Crypto.rc4(sealKey, checksum)
        return byteArrayOf(1, 0, 0, 0) + checksum + seq
    }

    private fun utf16(s: String) = s.toByteArray(Charsets.UTF_16LE)
    private fun le16(b: ByteArray, o: Int) = (b[o].toInt() and 0xff) or ((b[o + 1].toInt() and 0xff) shl 8)
    private fun le32(b: ByteArray, o: Int) = le16(b, o) or (le16(b, o + 2) shl 16)
    private fun le64(v: Long) = ByteArray(8) { (v ushr (8 * it)).toByte() }
    private fun w16(o: ByteArrayOutputStream, v: Int) { o.write(v and 0xff); o.write((v shr 8) and 0xff) }
    private fun w32(o: ByteArrayOutputStream, v: Int) { w16(o, v and 0xffff); w16(o, (v ushr 16) and 0xffff) }
}

object SmbTime {
    private const val EPOCH_DIFF_MS = 11644473600000L
    fun fromMillis(ms: Long): Long = (ms + EPOCH_DIFF_MS) * 10000L
    fun toMillis(ft: Long): Long = ft / 10000L - EPOCH_DIFF_MS
    fun now(): Long = fromMillis(System.currentTimeMillis())
}
