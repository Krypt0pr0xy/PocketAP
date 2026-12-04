package com.pocketap.smb

import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** Small crypto helpers needed for NTLMv2 + SMB2/3 signing (pure JVM, no Android deps). */
object Crypto {

    fun md4(input: ByteArray): ByteArray {
        val msgLen = input.size
        val padLen = ((56 - (msgLen + 1) % 64) + 64) % 64
        val buf = ByteArray(msgLen + 1 + padLen + 8)
        System.arraycopy(input, 0, buf, 0, msgLen)
        buf[msgLen] = 0x80.toByte()
        val bits = msgLen.toLong() * 8
        for (i in 0 until 8) buf[buf.size - 8 + i] = (bits ushr (8 * i)).toByte()

        var a = 0x67452301; var b = 0xefcdab89.toInt(); var c = 0x98badcfe.toInt(); var d = 0x10325476
        val x = IntArray(16)
        fun f(x: Int, y: Int, z: Int) = (x and y) or (x.inv() and z)
        fun g(x: Int, y: Int, z: Int) = (x and y) or (x and z) or (y and z)
        fun h(x: Int, y: Int, z: Int) = x xor y xor z
        var off = 0
        while (off < buf.size) {
            for (i in 0 until 16) {
                val p = off + i * 4
                x[i] = (buf[p].toInt() and 0xff) or ((buf[p + 1].toInt() and 0xff) shl 8) or
                    ((buf[p + 2].toInt() and 0xff) shl 16) or ((buf[p + 3].toInt() and 0xff) shl 24)
            }
            val aa = a; val bb = b; val cc = c; val dd = d
            val r1 = intArrayOf(3, 7, 11, 19)
            for (i in 0 until 16) {
                val t = a + f(b, c, d) + x[i]
                a = d; d = c; c = b; b = Integer.rotateLeft(t, r1[i % 4])
            }
            val r2 = intArrayOf(3, 5, 9, 13)
            val o2 = intArrayOf(0, 4, 8, 12, 1, 5, 9, 13, 2, 6, 10, 14, 3, 7, 11, 15)
            for (i in 0 until 16) {
                val t = a + g(b, c, d) + x[o2[i]] + 0x5a827999
                a = d; d = c; c = b; b = Integer.rotateLeft(t, r2[i % 4])
            }
            val r3 = intArrayOf(3, 9, 11, 15)
            val o3 = intArrayOf(0, 8, 4, 12, 2, 10, 6, 14, 1, 9, 5, 13, 3, 11, 7, 15)
            for (i in 0 until 16) {
                val t = a + h(b, c, d) + x[o3[i]] + 0x6ed9eba1
                a = d; d = c; c = b; b = Integer.rotateLeft(t, r3[i % 4])
            }
            a += aa; b += bb; c += cc; d += dd
            off += 64
        }
        val out = ByteArray(16)
        intArrayOf(a, b, c, d).forEachIndexed { i, v ->
            for (j in 0 until 4) out[i * 4 + j] = (v ushr (8 * j)).toByte()
        }
        return out
    }

    fun hmac(alg: String, key: ByteArray, vararg data: ByteArray): ByteArray {
        val mac = Mac.getInstance(alg)
        mac.init(SecretKeySpec(key, alg))
        data.forEach { mac.update(it) }
        return mac.doFinal()
    }

    fun hmacMd5(key: ByteArray, vararg data: ByteArray) = hmac("HmacMD5", key, *data)
    fun hmacSha256(key: ByteArray, vararg data: ByteArray) = hmac("HmacSHA256", key, *data)

    fun rc4(key: ByteArray, data: ByteArray): ByteArray {
        // Manual RC4 – not every JCE provider ships ARCFOUR.
        val s = IntArray(256) { it }
        var j = 0
        for (i in 0 until 256) {
            j = (j + s[i] + (key[i % key.size].toInt() and 0xff)) and 0xff
            val t = s[i]; s[i] = s[j]; s[j] = t
        }
        val out = ByteArray(data.size)
        var i = 0; j = 0
        for (k in data.indices) {
            i = (i + 1) and 0xff
            j = (j + s[i]) and 0xff
            val t = s[i]; s[i] = s[j]; s[j] = t
            out[k] = (data[k].toInt() xor s[(s[i] + s[j]) and 0xff]).toByte()
        }
        return out
    }

    // ECB on a single block is the AES primitive that CMAC (RFC 4493) is built on – not used for bulk encryption.
    @android.annotation.SuppressLint("GetInstance")
    fun aesCmac(key: ByteArray, msg: ByteArray): ByteArray {
        val aes = Cipher.getInstance("AES/ECB/NoPadding")
        aes.init(Cipher.ENCRYPT_MODE, SecretKeySpec(key, "AES"))
        val l = aes.doFinal(ByteArray(16))
        val k1 = dbl(l)
        val k2 = dbl(k1)
        val n = if (msg.isEmpty()) 1 else (msg.size + 15) / 16
        val complete = msg.isNotEmpty() && msg.size % 16 == 0
        val last = ByteArray(16)
        val lastStart = (n - 1) * 16
        if (complete) {
            for (i in 0 until 16) last[i] = (msg[lastStart + i].toInt() xor k1[i].toInt()).toByte()
        } else {
            val rem = msg.size - lastStart
            for (i in 0 until rem) last[i] = msg[lastStart + i]
            last[rem] = 0x80.toByte()
            for (i in 0 until 16) last[i] = (last[i].toInt() xor k2[i].toInt()).toByte()
        }
        var x = ByteArray(16)
        val blk = ByteArray(16)
        for (b in 0 until n - 1) {
            for (i in 0 until 16) blk[i] = (x[i].toInt() xor msg[b * 16 + i].toInt()).toByte()
            x = aes.doFinal(blk)
        }
        for (i in 0 until 16) blk[i] = (x[i].toInt() xor last[i].toInt()).toByte()
        return aes.doFinal(blk)
    }

    private fun dbl(b: ByteArray): ByteArray {
        val out = ByteArray(16)
        var carry = 0
        for (i in 15 downTo 0) {
            val v = (b[i].toInt() and 0xff)
            out[i] = ((v shl 1) or carry).toByte()
            carry = v ushr 7
        }
        if ((b[0].toInt() and 0x80) != 0) out[15] = (out[15].toInt() xor 0x87).toByte()
        return out
    }

    /** SP800-108 counter-mode KDF with HMAC-SHA256 as used by SMB 3.x, L = 128 bits. */
    fun smb3Kdf(key: ByteArray, label: ByteArray, context: ByteArray): ByteArray {
        val input = byteArrayOf(0, 0, 0, 1) + label + byteArrayOf(0) + context + byteArrayOf(0, 0, 0, 0x80.toByte())
        return hmacSha256(key, input).copyOf(16)
    }
}
