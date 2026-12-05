package com.pocketap.net

import com.pocketap.security.DomainBlocklist
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URI
import java.util.concurrent.ConcurrentHashMap

/**
 * HTTP/HTTPS forward proxy that shares the phone's upstream connection (hotel Wi-Fi or LTE)
 * with hotspot clients without root and without touching any system setting.
 * Supports CONNECT tunnels, plain HTTP forwarding, domain blocking and an optional upstream SOCKS5 hop.
 */
class ProxyServer(
    private val blocklist: DomainBlocklist,
    private val monitor: TrafficMonitor,
    private val log: (String) -> Unit = {},
) {
    @Volatile var blockingEnabled = true
    @Volatile var upstreamSocks: InetSocketAddress? = null
    @Volatile var clientFilter: (String) -> Boolean = { true }

    private var server: ServerSocket? = null
    private val sockets = ConcurrentHashMap.newKeySet<Socket>()

    val port: Int get() = server?.localPort ?: -1

    fun start(port: Int, bind: String? = null) {
        val ss = ServerSocket()
        ss.reuseAddress = true
        ss.bind(if (bind != null) InetSocketAddress(bind, port) else InetSocketAddress(port), 128)
        server = ss
        log("Proxy läuft auf Port ${ss.localPort}")
        Thread({
            while (!ss.isClosed) {
                val s = try { ss.accept() } catch (e: IOException) { break }
                val ip = s.inetAddress.hostAddress ?: ""
                if (!clientFilter(ip)) { s.close(); continue }
                sockets += s
                Thread({ handle(s, ip) }, "proxy").apply { isDaemon = true }.start()
            }
        }, "proxy-accept").apply { isDaemon = true }.start()
    }

    fun stop() {
        try { server?.close() } catch (_: IOException) {}
        server = null
        sockets.forEach { try { it.close() } catch (_: IOException) {} }
        sockets.clear()
    }

    private fun handle(client: Socket, ip: String) {
        var upstream: Socket? = null
        try {
            client.soTimeout = 30_000
            val cin = BufferedInputStream(client.getInputStream())
            val cout = client.getOutputStream()
            val head = readHead(cin) ?: return
            val lines = head.split("\r\n")
            val parts = lines[0].split(" ")
            if (parts.size < 3) return
            val method = parts[0].uppercase()
            val target = parts[1]

            if (method == "CONNECT") {
                val (host, p) = Interfaces.splitHostPort(target)
                val port = p ?: 443
                if (blockingEnabled && blocklist.isBlocked(host)) {
                    monitor.record(ConnRecord(System.currentTimeMillis(), ip, host, port, "CONNECT", true))
                    cout.write("HTTP/1.1 403 Blocked by PocketAP\r\nContent-Length: 0\r\n\r\n".toByteArray()); cout.flush()
                    return
                }
                val rec = ConnRecord(System.currentTimeMillis(), ip, host, port, "CONNECT", false)
                monitor.record(rec)
                upstream = connect(host, port)
                sockets += upstream
                cout.write("HTTP/1.1 200 Connection established\r\n\r\n".toByteArray()); cout.flush()
                client.soTimeout = 0
                pipe(cin, cout, upstream, ip, rec)
            } else {
                val uri = try { URI(target) } catch (e: Exception) { null }
                val hostHeader = lines.firstOrNull { it.startsWith("Host:", true) }?.substringAfter(':')?.trim()
                val hh = hostHeader?.let { Interfaces.splitHostPort(it) }
                val host = uri?.host?.trim('[', ']') ?: hh?.first ?: return
                val port = if (uri != null && uri.port > 0) uri.port else hh?.second ?: 80
                if (blockingEnabled && blocklist.isBlocked(host)) {
                    monitor.record(ConnRecord(System.currentTimeMillis(), ip, host, port, "HTTP", true))
                    val body = "Blocked by PocketAP: $host"
                    cout.write("HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nContent-Length: ${body.length}\r\nConnection: close\r\n\r\n$body".toByteArray())
                    cout.flush(); return
                }
                val rec = ConnRecord(System.currentTimeMillis(), ip, host, port, "HTTP", false)
                monitor.record(rec)
                val path = if (uri != null && uri.isAbsolute) (uri.rawPath.ifEmpty { "/" } + (uri.rawQuery?.let { "?$it" } ?: "")) else target
                val sb = StringBuilder("$method $path ${parts[2]}\r\n")
                lines.drop(1).filter { it.isNotEmpty() }.forEach { h ->
                    val k = h.substringBefore(':').lowercase()
                    if (k != "proxy-connection" && k != "proxy-authorization" && k != "connection" && k != "keep-alive") sb.append(h).append("\r\n")
                }
                sb.append("Connection: close\r\n\r\n")
                upstream = connect(host, port)
                sockets += upstream
                val uout = upstream.getOutputStream()
                val req = sb.toString().toByteArray()
                uout.write(req); uout.flush()
                rec.up += req.size
                client.soTimeout = 0
                pipe(cin, cout, upstream, ip, rec)
            }
        } catch (e: IOException) {
            // client or upstream went away
        } finally {
            try { client.close() } catch (_: IOException) {}
            upstream?.let { try { it.close() } catch (_: IOException) {}; sockets -= it }
            sockets -= client
        }
    }

    private fun connect(host: String, port: Int): Socket {
        val socks = upstreamSocks
        if (socks == null) {
            return Socket().apply { connect(InetSocketAddress(host, port), 15_000); tcpNoDelay = true }
        }
        val s = Socket()
        s.connect(socks, 15_000)
        val o = s.getOutputStream(); val i = s.getInputStream()
        o.write(byteArrayOf(5, 1, 0)); o.flush()
        if (i.read() != 5 || i.read() != 0) throw IOException("SOCKS5 handshake failed")
        // numeric IPv4/IPv6 targets as address (ATYP 1/4), names as domain (ATYP 3)
        val lit = Interfaces.bytes(host)
        val addr = when (lit?.size) {
            4 -> byteArrayOf(1) + lit
            16 -> byteArrayOf(4) + lit
            else -> host.toByteArray().let { byteArrayOf(3, it.size.toByte()) + it }
        }
        o.write(byteArrayOf(5, 1, 0) + addr + byteArrayOf((port shr 8).toByte(), port.toByte())); o.flush()
        val hdr = ByteArray(4)
        readFully(i, hdr)
        if (hdr[1].toInt() != 0) throw IOException("SOCKS5 connect failed: ${hdr[1]}")
        val skip = when (hdr[3].toInt()) { 1 -> 4; 4 -> 16; 3 -> i.read(); else -> 0 } + 2
        readFully(i, ByteArray(skip))
        return s
    }

    private fun readFully(i: InputStream, b: ByteArray) {
        var o = 0
        while (o < b.size) { val n = i.read(b, o, b.size - o); if (n < 0) throw IOException("EOF"); o += n }
    }

    private fun pipe(cin: InputStream, cout: OutputStream, upstream: Socket, ip: String, rec: ConnRecord) {
        val uin = upstream.getInputStream()
        val uout = upstream.getOutputStream()
        val t = Thread({
            val buf = ByteArray(32 * 1024)
            try {
                while (true) {
                    val n = uin.read(buf); if (n < 0) break
                    cout.write(buf, 0, n); cout.flush()
                    rec.down += n; monitor.addBytes(ip, 0, n.toLong())
                }
            } catch (_: IOException) {
            } finally {
                try { cout.close() } catch (_: IOException) {}
            }
        }, "proxy-down").apply { isDaemon = true }
        t.start()
        val buf = ByteArray(32 * 1024)
        try {
            while (true) {
                val n = cin.read(buf); if (n < 0) break
                uout.write(buf, 0, n); uout.flush()
                rec.up += n; monitor.addBytes(ip, n.toLong(), 0)
            }
        } catch (_: IOException) {
        } finally {
            try { upstream.shutdownOutput() } catch (_: IOException) {}
        }
        t.join(60_000)
    }

    private fun readHead(i: InputStream): String? {
        val b = ByteArrayOutputStream()
        var state = 0
        while (b.size() < 64 * 1024) {
            val c = i.read(); if (c < 0) return null
            b.write(c)
            state = when {
                c == '\r'.code && (state == 0 || state == 2) -> state + 1
                c == '\n'.code && (state == 1 || state == 3) -> state + 1
                else -> 0
            }
            if (state == 4) return b.toString(Charsets.ISO_8859_1.name()).trimEnd()
        }
        return null
    }
}
