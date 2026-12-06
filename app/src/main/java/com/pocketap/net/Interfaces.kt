package com.pocketap.net

import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress
import java.net.NetworkInterface

enum class IfKind(val label: String) {
    AP("WLAN-Access-Point"),
    USB_TETHER("USB-Tethering"),
    ETHERNET("Ethernet / USB-Netzwerkkarte"),
    WIFI("WLAN (Uplink)"),
    MOBILE("Mobilfunk"),
    VPN("VPN"),
    OTHER("Sonstige"),
}

data class NetIf(val name: String, val ip: String, val prefix: Int, val kind: IfKind, val up: Boolean) {
    val cidr: String get() = "${ip.substringBefore('%')}/$prefix"
    val v6: Boolean get() = ':' in ip
    /** IPv6 link-local (fe80::/10): only reachable with the client's own interface name (%wlan0). */
    val linkLocal: Boolean get() = v6 && ip.lowercase().startsWith("fe8")
    /** Host part of a URL: IPv4 as is, IPv6 in brackets (zone "%" escaped as "%25"). */
    val urlHost: String get() = Interfaces.urlHost(ip)
}

/** Network interface discovery + classification (read-only, works without root). */
object Interfaces {

    fun classify(name: String): IfKind = when {
        name.startsWith("p2p") || name.startsWith("ap") || name.startsWith("swlan") || name.startsWith("softap") ||
            name == "wlan1" || name == "wlan2" -> IfKind.AP
        name.startsWith("rndis") || name.startsWith("usb") || name.startsWith("ncm") -> IfKind.USB_TETHER
        name.startsWith("eth") || name.startsWith("enx") -> IfKind.ETHERNET
        name.startsWith("wlan") -> IfKind.WIFI
        name.startsWith("rmnet") || name.startsWith("ccmni") || name.startsWith("seth") || name.startsWith("pdp") ||
            name.startsWith("v4-rmnet") -> IfKind.MOBILE
        name.startsWith("tun") || name.startsWith("ppp") || name.startsWith("ipsec") || name.startsWith("wg") -> IfKind.VPN
        else -> IfKind.OTHER
    }

    /** Tests/screenshots: fixed interfaces instead of the machine's real ones (no real addresses in images). */
    @Volatile var fake: List<NetIf>? = null

    fun list(): List<NetIf> = fake ?: runCatching {
        NetworkInterface.getNetworkInterfaces()?.toList().orEmpty()
            .filter { !it.isLoopback }
            .flatMap { ni ->
                ni.interfaceAddresses.filter { it.address is Inet4Address || it.address is Inet6Address }.map { a ->
                    NetIf(ni.name, a.address.hostAddress ?: "", a.networkPrefixLength.toInt(), classify(ni.name), ni.isUp)
                }
            }
            .sortedWith(compareBy({ it.kind.ordinal }, { it.name }, { it.v6 }, { it.linkLocal }))
    }.getOrDefault(emptyList())

    /** True if [ip] lies inside [net]/[prefix]; IPv4 and IPv6 (zone ids are ignored, families never mix). */
    fun inSubnet(ip: String, net: String, prefix: Int): Boolean {
        val a = bytes(ip) ?: return false
        val b = bytes(net) ?: return false
        if (a.size != b.size) return false
        if (prefix <= 0) return true
        val bits = minOf(prefix, a.size * 8)
        for (i in 0 until bits / 8) if (a[i] != b[i]) return false
        val rest = bits % 8
        if (rest != 0) {
            val m = (0xff shl (8 - rest)) and 0xff
            if ((a[bits / 8].toInt() and m) != (b[bits / 8].toInt() and m)) return false
        }
        return true
    }

    /** Address bytes of a numeric IPv4/IPv6 literal, null for anything else (never a DNS lookup). */
    fun bytes(s: String): ByteArray? {
        val t = s.trim().trim('[', ']').substringBefore('%')
        v4(t)?.let { v -> return byteArrayOf((v ushr 24).toByte(), (v ushr 16).toByte(), (v ushr 8).toByte(), v.toByte()) }
        if (':' !in t || t.any { !(it.isDigit() || it in 'a'..'f' || it in 'A'..'F' || it == ':' || it == '.') }) return null
        return runCatching { InetAddress.getByName(t).address }.getOrNull()
    }

    fun isV6(s: String) = bytes(s)?.size == 16

    fun urlHost(ip: String): String = if (':' in ip) "[" + ip.trim('[', ']').replace("%", "%25") + "]" else ip

    /** Splits "host:port", "[v6]:port", "[v6]" or "host" (port null when missing). */
    fun splitHostPort(s: String): Pair<String, Int?> {
        val t = s.trim()
        if (t.startsWith("[")) {
            val end = t.indexOf(']')
            if (end < 0) return t.trim('[') to null
            return t.substring(1, end) to t.substring(end + 1).removePrefix(":").toIntOrNull()
        }
        if (t.count { it == ':' } > 1) return t to null  // bare IPv6 without port
        return t.substringBefore(':') to t.substringAfter(':', "").toIntOrNull()
    }

    private fun v4(s: String): Int? {
        val p = s.split('.')
        if (p.size != 4) return null
        var v = 0
        for (x in p) { val n = x.toIntOrNull() ?: return null; if (n !in 0..255) return null; v = (v shl 8) or n }
        return v
    }

    fun isV4(s: String) = v4(s) != null
}
