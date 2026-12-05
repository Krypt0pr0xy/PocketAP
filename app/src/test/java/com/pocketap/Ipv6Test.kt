package com.pocketap

import com.pocketap.core.Settings
import com.pocketap.files.HttpFileServer
import com.pocketap.net.IfKind
import com.pocketap.net.Interfaces
import com.pocketap.net.NetIf
import com.pocketap.net.ProxyServer
import com.pocketap.net.RtlTcpProtocol
import com.pocketap.net.TrafficMonitor
import com.pocketap.security.DnsPacket
import com.pocketap.security.DomainBlocklist
import com.pocketap.service.EndpointManager
import com.pocketap.service.EndpointPolicy
import com.pocketap.service.ServerDeps
import com.pocketap.service.ServerSet
import com.pocketap.smb.SmbConfig
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.Socket
import java.net.URL
import java.nio.file.Files

/** IPv6 everywhere + rtl_tcp wire format. Network tests use the IPv6 loopback ::1. */
class Ipv6Test {
    @Test fun subnetMathV6() {
        assertTrue(Interfaces.inSubnet("2001:db8:1:2::77", "2001:db8:1:2::1", 64))
        assertFalse(Interfaces.inSubnet("2001:db8:1:3::77", "2001:db8:1:2::1", 64))
        assertTrue(Interfaces.inSubnet("fe80::1234%p2p0", "fe80::1%p2p-wlan0-0", 64))
        assertTrue(Interfaces.inSubnet("2001:db8::ff", "2001:db8::1", 120))
        assertFalse(Interfaces.inSubnet("2001:db8::1ff", "2001:db8::1", 120))
        assertFalse(Interfaces.inSubnet("192.168.49.2", "fe80::1", 64))
        assertFalse(Interfaces.inSubnet("fe80::1", "192.168.49.1", 24))
        assertEquals(null, Interfaces.bytes("example.com"))   // never a DNS lookup
        assertTrue(Interfaces.isV6("::1"))
    }

    @Test fun hostPortAndUrls() {
        assertEquals("2001:db8::1" to 443, Interfaces.splitHostPort("[2001:db8::1]:443"))
        assertEquals("2001:db8::1" to null, Interfaces.splitHostPort("[2001:db8::1]"))
        assertEquals("2001:db8::1" to null, Interfaces.splitHostPort("2001:db8::1"))
        assertEquals("example.com" to 8080, Interfaces.splitHostPort("example.com:8080"))
        assertEquals("[2001:db8::1]", Interfaces.urlHost("2001:db8::1"))
        assertEquals("[fe80::1%25wlan0]", Interfaces.urlHost("fe80::1%wlan0"))
        assertEquals("192.168.49.1", NetIf("x", "192.168.49.1", 24, IfKind.AP, true).urlHost)
        assertEquals("fe80::1/64", NetIf("p2p0", "fe80::1%p2p0", 64, IfKind.AP, true).cidr)
        assertEquals(InetSocketAddress("::1", 1080).address, ServerSet.parseSocks("[::1]:1080")!!.address)
    }

    @Test fun policyServesV6OfApAndUsbButNotUplink() {
        val ifs = listOf(
            NetIf("wlan0", "10.0.0.5", 24, IfKind.WIFI, true),
            NetIf("wlan0", "2a02:1:2::5", 64, IfKind.WIFI, true),
            NetIf("p2p-wlan0-0", "192.168.49.1", 24, IfKind.AP, true),
            NetIf("p2p-wlan0-0", "fe80::1%p2p-wlan0-0", 64, IfKind.AP, true),
            NetIf("rndis0", "192.168.42.129", 24, IfKind.USB_TETHER, true),
            NetIf("rndis0", "2a02:1:3::1", 64, IfKind.USB_TETHER, true),
        )
        val d = EndpointPolicy.desired(ifs, "192.168.49.1", Settings(), "p2p-wlan0-0").map { it.ip }
        assertEquals(listOf("192.168.49.1", "fe80::1%p2p-wlan0-0", "192.168.42.129", "2a02:1:3::1"), d)
        assertTrue("AP stopped -> no AP addresses", EndpointPolicy.desired(ifs, null, Settings(serveUsb = false), "p2p-wlan0-0").isEmpty())
    }

    @Test fun pacForV6Endpoint() {
        val pac = ServerSet.pac(NetIf("rndis0", "2001:db8::1", 64, IfKind.USB_TETHER, true), 8282)
        assertTrue(pac.contains("PROXY [2001:db8::1]:8282"))
        assertFalse(pac.contains("isInNet"))
    }

    @Test fun dnsOverIpv6RoundTrip() {
        val q = byteArrayOf(0x12, 0x34, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 3, 'a'.code.toByte(), 'd'.code.toByte(), 's'.code.toByte(), 2, 'd'.code.toByte(), 'e'.code.toByte(), 0, 0, 28, 0, 1)
        val src = Interfaces.bytes("fd70:6f63:6b65::1")!!; val dst = Interfaces.bytes("fd70:6f63:6b65::2")!!
        val pkt = DnsPacket.buildUdp(src, dst, 40000, 53, q)
        assertEquals(6, pkt[0].toInt() ushr 4)
        val p = DnsPacket.parseUdp(pkt, pkt.size)
        assertNotNull(p); p!!
        assertEquals("ads.de", p.name); assertEquals(28, p.qtype); assertEquals(40000, p.srcPort)
        assertArrayEquals(src, p.srcIp)
        // checksum: summing pseudo header + UDP incl. checksum gives 0xffff
        var sum = 0L
        for (i in 8 until 40 step 2) sum += ((pkt[i].toInt() and 0xff) shl 8) or (pkt[i + 1].toInt() and 0xff)
        sum += (pkt.size - 40).toLong() + 17
        var i = 40
        while (i + 1 < pkt.size) { sum += ((pkt[i].toInt() and 0xff) shl 8) or (pkt[i + 1].toInt() and 0xff); i += 2 }
        if (i < pkt.size) sum += (pkt[i].toInt() and 0xff) shl 8
        while (sum ushr 16 != 0L) sum = (sum and 0xffff) + (sum ushr 16)
        assertEquals(0xffff, sum.toInt())
        // still works for IPv4
        val v4 = DnsPacket.buildUdp(byteArrayOf(10, 0, 0, 1), byteArrayOf(10, 0, 0, 2), 5000, 53, q)
        assertEquals("ads.de", DnsPacket.parseUdp(v4, v4.size)!!.name)
    }

    @Test fun servicesAndProxyOverIpv6Loopback() {
        val root = Files.createTempDirectory("v6").toFile().apply { File(this, "x.txt").writeText("hallo6") }
        val s = Settings(smbPort = 34445, webPort = 38080, proxyPort = 38282, webAuth = false, smbPassword = "p")
        val deps = ServerDeps(DomainBlocklist(), TrafficMonitor(), {}, { SmbConfig(root, users = mapOf("pocket" to "p")) }, { s }, { root })
        val m = EndpointManager { ServerSet(it, deps).start() }
        m.sync(listOf(NetIf("lo", "::1", 128, IfKind.USB_TETHER, true)))
        try {
            val c = URL("http://[::1]:38080/f/x.txt").openConnection() as HttpURLConnection
            assertEquals("hallo6", c.inputStream.bufferedReader().readText())
            Socket("::1", 34445).close()
            assertTrue(URL("http://[::1]:38080/proxy.pac").readText().contains("PROXY [::1]:38282"))
            // proxy: HTTP to an IPv6 literal origin and CONNECT [v6]:port
            val px = Proxy(Proxy.Type.HTTP, InetSocketAddress("::1", 38282))
            val viaProxy = URL("http://[::1]:38080/f/x.txt").openConnection(px) as HttpURLConnection
            assertEquals("hallo6", viaProxy.inputStream.bufferedReader().readText())
            val t = Socket("::1", 38282)
            t.getOutputStream().write("CONNECT [::1]:38080 HTTP/1.1\r\nHost: [::1]:38080\r\n\r\n".toByteArray())
            val rd = t.getInputStream().bufferedReader()
            assertTrue(rd.readLine().contains("200")); rd.readLine()
            t.getOutputStream().write("GET /f/x.txt HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".toByteArray())
            assertTrue(rd.readText().contains("hallo6"))
            t.close()
            // IPv4 clients are not let in through an IPv6 endpoint's filter
            assertFalse(Interfaces.inSubnet("127.0.0.1", "::1", 128))
        } finally { m.closeAll(); root.deleteRecursively() }
    }

    @Test fun proxyAcceptsHostHeaderWithV6() {
        val root = Files.createTempDirectory("o6").toFile().apply { File(this, "y.txt").writeText("y6") }
        val origin = HttpFileServer(root).apply { start(0, "::1") }
        val proxy = ProxyServer(DomainBlocklist(), TrafficMonitor()).apply { start(0, "::1") }
        try {
            val s = Socket("::1", proxy.port)
            // origin-form request with only a Host header (some clients do this)
            s.getOutputStream().write("GET /f/y.txt HTTP/1.1\r\nHost: [::1]:${origin.port}\r\n\r\n".toByteArray())
            assertTrue(s.getInputStream().bufferedReader().readText().contains("y6"))
            s.close()
        } finally { proxy.stop(); origin.stop(); root.deleteRecursively() }
    }

    @Test fun rtlTcpWireFormat() {
        val h = RtlTcpProtocol.header(5, 29)
        assertEquals(12, h.size)
        assertEquals("RTL0", String(h, 0, 4))
        assertArrayEquals(byteArrayOf(0, 0, 0, 5, 0, 0, 0, 29), h.copyOfRange(4, 12))
        // set frequency 433.92 MHz
        val c = RtlTcpProtocol.parse(byteArrayOf(1, 0x19, 0xdd.toByte(), 0x18, 0x00))
        assertEquals(1, c.cmd); assertEquals(433_920_000, c.param)
        // negative values (freq correction) stay signed
        assertEquals(-3, RtlTcpProtocol.parse(byteArrayOf(5, -1, -1, -1, -3)).param)
    }
}
