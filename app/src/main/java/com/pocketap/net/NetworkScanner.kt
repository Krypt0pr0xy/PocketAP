package com.pocketap.net

import java.io.File
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.util.concurrent.Callable
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

data class ScanHost(val ip: String, val hostname: String?, val mac: String?, val openPorts: List<Int>, val latencyMs: Long)

/** Active LAN scan of the hotspot subnet (ping + TCP probe), runs fully in-app. */
object NetworkScanner {
    val COMMON_PORTS = listOf(21, 22, 23, 53, 80, 139, 443, 445, 548, 554, 631, 3389, 5000, 5353, 7000, 8008, 8080, 8443, 9100, 62078)
    val PORT_NAMES = mapOf(
        21 to "FTP", 22 to "SSH", 23 to "Telnet", 53 to "DNS", 80 to "HTTP", 139 to "NetBIOS", 443 to "HTTPS",
        445 to "SMB", 548 to "AFP", 554 to "RTSP", 631 to "IPP", 3389 to "RDP", 5000 to "UPnP", 5353 to "mDNS",
        7000 to "AirPlay", 8008 to "Cast", 8080 to "HTTP-Alt", 8443 to "HTTPS-Alt", 9100 to "Drucker", 62078 to "iPhone-Sync",
    )

    fun scan(selfIp: String, ports: List<Int> = COMMON_PORTS, progress: (Int) -> Unit = {}): List<ScanHost> {
        val prefix = selfIp.substringBeforeLast('.')
        val pool = Executors.newFixedThreadPool(48)
        try {
            val alive = (1..254).map { "$prefix.$it" }.filter { it != selfIp }.map { ip ->
                pool.submit(Callable { probeAlive(ip) })
            }.mapIndexedNotNull { i, f ->
                progress((i + 1) * 50 / 254)
                try { f.get(4, TimeUnit.SECONDS) } catch (e: Exception) { null }
            }
            val arp = readArp()
            return alive.mapIndexed { i, (ip, lat) ->
                progress(50 + (i + 1) * 50 / maxOf(1, alive.size))
                val open = portScan(ip, ports, pool)
                val name = try { InetAddress.getByName(ip).canonicalHostName.takeIf { it != ip } } catch (e: Exception) { null }
                ScanHost(ip, name, arp[ip], open, lat)
            }
        } finally {
            pool.shutdownNow()
        }
    }

    private fun probeAlive(ip: String): Pair<String, Long>? {
        val t0 = System.nanoTime()
        val addr = InetAddress.getByName(ip)
        if (try { addr.isReachable(600) } catch (e: Exception) { false }) return ip to (System.nanoTime() - t0) / 1_000_000
        for (p in listOf(80, 443, 445, 62078, 7000, 22)) {
            val t1 = System.nanoTime()
            try {
                Socket().use { it.connect(InetSocketAddress(addr, p), 250) }
                return ip to (System.nanoTime() - t1) / 1_000_000
            } catch (e: java.net.ConnectException) {
                // RST => host is alive, port closed
                if (e.message?.contains("refused", true) == true) return ip to (System.nanoTime() - t1) / 1_000_000
            } catch (_: Exception) {}
        }
        return null
    }

    fun portScan(ip: String, ports: List<Int>, pool: java.util.concurrent.ExecutorService? = null): List<Int> {
        val ex = pool ?: Executors.newFixedThreadPool(16)
        try {
            return ports.map { p ->
                ex.submit(Callable {
                    try { Socket().use { it.connect(InetSocketAddress(ip, p), 400) }; p } catch (e: Exception) { null }
                })
            }.mapNotNull { try { it.get(3, TimeUnit.SECONDS) } catch (e: Exception) { null } }.sorted()
        } finally {
            if (pool == null) ex.shutdownNow()
        }
    }

    /** /proc/net/arp is restricted on Android 10+, so this usually returns nothing there. */
    private fun readArp(): Map<String, String> = try {
        File("/proc/net/arp").readLines().drop(1).mapNotNull { l ->
            val c = l.split(Regex("\\s+")); if (c.size >= 4 && c[3] != "00:00:00:00:00:00") c[0] to c[3] else null
        }.toMap()
    } catch (e: Exception) { emptyMap() }
}
