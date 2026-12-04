package com.pocketap.security

/** Helpers to parse DNS queries out of raw IPv4/UDP packets and build replies (pure JVM). */
object DnsPacket {

    data class Query(
        val srcIp: ByteArray, val dstIp: ByteArray,
        val srcPort: Int, val dstPort: Int,
        val dns: ByteArray, val name: String, val qtype: Int,
    )

    fun parseIpv4Udp(p: ByteArray, len: Int): Query? {
        if (len < 28) return null
        if ((p[0].toInt() ushr 4) != 4) return null
        val ihl = (p[0].toInt() and 0x0f) * 4
        if (p[9].toInt() != 17) return null
        val total = minOf(len, ((p[2].toInt() and 0xff) shl 8) or (p[3].toInt() and 0xff))
        if (total < ihl + 8) return null
        val srcPort = u16(p, ihl); val dstPort = u16(p, ihl + 2)
        if (dstPort != 53) return null
        val dns = p.copyOfRange(ihl + 8, total)
        val (name, qtype) = questionName(dns) ?: return null
        return Query(p.copyOfRange(12, 16), p.copyOfRange(16, 20), srcPort, dstPort, dns, name, qtype)
    }

    fun questionName(dns: ByteArray): Pair<String, Int>? {
        if (dns.size < 17) return null
        if (u16(dns, 4) < 1) return null
        var i = 12
        val sb = StringBuilder()
        while (i < dns.size) {
            val l = dns[i].toInt() and 0xff
            if (l == 0) { i++; break }
            if (l and 0xc0 != 0) return null
            if (i + 1 + l > dns.size) return null
            if (sb.isNotEmpty()) sb.append('.')
            sb.append(String(dns, i + 1, l, Charsets.ISO_8859_1))
            i += 1 + l
        }
        if (i + 4 > dns.size) return null
        return sb.toString().lowercase() to u16(dns, i)
    }

    /** Blocked answer: 0.0.0.0 / :: for A/AAAA, NXDOMAIN otherwise. */
    fun blockedReply(query: ByteArray): ByteArray {
        val (_, qtype) = questionName(query) ?: return query
        val qEnd = questionEnd(query)
        val head = query.copyOfRange(0, qEnd)
        head[2] = (0x80 or (query[2].toInt() and 0x01)).toByte() // QR + RD
        head[3] = 0x80.toByte() // RA
        head[6] = 0; head[7] = 0; head[8] = 0; head[9] = 0; head[10] = 0; head[11] = 0
        val ans = when (qtype) {
            1 -> byteArrayOf(0xc0.toByte(), 12, 0, 1, 0, 1, 0, 0, 0, 60, 0, 4, 0, 0, 0, 0)
            28 -> byteArrayOf(0xc0.toByte(), 12, 0, 28, 0, 1, 0, 0, 0, 60, 0, 16) + ByteArray(16)
            else -> null
        }
        if (ans == null) { head[3] = 0x83.toByte(); return head }
        head[7] = 1
        return head + ans
    }

    private fun questionEnd(dns: ByteArray): Int {
        var i = 12
        while (i < dns.size && dns[i].toInt() != 0) i += 1 + (dns[i].toInt() and 0xff)
        return minOf(dns.size, i + 5)
    }

    /** Build IPv4/UDP packet (UDP checksum 0 is permitted for IPv4). */
    fun buildIpv4Udp(src: ByteArray, dst: ByteArray, srcPort: Int, dstPort: Int, payload: ByteArray): ByteArray {
        val total = 20 + 8 + payload.size
        val p = ByteArray(total)
        p[0] = 0x45; p[2] = (total shr 8).toByte(); p[3] = total.toByte()
        p[6] = 0x40; p[8] = 64; p[9] = 17
        System.arraycopy(src, 0, p, 12, 4); System.arraycopy(dst, 0, p, 16, 4)
        var sum = 0
        for (i in 0 until 20 step 2) sum += u16(p, i)
        while (sum ushr 16 != 0) sum = (sum and 0xffff) + (sum ushr 16)
        val cs = sum.inv() and 0xffff
        p[10] = (cs shr 8).toByte(); p[11] = cs.toByte()
        p[20] = (srcPort shr 8).toByte(); p[21] = srcPort.toByte()
        p[22] = (dstPort shr 8).toByte(); p[23] = dstPort.toByte()
        val ul = 8 + payload.size
        p[24] = (ul shr 8).toByte(); p[25] = ul.toByte()
        System.arraycopy(payload, 0, p, 28, payload.size)
        return p
    }

    private fun u16(b: ByteArray, o: Int) = ((b[o].toInt() and 0xff) shl 8) or (b[o + 1].toInt() and 0xff)
}
