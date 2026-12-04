package com.pocketap

import com.pocketap.files.HttpFileServer
import com.pocketap.net.ProxyServer
import com.pocketap.net.TrafficMonitor
import com.pocketap.security.DnsPacket
import com.pocketap.security.DomainBlocklist
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.URL
import java.nio.file.Files
import java.util.Base64

class NetTest {
    @Test fun blocklistSuffixAndFormats() {
        val b = DomainBlocklist()
        b.load("0.0.0.0 ads.example.com\n||tracker.net^\n# comment\nplain.org\n127.0.0.1 localhost")
        assertTrue(b.isBlocked("ads.example.com"))
        assertTrue(b.isBlocked("x.y.tracker.net"))
        assertTrue(b.isBlocked("PLAIN.org."))
        assertFalse(b.isBlocked("example.com"))
        assertFalse(b.isBlocked("localhost"))
        assertEquals(3, b.size)
    }

    @Test fun dnsBlockedReplyRoundTrip() {
        // Query for "ads.com" type A
        val q = byteArrayOf(0x12, 0x34, 0x01, 0x00, 0, 1, 0, 0, 0, 0, 0, 0, 3, 'a'.code.toByte(), 'd'.code.toByte(), 's'.code.toByte(),
            3, 'c'.code.toByte(), 'o'.code.toByte(), 'm'.code.toByte(), 0, 0, 1, 0, 1)
        val pkt = DnsPacket.buildIpv4Udp(byteArrayOf(10, 0, 0, 1), byteArrayOf(10, 0, 0, 2), 5555, 53, q)
        val parsed = DnsPacket.parseIpv4Udp(pkt, pkt.size)!!
        assertEquals("ads.com", parsed.name)
        assertEquals(1, parsed.qtype)
        val r = DnsPacket.blockedReply(parsed.dns)
        assertEquals(0x12, r[0].toInt()); assertEquals(1, r[7].toInt()) // ANCOUNT=1
        assertEquals(q.size + 16, r.size)
    }

    @Test fun httpFileServerUploadDownloadAuth() {
        val root = Files.createTempDirectory("web").toFile()
        val srv = HttpFileServer(root).apply { credentials = "u" to "p"; start(0, "127.0.0.1") }
        try {
            val base = "http://127.0.0.1:${srv.port}"
            val auth = "Basic " + Base64.getEncoder().encodeToString("u:p".toByteArray())
            val noAuth = URL("$base/").openConnection() as HttpURLConnection
            assertEquals(401, noAuth.responseCode)

            val put = URL("$base/f/Ordner%20A/bild%201.jpg").openConnection() as HttpURLConnection
            put.requestMethod = "PUT"; put.doOutput = true; put.setRequestProperty("Authorization", auth)
            put.outputStream.use { it.write(ByteArray(100_000) { 7 }) }
            assertEquals(201, put.responseCode)
            assertEquals(100_000L, File(root, "Ordner A/bild 1.jpg").length())

            val get = URL("$base/f/Ordner%20A/bild%201.jpg").openConnection() as HttpURLConnection
            get.setRequestProperty("Authorization", auth)
            assertEquals(100_000, get.inputStream.readBytes().size)

            val page = URL("$base/?p=Ordner%20A").openConnection() as HttpURLConnection
            page.setRequestProperty("Authorization", auth)
            assertTrue(page.inputStream.bufferedReader().readText().contains("bild 1.jpg"))

            val trav = URL("$base/f/../../etc/passwd").openConnection() as HttpURLConnection
            trav.setRequestProperty("Authorization", auth)
            assertEquals(404, trav.responseCode)
        } finally { srv.stop(); root.deleteRecursively() }
    }

    @Test fun proxyForwardsAndBlocks() {
        // Origin server = our own HTTP file server
        val root = Files.createTempDirectory("origin").toFile().apply { File(this, "x.txt").writeText("origin-data") }
        val origin = HttpFileServer(root).apply { start(0, "127.0.0.1") }
        val bl = DomainBlocklist().apply { add("blocked.test") }
        val mon = TrafficMonitor()
        val proxy = ProxyServer(bl, mon).apply { start(0, "127.0.0.1") }
        try {
            val px = Proxy(Proxy.Type.HTTP, InetSocketAddress("127.0.0.1", proxy.port))
            val c = URL("http://127.0.0.1:${origin.port}/f/x.txt").openConnection(px) as HttpURLConnection
            assertEquals("origin-data", c.inputStream.bufferedReader().readText())

            val b = URL("http://blocked.test/").openConnection(px) as HttpURLConnection
            assertEquals(403, b.responseCode)
            Thread.sleep(200)
            assertTrue(mon.recent().any { it.blocked && it.host == "blocked.test" })
            assertTrue(mon.clients["127.0.0.1"]!!.down.get() > 0)

            // CONNECT tunnel to the origin
            val s = java.net.Socket("127.0.0.1", proxy.port)
            s.getOutputStream().write("CONNECT 127.0.0.1:${origin.port} HTTP/1.1\r\n\r\n".toByteArray())
            val rd = s.getInputStream().bufferedReader()
            assertTrue(rd.readLine().contains("200")); rd.readLine()
            s.getOutputStream().write("GET /f/x.txt HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".toByteArray())
            assertTrue(rd.readText().contains("origin-data"))
            s.close()
        } finally { proxy.stop(); origin.stop(); root.deleteRecursively() }
    }
}
