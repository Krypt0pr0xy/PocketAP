package com.pocketap.net

import java.net.Inet4Address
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
    val cidr: String get() = "$ip/$prefix"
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

    fun list(): List<NetIf> = runCatching {
        NetworkInterface.getNetworkInterfaces()?.toList().orEmpty()
            .filter { !it.isLoopback }
            .flatMap { ni ->
                ni.interfaceAddresses.filter { it.address is Inet4Address }.map { a ->
                    NetIf(ni.name, a.address.hostAddress ?: "", a.networkPrefixLength.toInt(), classify(ni.name), ni.isUp)
                }
            }
            .sortedBy { it.kind.ordinal }
    }.getOrDefault(emptyList())

    /** True if [ip] lies inside [net]/[prefix] (IPv4). */
    fun inSubnet(ip: String, net: String, prefix: Int): Boolean {
        val a = v4(ip) ?: return false
        val b = v4(net) ?: return false
        if (prefix <= 0) return true
        val mask = if (prefix >= 32) -1 else (-1 shl (32 - prefix))
        return (a and mask) == (b and mask)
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
