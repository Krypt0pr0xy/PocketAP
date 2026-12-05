package com.pocketap.security

import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.VpnService
import android.os.ParcelFileDescriptor
import com.pocketap.core.Homelab
import com.pocketap.net.ConnRecord
import java.io.FileInputStream
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.util.concurrent.Executors

/**
 * Local DNS-filter "VPN" for the phone itself. Only DNS traffic is routed into the tunnel; queries for
 * blocked domains are answered locally, all others are forwarded to the real network's DNS server.
 * The tunnel exists only while the app runs and is torn down when PocketAP stops.
 */
class DnsVpnService : VpnService() {
    private var tun: ParcelFileDescriptor? = null
    @Volatile private var running = false
    private val pool = Executors.newFixedThreadPool(8)

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) { shutdown(); stopSelf(); return START_NOT_STICKY }
        if (running) return START_NOT_STICKY
        Homelab.init(this)
        val builder = Builder()
            .setSession("PocketAP DNS-Filter")
            .addAddress(TUN_ADDR, 32)
            .addRoute(DNS_ADDR, 32)
            .addDnsServer(DNS_ADDR)
            // IPv6 too: without an IPv6 address Android blocks all IPv6 traffic while the VPN runs;
            // only the DNS address is routed, everything else keeps using the real network
            .addAddress(TUN_ADDR6, 128)
            .addRoute(DNS_ADDR6, 128)
            .addDnsServer(DNS_ADDR6)
            .setBlocking(true)
        runCatching { builder.addDisallowedApplication(packageName) }
        tun = builder.establish()
        if (tun == null) { Homelab.log("DNS-Filter: VPN-Freigabe fehlt"); stopSelf(); return START_NOT_STICKY }
        running = true
        Homelab.setStatus { it.copy(vpnActive = true) }
        Homelab.log("DNS-Filter (VPN) aktiv – ${Homelab.blocklist.size} Domains gesperrt")
        Thread({ loop() }, "dns-vpn").apply { isDaemon = true }.start()
        return START_NOT_STICKY
    }

    private fun upstream(): Pair<InetAddress, Network?> {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        @Suppress("DEPRECATION")
        for (n in cm.allNetworks) {
            val caps = cm.getNetworkCapabilities(n) ?: continue
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) || !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) continue
            val servers = cm.getLinkProperties(n)?.dnsServers.orEmpty()
            val dns = servers.firstOrNull { it.address.size == 4 } ?: servers.firstOrNull() ?: continue
            return dns to n
        }
        return InetAddress.getByName("9.9.9.9") to null
    }

    private fun loop() {
        val fd = tun ?: return
        val input = FileInputStream(fd.fileDescriptor)
        val output = FileOutputStream(fd.fileDescriptor)
        val buf = ByteArray(32767)
        while (running) {
            val n = try { input.read(buf) } catch (e: Exception) { break }
            if (n <= 0) continue
            val q = DnsPacket.parseUdp(buf, n) ?: continue
            if (Homelab.settings.value.blocking && Homelab.blocklist.isBlocked(q.name)) {
                Homelab.monitor.record(ConnRecord(System.currentTimeMillis(), "Dieses Handy", q.name, 53, "DNS", true))
                val reply = DnsPacket.buildUdp(q.dstIp, q.srcIp, 53, q.srcPort, DnsPacket.blockedReply(q.dns))
                synchronized(output) { runCatching { output.write(reply) } }
                continue
            }
            pool.execute {
                try {
                    val (server, net) = upstream()
                    DatagramSocket().use { s ->
                        net?.bindSocket(s)
                        s.soTimeout = 5000
                        s.send(DatagramPacket(q.dns, q.dns.size, server, 53))
                        val rb = ByteArray(4096)
                        val rp = DatagramPacket(rb, rb.size)
                        s.receive(rp)
                        val reply = DnsPacket.buildUdp(q.dstIp, q.srcIp, 53, q.srcPort, rb.copyOf(rp.length))
                        synchronized(output) { output.write(reply) }
                    }
                } catch (_: Exception) { /* timeout / offline */ }
            }
        }
    }

    private fun shutdown() {
        running = false
        runCatching { tun?.close() }
        tun = null
        Homelab.setStatus { it.copy(vpnActive = false) }
        Homelab.log("DNS-Filter (VPN) beendet")
    }

    override fun onRevoke() { shutdown(); stopSelf() }
    override fun onDestroy() { shutdown(); pool.shutdownNow(); super.onDestroy() }

    companion object {
        const val ACTION_STOP = "com.pocketap.STOP_VPN"
        private const val TUN_ADDR = "10.111.222.1"
        private const val DNS_ADDR = "10.111.222.2"
        private const val TUN_ADDR6 = "fd70:6f63:6b65::1"
        private const val DNS_ADDR6 = "fd70:6f63:6b65::2"

        fun stop(ctx: Context) {
            if (Homelab.status.value.vpnActive) runCatching { ctx.startService(Intent(ctx, DnsVpnService::class.java).setAction(ACTION_STOP)) }
        }
    }
}
