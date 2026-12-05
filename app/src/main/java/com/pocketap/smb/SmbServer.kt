package com.pocketap.smb

import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.EOFException
import java.io.File
import java.io.IOException
import java.io.OutputStream
import java.io.RandomAccessFile
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.security.SecureRandom
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong

data class SmbConfig(
    val root: File,
    val shareName: String = "share",
    val users: Map<String, String> = emptyMap(), // user -> password
    val allowGuest: Boolean = false,
    val readOnly: Boolean = false,
    val serverName: String = "POCKETAP",
)

interface SmbListener {
    fun onLog(msg: String) {}
    fun onSessionCount(count: Int) {}
    fun onTransfer(client: String, read: Long, written: Long) {}
}

/**
 * A compact SMB 2.0.2 / 2.1 / 3.0 / 3.0.2 file server (single disk share).
 * Runs on an unprivileged port (default 4445) because Android apps cannot bind 445 without root.
 */
class SmbServer(@Volatile var config: SmbConfig, private val listener: SmbListener = object : SmbListener {}) {
    @Volatile var debug = false
    @Volatile var clientFilter: (String) -> Boolean = { true }
    private var server: ServerSocket? = null
    private val connections = ConcurrentHashMap.newKeySet<Socket>()
    private val serverGuid = ByteArray(16).also { SecureRandom().nextBytes(it) }
    private val startTime = SmbTime.now()
    private val nextSessionId = AtomicLong(0x1000)
    private val nextFileId = AtomicLong(1)
    private val activeSessions = AtomicLong(0)

    val port: Int get() = server?.localPort ?: -1
    val sessions: Int get() = activeSessions.get().toInt()

    fun start(port: Int, bindAddress: String? = null) {
        val ss = ServerSocket()
        ss.reuseAddress = true
        ss.bind(if (bindAddress != null) InetSocketAddress(bindAddress, port) else InetSocketAddress(port))
        server = ss
        listener.onLog("SMB-Server läuft auf Port ${ss.localPort}")
        Thread({
            while (!ss.isClosed) {
                val s = try { ss.accept() } catch (e: IOException) { break }
                if (!clientFilter(s.inetAddress?.hostAddress ?: "")) { runCatching { s.close() }; continue }
                connections += s
                Thread({ Connection(s).run() }, "smb-conn").apply { isDaemon = true }.start()
            }
        }, "smb-accept").apply { isDaemon = true }.start()
    }

    fun stop() {
        try { server?.close() } catch (_: IOException) {}
        server = null
        connections.forEach { try { it.close() } catch (_: IOException) {} }
        connections.clear()
    }

    // ---------------------------------------------------------------- constants
    private object St {
        const val SUCCESS = 0
        const val MORE_PROCESSING = 0xC0000016.toInt()
        const val LOGON_FAILURE = 0xC000006D.toInt()
        const val ACCESS_DENIED = 0xC0000022.toInt()
        const val NAME_NOT_FOUND = 0xC0000034.toInt()
        const val PATH_NOT_FOUND = 0xC000003A.toInt()
        const val NAME_COLLISION = 0xC0000035.toInt()
        const val NAME_INVALID = 0xC0000033.toInt()
        const val NO_MORE_FILES = 0x80000006.toInt()
        const val NO_SUCH_FILE = 0xC000000F.toInt()
        const val END_OF_FILE = 0xC0000011.toInt()
        const val NOT_SUPPORTED = 0xC00000BB.toInt()
        const val INVALID_PARAMETER = 0xC000000D.toInt()
        const val FILE_CLOSED = 0xC0000128.toInt()
        const val BAD_NETWORK_NAME = 0xC00000CC.toInt()
        const val USER_SESSION_DELETED = 0xC0000203.toInt()
        const val NETWORK_NAME_DELETED = 0xC00000C9.toInt()
        const val INVALID_INFO_CLASS = 0xC0000003.toInt()
        const val INFO_LENGTH_MISMATCH = 0xC0000004.toInt()
        const val BUFFER_OVERFLOW = 0x80000005.toInt()
        const val NOT_A_DIRECTORY = 0xC0000103.toInt()
        const val FILE_IS_A_DIRECTORY = 0xC00000BA.toInt()
        const val DIRECTORY_NOT_EMPTY = 0xC0000101.toInt()
        const val WRITE_PROTECTED = 0xC00000A2.toInt()
        const val FS_DRIVER_REQUIRED = 0xC000019C.toInt()
        const val DISK_FULL = 0xC000007F.toInt()
        const val REQUEST_NOT_ACCEPTED = 0xC00000D0.toInt()
    }

    private object Cmd {
        const val NEGOTIATE = 0; const val SESSION_SETUP = 1; const val LOGOFF = 2; const val TREE_CONNECT = 3
        const val TREE_DISCONNECT = 4; const val CREATE = 5; const val CLOSE = 6; const val FLUSH = 7
        const val READ = 8; const val WRITE = 9; const val LOCK = 10; const val IOCTL = 11; const val CANCEL = 12
        const val ECHO = 13; const val QUERY_DIRECTORY = 14; const val CHANGE_NOTIFY = 15
        const val QUERY_INFO = 16; const val SET_INFO = 17; const val OPLOCK_BREAK = 18
    }

    private val supportedDialects = listOf(0x0302, 0x0300, 0x0210, 0x0202)
    private val maxIo = 1024 * 1024

    // ---------------------------------------------------------------- state
    private class Session(val id: Long) {
        val ntlm = NtlmServer()
        var mechTypes: ByteArray? = null
        var user = ""
        var guest = false
        var anonymous = false
        var valid = false
        var sessionKey: ByteArray? = null
        var signingKey: ByteArray? = null
        val trees = ConcurrentHashMap<Int, Boolean>() // treeId -> isIpc
        var nextTree = 1
    }

    private inner class Open(
        val id: Long,
        var file: File,
        val isDir: Boolean,
        val writable: Boolean,
        val sessionId: Long,
    ) {
        var deleteOnClose = false
        var raf: RandomAccessFile? = null
        var rafWritable = false
        var enumEntries: List<Pair<String, File>>? = null
        var enumIndex = 0

        fun raf(write: Boolean): RandomAccessFile {
            val cur = raf
            if (cur != null && (!write || rafWritable)) return cur
            cur?.close()
            val r = RandomAccessFile(file, if (write) "rw" else "r")
            raf = r; rafWritable = write
            return r
        }

        fun close() {
            try { raf?.close() } catch (_: IOException) {}
            raf = null
        }
    }

    private class Resp(val status: Int, val body: ByteArray, val forceSign: Boolean = false)

    // ---------------------------------------------------------------- connection
    private inner class Connection(val sock: Socket) {
        val client: String = sock.inetAddress?.hostAddress ?: "?"
        var dialect = 0
        val sessions = HashMap<Long, Session>()
        val opens = HashMap<Long, Open>()
        var clientSecurityMode = 0
        var clientCaps = 0
        var serverCaps = 0
        var bytesRead = 0L
        var bytesWritten = 0L

        fun run() {
            listener.onLog("SMB-Verbindung von $client")
            try {
                sock.tcpNoDelay = true
                val inp = DataInputStream(sock.getInputStream().buffered(256 * 1024))
                val out = sock.getOutputStream().buffered(256 * 1024)
                while (true) {
                    val type = inp.readUnsignedByte()
                    val len = (inp.readUnsignedByte() shl 16) or (inp.readUnsignedByte() shl 8) or inp.readUnsignedByte()
                    val payload = ByteArray(len)
                    inp.readFully(payload)
                    when (type) {
                        0x81 -> { out.write(byteArrayOf(0x82.toByte(), 0, 0, 0)); out.flush(); continue } // NetBIOS session request
                        0x85 -> continue // keepalive
                        0x00 -> {}
                        else -> continue
                    }
                    val resp = handlePacket(payload) ?: continue
                    send(out, resp)
                }
            } catch (_: EOFException) {
            } catch (_: SocketException) {
            } catch (e: Exception) {
                listener.onLog("SMB-Fehler ($client): ${e.javaClass.simpleName}: ${e.message}")
            } finally {
                opens.values.forEach { finishClose(it) }
                opens.clear()
                sessions.values.forEach { if (it.valid) listener.onSessionCount(activeSessions.decrementAndGet().toInt()) }
                sessions.clear()
                connections -= sock
                try { sock.close() } catch (_: IOException) {}
                listener.onTransfer(client, bytesRead, bytesWritten)
                listener.onLog("SMB-Verbindung beendet: $client")
            }
        }

        fun send(out: OutputStream, data: ByteArray) {
            out.write(byteArrayOf(0, (data.size shr 16).toByte(), (data.size shr 8).toByte(), data.size.toByte()))
            out.write(data)
            out.flush()
        }

        fun handlePacket(p: ByteArray): ByteArray? {
            if (p.size >= 4 && p[0] == 0xFF.toByte() && p[1] == 'S'.code.toByte()) return handleSmb1Negotiate(p)
            if (p.size < 64 || p[0] != 0xFE.toByte() || p[1] != 'S'.code.toByte()) return null

            val out = ByteArrayOutputStream()
            var off = 0
            var prevFileId: Long? = null
            var prevSession = 0L
            var prevTree = 0
            var prevStatus = St.SUCCESS
            val pieces = ArrayList<ByteArray>()
            val signFlags = ArrayList<Pair<Long, Boolean>>()
            while (off < p.size) {
                val next = le32(p, off + 20)
                val end = if (next != 0) off + next else p.size
                if (end > p.size || end - off < 64) break
                val m = p.copyOfRange(off, end)
                val command = le16(m, 12)
                val flags = le32(m, 16)
                val related = (flags and 0x4) != 0
                var sessionId = le64(m, 40)
                var treeId = le32(m, 36)
                if (related) {
                    sessionId = prevSession; treeId = prevTree
                }
                if (command == Cmd.CANCEL) { off = end; if (next == 0) break else continue }
                val r: Resp = if (related && prevStatus < 0 && prevStatus != St.MORE_PROCESSING &&
                    command in setOf(Cmd.CLOSE, Cmd.QUERY_INFO, Cmd.SET_INFO, Cmd.READ, Cmd.WRITE, Cmd.QUERY_DIRECTORY, Cmd.FLUSH, Cmd.IOCTL)
                ) {
                    Resp(prevStatus, errorBody())
                } else {
                    try {
                        val ctx = Ctx(m, sessionId, treeId, if (related) prevFileId else null)
                        val res = dispatch(command, ctx)
                        if (ctx.newFileId != null) prevFileId = ctx.newFileId
                        sessionId = ctx.sessionId
                        treeId = ctx.treeId
                        res
                    } catch (e: SecurityException) {
                        Resp(St.ACCESS_DENIED, errorBody())
                    } catch (e: IOException) {
                        listener.onLog("SMB IO: ${e.message}")
                        Resp(St.ACCESS_DENIED, errorBody())
                    }
                }
                prevStatus = r.status
                if (debug) listener.onLog("cmd=$command status=${"%08x".format(r.status)} len=${r.body.size} related=$related")
                prevSession = sessionId
                prevTree = treeId
                val hdr = buildHeader(m, command, r.status, sessionId, treeId, related)
                pieces += hdr + r.body
                val reqSigned = (flags and 0x8) != 0
                signFlags += sessionId to (reqSigned || r.forceSign)
                if (next == 0) break
                off = end
            }
            if (pieces.isEmpty()) return null
            for (i in pieces.indices) {
                var piece = pieces[i]
                val last = i == pieces.lastIndex
                if (!last) {
                    val pad = (8 - piece.size % 8) % 8
                    piece += ByteArray(pad)
                    put32(piece, 20, piece.size)
                }
                val (sid, wantSign) = signFlags[i]
                val sess = sessions[sid]
                if (wantSign && sess?.signingKey != null && !sess.guest && !sess.anonymous) sign(piece, sess.signingKey!!)
                out.write(piece)
            }
            return out.toByteArray()
        }

        fun buildHeader(req: ByteArray, command: Int, status: Int, sessionId: Long, treeId: Int, related: Boolean): ByteArray {
            val h = ByteArray(64)
            h[0] = 0xFE.toByte(); h[1] = 'S'.code.toByte(); h[2] = 'M'.code.toByte(); h[3] = 'B'.code.toByte()
            put16(h, 4, 64)
            put16(h, 6, le16(req, 6)) // credit charge
            put32(h, 8, status)
            put16(h, 12, command)
            val charge = maxOf(1, le16(req, 6))
            val requested = le16(req, 14)
            put16(h, 14, maxOf(charge, minOf(maxOf(requested, 1), 256)))
            put32(h, 16, 0x1 or (if (related) 0x4 else 0))
            System.arraycopy(req, 24, h, 24, 8) // message id
            System.arraycopy(req, 32, h, 32, 4) // reserved / pid
            put32(h, 36, treeId)
            put64(h, 40, sessionId)
            return h
        }

        fun sign(msg: ByteArray, key: ByteArray) {
            put32(msg, 16, le32(msg, 16) or 0x8)
            for (i in 48 until 64) msg[i] = 0
            val sig = if (dialect >= 0x0300) Crypto.aesCmac(key, msg) else Crypto.hmacSha256(key, msg).copyOf(16)
            System.arraycopy(sig, 0, msg, 48, 16)
        }

        fun verifySignature(msg: ByteArray, key: ByteArray): Boolean {
            val copy = msg.copyOf()
            val orig = msg.copyOfRange(48, 64)
            for (i in 48 until 64) copy[i] = 0
            val sig = if (dialect >= 0x0300) Crypto.aesCmac(key, copy) else Crypto.hmacSha256(key, copy).copyOf(16)
            return sig.contentEquals(orig)
        }

        // SMB1 negotiate -> answer with SMB2 negotiate (multi-protocol negotiate)
        fun handleSmb1Negotiate(p: ByteArray): ByteArray? {
            val s = String(p, Charsets.ISO_8859_1)
            val d = when {
                s.contains("SMB 2.???") -> 0x02FF
                s.contains("SMB 2.002") -> 0x0202
                else -> return null
            }
            dialect = d
            val fake = ByteArray(64)
            val hdr = buildHeader(fake, Cmd.NEGOTIATE, St.SUCCESS, 0, 0, false)
            return hdr + negotiateBody(d)
        }

        fun negotiateBody(d: Int): ByteArray {
            val sec = Spnego.negTokenInit()
            serverCaps = if (d >= 0x0210 && d != 0x02FF) 0x4 else 0 // LARGE_MTU
            val io = if (serverCaps and 0x4 != 0) maxIo else 65536
            val b = Buf()
            b.u16(65); b.u16(0x01); b.u16(d); b.u16(0)
            b.bytes(serverGuid)
            b.u32(serverCaps)
            b.u32(io); b.u32(io); b.u32(io)
            b.u64(SmbTime.now()); b.u64(startTime)
            b.u16(128); b.u16(sec.size); b.u32(0)
            b.bytes(sec)
            return b.toByteArray()
        }

        inner class Ctx(val m: ByteArray, var sessionId: Long, var treeId: Int, val relatedFileId: Long?) {
            var newFileId: Long? = null
            fun fileId(off: Int): Long {
                val persistent = le64(m, off)
                val volatile = le64(m, off + 8)
                return if (persistent == -1L && volatile == -1L && relatedFileId != null) relatedFileId else volatile
            }
        }

        fun dispatch(cmd: Int, c: Ctx): Resp {
            when (cmd) {
                Cmd.NEGOTIATE -> return negotiate(c)
                Cmd.SESSION_SETUP -> return sessionSetup(c)
                Cmd.ECHO -> return Resp(St.SUCCESS, Buf().u16(4).u16(0).toByteArray())
            }
            val sess = sessions[c.sessionId]
            if (sess == null || !sess.valid) return Resp(St.USER_SESSION_DELETED, errorBody())
            val key = sess.signingKey
            if ((le32(c.m, 16) and 0x8) != 0 && key != null && !verifySignature(c.m, key)) {
                return Resp(St.ACCESS_DENIED, errorBody())
            }
            when (cmd) {
                Cmd.LOGOFF -> {
                    sessions.remove(c.sessionId)
                    listener.onSessionCount(activeSessions.decrementAndGet().toInt())
                    return Resp(St.SUCCESS, Buf().u16(4).u16(0).toByteArray())
                }
                Cmd.TREE_CONNECT -> return treeConnect(c, sess)
            }
            val isIpc = sess.trees[c.treeId] ?: return Resp(St.NETWORK_NAME_DELETED, errorBody())
            return when (cmd) {
                Cmd.TREE_DISCONNECT -> { sess.trees.remove(c.treeId); Resp(St.SUCCESS, Buf().u16(4).u16(0).toByteArray()) }
                Cmd.CREATE -> if (isIpc) Resp(St.NAME_NOT_FOUND, errorBody()) else create(c, sess)
                Cmd.CLOSE -> close(c)
                Cmd.FLUSH -> { opens[c.fileId(8)]?.raf?.fd?.sync(); Resp(St.SUCCESS, Buf().u16(4).u16(0).toByteArray()) }
                Cmd.READ -> read(c)
                Cmd.WRITE -> write(c)
                Cmd.LOCK -> Resp(St.SUCCESS, Buf().u16(4).u16(0).toByteArray())
                Cmd.IOCTL -> ioctl(c)
                Cmd.QUERY_DIRECTORY -> queryDirectory(c)
                Cmd.CHANGE_NOTIFY -> Resp(St.NOT_SUPPORTED, errorBody())
                Cmd.QUERY_INFO -> queryInfo(c)
                Cmd.SET_INFO -> setInfo(c)
                Cmd.OPLOCK_BREAK -> Resp(St.INVALID_PARAMETER, errorBody())
                else -> Resp(St.NOT_SUPPORTED, errorBody())
            }
        }

        // ------------------------------------------------------------ NEGOTIATE
        fun negotiate(c: Ctx): Resp {
            val m = c.m
            val count = le16(m, 66)
            clientSecurityMode = le16(m, 68)
            clientCaps = le32(m, 72)
            val offered = (0 until count).mapNotNull { i -> if (100 + i * 2 + 2 <= m.size) le16(m, 100 + i * 2) else null }
            val d = supportedDialects.firstOrNull { it in offered } ?: return Resp(St.NOT_SUPPORTED, errorBody())
            dialect = d
            return Resp(St.SUCCESS, negotiateBody(d))
        }

        // ------------------------------------------------------------ SESSION SETUP
        fun sessionSetup(c: Ctx): Resp {
            val m = c.m
            val secOff = le16(m, 64 + 12)
            val secLen = le16(m, 64 + 14)
            val blob = if (secLen > 0 && secOff + secLen <= m.size) m.copyOfRange(secOff, secOff + secLen) else ByteArray(0)
            val ntlmMsg = Spnego.extractNtlm(blob) ?: return Resp(St.LOGON_FAILURE, errorBody())
            val rawNtlm = blob.size >= 7 && blob[0] == 'N'.code.toByte()
            val type = le32(ntlmMsg, 8)
            val cfg = config
            if (type == 1) {
                val sess = Session(nextSessionId.getAndIncrement())
                if (!rawNtlm) sess.mechTypes = Spnego.mechTypes(blob)
                sessions[sess.id] = sess
                c.sessionId = sess.id
                val chal = sess.ntlm.buildChallenge(ntlmMsg)
                val token = if (rawNtlm) chal else Spnego.negTokenResp(1, chal, true)
                return Resp(St.MORE_PROCESSING, sessionSetupBody(0, token))
            }
            if (type != 3) return Resp(St.LOGON_FAILURE, errorBody())
            val sess = sessions[c.sessionId] ?: return Resp(St.USER_SESSION_DELETED, errorBody())
            val res = sess.ntlm.verify(ntlmMsg, cfg.users.mapKeys { it.key.lowercase() })
            var flags = 0
            when {
                res.authenticated -> {
                    sess.user = res.user
                    sess.sessionKey = res.sessionKey
                    sess.signingKey = res.sessionKey?.let { k ->
                        if (dialect >= 0x0300) Crypto.smb3Kdf(k, "SMB2AESCMAC\u0000".toByteArray(), "SmbSign\u0000".toByteArray()) else k
                    }
                }
                cfg.allowGuest -> {
                    sess.guest = !res.anonymous
                    sess.anonymous = res.anonymous
                    sess.user = if (res.anonymous) "anonymous" else "guest"
                    flags = if (res.anonymous) 0x2 else 0x1
                }
                else -> {
                    sessions.remove(sess.id)
                    listener.onLog("SMB-Login fehlgeschlagen: '${res.user}' von $client")
                    return Resp(St.LOGON_FAILURE, errorBody())
                }
            }
            sess.valid = true
            listener.onSessionCount(activeSessions.incrementAndGet().toInt())
            listener.onLog("SMB-Login: ${sess.user} von $client (Dialekt ${"%04x".format(dialect)})")
            val key = sess.sessionKey
            val mechs = sess.mechTypes
            val mic = if (key != null && mechs != null) sess.ntlm.serverMic(key, mechs) else null
            val token = if (rawNtlm) null else Spnego.negTokenResp(0, null, false, mic)
            val forceSign = res.authenticated // final response is signed so signing-required clients can verify it
            return Resp(St.SUCCESS, sessionSetupBody(flags, token ?: ByteArray(0)), forceSign)
        }

        fun sessionSetupBody(flags: Int, token: ByteArray): ByteArray =
            Buf().u16(9).u16(flags).u16(if (token.isEmpty()) 0 else 72).u16(token.size).bytes(token).toByteArray()

        // ------------------------------------------------------------ TREE
        fun treeConnect(c: Ctx, sess: Session): Resp {
            val m = c.m
            val off = le16(m, 64 + 4); val len = le16(m, 64 + 6)
            val path = String(m, off, len, Charsets.UTF_16LE)
            val share = path.substringAfterLast('\\')
            val isIpc = share.equals("IPC$", true)
            if (!isIpc && !share.equals(config.shareName, true)) {
                listener.onLog("SMB: unbekannte Freigabe '$share'")
                return Resp(St.BAD_NETWORK_NAME, errorBody())
            }
            val tid = sess.nextTree++
            sess.trees[tid] = isIpc
            val h = Buf().u16(16)
            h.u8(if (isIpc) 2 else 1).u8(0)
            h.u32(0x30) // NO_CACHING
            h.u32(0)
            h.u32(if (config.readOnly) 0x001200A9 else 0x001F01FF)
            c.treeId = tid
            return Resp(St.SUCCESS, h.toByteArray())
        }

        // ------------------------------------------------------------ CREATE
        fun create(c: Ctx, sess: Session): Resp {
            val m = c.m
            val b = 64
            val desiredAccess = le32(m, b + 24)
            val disposition = le32(m, b + 36)
            val options = le32(m, b + 40)
            val nameOff = le16(m, b + 44); val nameLen = le16(m, b + 46)
            var name = if (nameLen > 0) String(m, nameOff, nameLen, Charsets.UTF_16LE) else ""
            name = name.trimStart('\\')
            if (name.contains(':')) {
                val stream = name.substringAfter(':')
                name = name.substringBefore(':')
                if (stream.isNotEmpty() && !stream.equals(":\$DATA", true) && !stream.equals("\$DATA", true)) {
                    return Resp(St.NAME_NOT_FOUND, errorBody())
                }
            }
            val f = resolve(name) ?: return Resp(St.NAME_INVALID, errorBody())
            val wantDir = (options and 0x1) != 0
            val wantFile = (options and 0x40) != 0
            val writeAccess = (desiredAccess and (0x2 or 0x4 or 0x10 or 0x100 or 0x10000 or 0x40000000 or 0x10000000 or 0x02000000)) != 0
            val ro = config.readOnly || sess.anonymous
            val exists = f.exists()
            var action = 1
            if (exists && f.isDirectory && wantFile) return Resp(St.FILE_IS_A_DIRECTORY, errorBody())
            if (exists && f.isFile && wantDir) return Resp(St.NOT_A_DIRECTORY, errorBody())
            if (!exists && f.parentFile?.isDirectory != true) return Resp(St.PATH_NOT_FOUND, errorBody())

            fun doCreate(): Int? {
                if (ro) return St.WRITE_PROTECTED
                val ok = if (wantDir) f.mkdir() else try { f.createNewFile() } catch (e: IOException) { false }
                return if (ok) null else St.ACCESS_DENIED
            }
            when (disposition) {
                1 -> if (!exists) return Resp(St.NAME_NOT_FOUND, errorBody())
                2 -> { if (exists) return Resp(St.NAME_COLLISION, errorBody()); doCreate()?.let { return Resp(it, errorBody()) }; action = 2 }
                3 -> if (!exists) { doCreate()?.let { return Resp(it, errorBody()) }; action = 2 }
                4 -> { if (!exists) return Resp(St.NAME_NOT_FOUND, errorBody()); if (ro) return Resp(St.WRITE_PROTECTED, errorBody()); truncate(f); action = 3 }
                0, 5 -> if (exists) { if (ro) return Resp(St.WRITE_PROTECTED, errorBody()); truncate(f); action = if (disposition == 0) 0 else 3 }
                        else { doCreate()?.let { return Resp(it, errorBody()) }; action = 2 }
                else -> return Resp(St.INVALID_PARAMETER, errorBody())
            }
            val open = Open(nextFileId.getAndIncrement(), f, f.isDirectory, writeAccess && !ro, sess.id)
            if ((options and 0x1000) != 0) {
                if (ro) return Resp(St.WRITE_PROTECTED, errorBody())
                open.deleteOnClose = true
            }
            opens[open.id] = open
            c.newFileId = open.id
            if (action == 2) listener.onLog("SMB: ${sess.user} erstellt /${rel(f)}")
            val r = Buf().u16(89).u8(0).u8(0).u32(action)
            times(r, f)
            r.u64(alloc(f)).u64(if (f.isFile) f.length() else 0).u32(attrs(f)).u32(0)
            r.u64(open.id).u64(open.id)
            r.u32(0).u32(0)
            return Resp(St.SUCCESS, r.toByteArray())
        }

        fun truncate(f: File) { if (f.isFile) RandomAccessFile(f, "rw").use { it.setLength(0) } }

        // ------------------------------------------------------------ CLOSE
        fun close(c: Ctx): Resp {
            val id = c.fileId(64 + 8)
            val flags = le16(c.m, 64 + 2)
            val open = opens.remove(id) ?: return Resp(St.FILE_CLOSED, errorBody())
            val f = open.file
            val r = Buf().u16(60).u16(flags).u32(0)
            if ((flags and 1) != 0 && f.exists() && !open.deleteOnClose) {
                times(r, f); r.u64(alloc(f)).u64(if (f.isFile) f.length() else 0).u32(attrs(f))
            } else {
                r.bytes(ByteArray(48)).u32(0)
            }
            finishClose(open)
            return Resp(St.SUCCESS, r.toByteArray())
        }

        fun finishClose(open: Open) {
            open.close()
            if (open.deleteOnClose) {
                val ok = if (open.file.isDirectory) open.file.delete() else open.file.delete()
                if (ok) listener.onLog("SMB: gelöscht /${rel(open.file)}")
            }
        }

        // ------------------------------------------------------------ READ / WRITE
        fun read(c: Ctx): Resp {
            val m = c.m
            val len = le32(m, 64 + 4)
            val offset = le64(m, 64 + 8)
            val open = opens[c.fileId(64 + 16)] ?: return Resp(St.FILE_CLOSED, errorBody())
            if (open.isDir) return Resp(St.INVALID_PARAMETER, errorBody())
            val raf = open.raf(false)
            if (offset >= raf.length()) return Resp(St.END_OF_FILE, errorBody())
            val n = minOf(len.toLong(), raf.length() - offset, maxIo.toLong()).toInt()
            val data = ByteArray(n)
            raf.seek(offset)
            raf.readFully(data)
            bytesRead += n
            val r = Buf().u16(17).u8(80).u8(0).u32(n).u32(0).u32(0).bytes(data)
            return Resp(St.SUCCESS, r.toByteArray())
        }

        fun write(c: Ctx): Resp {
            val m = c.m
            val dataOff = le16(m, 64 + 2)
            val len = le32(m, 64 + 4)
            val offset = le64(m, 64 + 8)
            val open = opens[c.fileId(64 + 16)] ?: return Resp(St.FILE_CLOSED, errorBody())
            if (open.isDir) return Resp(St.INVALID_PARAMETER, errorBody())
            if (config.readOnly || !open.writable) return Resp(St.ACCESS_DENIED, errorBody())
            if (dataOff + len > m.size) return Resp(St.INVALID_PARAMETER, errorBody())
            val raf = open.raf(true)
            try {
                raf.seek(offset)
                raf.write(m, dataOff, len)
            } catch (e: IOException) {
                return Resp(St.DISK_FULL, errorBody())
            }
            bytesWritten += len
            return Resp(St.SUCCESS, Buf().u16(17).u16(0).u32(len).u32(0).u16(0).u16(0).toByteArray())
        }

        // ------------------------------------------------------------ IOCTL
        fun ioctl(c: Ctx): Resp {
            val m = c.m
            val ctl = le32(m, 64 + 4)
            when (ctl) {
                0x00140204 -> { // FSCTL_VALIDATE_NEGOTIATE_INFO
                    val out = Buf().u32(serverCaps).bytes(serverGuid).u16(0x01).u16(dialect).toByteArray()
                    val r = Buf().u16(49).u16(0).u32(ctl)
                    r.u64(-1L).u64(-1L)
                    r.u32(112).u32(0).u32(112).u32(out.size).u32(0).u32(0)
                    r.bytes(out)
                    return Resp(St.SUCCESS, r.toByteArray(), forceSign = true)
                }
                0x00060194 -> return Resp(St.FS_DRIVER_REQUIRED, errorBody()) // DFS referral
                else -> return Resp(St.NOT_SUPPORTED, errorBody())
            }
        }

        // ------------------------------------------------------------ QUERY DIRECTORY
        fun queryDirectory(c: Ctx): Resp {
            val m = c.m
            val cls = m[64 + 2].toInt() and 0xff
            val flags = m[64 + 3].toInt() and 0xff
            val open = opens[c.fileId(64 + 8)] ?: return Resp(St.FILE_CLOSED, errorBody())
            if (!open.isDir) return Resp(St.INVALID_PARAMETER, errorBody())
            val nOff = le16(m, 64 + 24); val nLen = le16(m, 64 + 26)
            val outLen = le32(m, 64 + 28)
            val pattern = if (nLen > 0) String(m, nOff, nLen, Charsets.UTF_16LE) else "*"
            val restart = (flags and (0x1 or 0x10)) != 0
            val single = (flags and 0x2) != 0
            var first = false
            if (open.enumEntries == null || restart) {
                val children = (open.file.listFiles() ?: emptyArray()).sortedBy { it.name.lowercase() }
                val all = listOf("." to open.file, ".." to (open.file.parentFile ?: open.file)) + children.map { it.name to it }
                open.enumEntries = all.filter { wildcard(pattern, it.first) }
                open.enumIndex = 0
                first = true
            }
            val entries = open.enumEntries!!
            if (open.enumIndex >= entries.size) {
                return Resp(if (first && entries.isEmpty()) St.NO_SUCH_FILE else St.NO_MORE_FILES, errorBody())
            }
            val buf = Buf()
            var lastStart = -1
            while (open.enumIndex < entries.size) {
                val (nm, f) = entries[open.enumIndex]
                val e = dirEntry(cls, nm, f) ?: return Resp(St.INVALID_INFO_CLASS, errorBody())
                val pad = (8 - buf.size() % 8) % 8
                if (buf.size() + pad + e.size > outLen) {
                    if (lastStart < 0) return Resp(St.INFO_LENGTH_MISMATCH, errorBody())
                    break
                }
                if (lastStart >= 0) { buf.bytes(ByteArray(pad)); buf.patch32(lastStart, buf.size() - lastStart) }
                lastStart = buf.size()
                buf.bytes(e)
                open.enumIndex++
                if (single) break
            }
            val data = buf.toByteArray()
            return Resp(St.SUCCESS, Buf().u16(9).u16(72).u32(data.size).bytes(data).toByteArray())
        }

        fun dirEntry(cls: Int, name: String, f: File): ByteArray? {
            val nm = name.toByteArray(Charsets.UTF_16LE)
            val b = Buf()
            if (cls == 12) { // FileNamesInformation
                return b.u32(0).u32(0).u32(nm.size).bytes(nm).toByteArray()
            }
            b.u32(0).u32(0)
            times(b, f)
            b.u64(if (f.isFile) f.length() else 0).u64(alloc(f)).u32(attrs(f)).u32(nm.size)
            when (cls) {
                1 -> {}
                2 -> b.u32(0)
                3 -> b.u32(0).u8(0).u8(0).bytes(ByteArray(24))
                37 -> b.u32(0).u8(0).u8(0).bytes(ByteArray(24)).u16(0).u64(fileIndex(f))
                38 -> b.u32(0).u32(0).u64(fileIndex(f))
                else -> return null
            }
            b.bytes(nm)
            return b.toByteArray()
        }

        // ------------------------------------------------------------ QUERY INFO
        fun queryInfo(c: Ctx): Resp {
            val m = c.m
            val infoType = m[64 + 2].toInt() and 0xff
            val cls = m[64 + 3].toInt() and 0xff
            val outLen = le32(m, 64 + 4)
            val open = opens[c.fileId(64 + 24)] ?: return Resp(St.FILE_CLOSED, errorBody())
            val f = open.file
            val data: ByteArray = when (infoType) {
                1 -> fileInfo(cls, f, open) ?: return Resp(St.INVALID_INFO_CLASS, errorBody())
                2 -> fsInfo(cls) ?: return Resp(St.INVALID_INFO_CLASS, errorBody())
                3 -> securityDescriptor()
                else -> return Resp(St.NOT_SUPPORTED, errorBody())
            }
            if (data.size > outLen) {
                if (infoType == 3) {
                    val e = Buf().u16(9).u8(0).u8(0).u32(4).u32(data.size).toByteArray()
                    return Resp(0xC0000023.toInt(), e)
                }
                val cut = data.copyOf(outLen)
                return Resp(St.BUFFER_OVERFLOW, Buf().u16(9).u16(72).u32(cut.size).bytes(cut).toByteArray())
            }
            return Resp(St.SUCCESS, Buf().u16(9).u16(72).u32(data.size).bytes(data).toByteArray())
        }

        fun fileInfo(cls: Int, f: File, open: Open): ByteArray? {
            val b = Buf()
            val size = if (f.isFile) f.length() else 0
            when (cls) {
                4 -> { times(b, f); b.u32(attrs(f)).u32(0) }
                5 -> b.u64(alloc(f)).u64(size).u32(1).u8(if (open.deleteOnClose) 1 else 0).u8(if (f.isDirectory) 1 else 0).u16(0)
                6 -> b.u64(fileIndex(f))
                7 -> b.u32(0)
                8 -> b.u32(0x001F01FF)
                14 -> b.u64(0)
                16 -> b.u32(0)
                17 -> b.u32(0)
                18 -> {
                    times(b, f); b.u32(attrs(f)).u32(0)
                    b.u64(alloc(f)).u64(size).u32(1).u8(if (open.deleteOnClose) 1 else 0).u8(if (f.isDirectory) 1 else 0).u16(0)
                    b.u64(fileIndex(f)).u32(0).u32(0x001F01FF).u64(0).u32(0).u32(0)
                    val nm = ("\\" + rel(f).replace('/', '\\')).toByteArray(Charsets.UTF_16LE)
                    b.u32(nm.size).bytes(nm)
                }
                21 -> { val nm = rel(f).substringAfterLast('/').toByteArray(Charsets.UTF_16LE); b.u32(nm.size).bytes(nm) }
                22 -> {
                    if (f.isDirectory) return ByteArray(0)
                    val nm = "::\$DATA".toByteArray(Charsets.UTF_16LE)
                    b.u32(0).u32(nm.size).u64(size).u64(alloc(f)).bytes(nm)
                }
                28 -> b.u64(size).u16(0).u8(0).u8(0).u8(0).bytes(ByteArray(3))
                34 -> { times(b, f); b.u64(alloc(f)).u64(size).u32(attrs(f)).u32(0) }
                35 -> b.u32(attrs(f)).u32(0)
                else -> return null
            }
            return b.toByteArray()
        }

        fun fsInfo(cls: Int): ByteArray? {
            val root = config.root
            val b = Buf()
            val unit = 4096L
            val total = root.totalSpace / unit
            val free = root.usableSpace / unit
            when (cls) {
                1 -> { val lbl = config.shareName.toByteArray(Charsets.UTF_16LE); b.u64(startTime).u32(0x50415031).u32(lbl.size).u8(0).u8(0).bytes(lbl) }
                3 -> b.u64(total).u64(free).u32(8).u32(512)
                4 -> b.u32(0x07).u32(0x20)
                5 -> { val n = "NTFS".toByteArray(Charsets.UTF_16LE); b.u32(0x00000003 or 0x00000004 or 0x00000040).u32(255).u32(n.size).bytes(n) }
                7 -> b.u64(total).u64(free).u64(free).u32(8).u32(512)
                8 -> b.bytes(ByteArray(64))
                11 -> b.u32(512).u32(512).u32(512).u32(512).u32(0x3).u32(0).u32(0)
                else -> return null
            }
            return b.toByteArray()
        }

        fun securityDescriptor(): ByteArray {
            // Owner/Group: Everyone (S-1-1-0); DACL: Everyone full control.
            val sid = byteArrayOf(1, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0)
            val ace = Buf().u8(0).u8(3).u16(4 + 4 + sid.size).u32(0x001F01FF).bytes(sid).toByteArray()
            val acl = Buf().u8(2).u8(0).u16(8 + ace.size).u16(1).u16(0).bytes(ace).toByteArray()
            val b = Buf().u8(1).u8(0).u16(0x8004)
            val ownerOff = 20; val groupOff = ownerOff + sid.size; val daclOff = groupOff + sid.size
            b.u32(ownerOff).u32(groupOff).u32(0).u32(daclOff)
            b.bytes(sid).bytes(sid).bytes(acl)
            return b.toByteArray()
        }

        // ------------------------------------------------------------ SET INFO
        fun setInfo(c: Ctx): Resp {
            val m = c.m
            val infoType = m[64 + 2].toInt() and 0xff
            val cls = m[64 + 3].toInt() and 0xff
            val len = le32(m, 64 + 4)
            val off = le16(m, 64 + 8)
            val open = opens[c.fileId(64 + 16)] ?: return Resp(St.FILE_CLOSED, errorBody())
            val ok = Resp(St.SUCCESS, Buf().u16(2).toByteArray())
            if (infoType != 1) return ok // security / quota: accept silently
            if (config.readOnly) return Resp(St.WRITE_PROTECTED, errorBody())
            if (off + len > m.size) return Resp(St.INVALID_PARAMETER, errorBody())
            val f = open.file
            when (cls) {
                4 -> { // basic: last write time
                    val lw = le64(m, off + 16)
                    if (lw != 0L && lw != -1L) f.setLastModified(SmbTime.toMillis(lw))
                }
                10 -> { // rename
                    val replace = m[off] != 0.toByte()
                    val nLen = le32(m, off + 16)
                    val target = String(m, off + 20, nLen, Charsets.UTF_16LE).trimStart('\\')
                    val dst = resolve(target) ?: return Resp(St.NAME_INVALID, errorBody())
                    if (dst.exists() && dst.canonicalPath != f.canonicalPath) {
                        if (!replace || dst.isDirectory) return Resp(St.NAME_COLLISION, errorBody())
                        dst.delete()
                    }
                    open.close()
                    if (!f.renameTo(dst)) return Resp(St.ACCESS_DENIED, errorBody())
                    listener.onLog("SMB: umbenannt /${rel(f)} -> /${rel(dst)}")
                    open.file = dst
                }
                13, 64 -> { // disposition (ex)
                    val del = if (cls == 13) m[off] != 0.toByte() else (le32(m, off) and 1) != 0
                    if (del && f.isDirectory && (f.list()?.isNotEmpty() == true)) return Resp(St.DIRECTORY_NOT_EMPTY, errorBody())
                    open.deleteOnClose = del
                }
                19 -> {}
                20 -> { val eof = le64(m, off); open.raf(true).setLength(eof) }
                14 -> {}
                else -> return Resp(St.INVALID_INFO_CLASS, errorBody())
            }
            return ok
        }

        // ------------------------------------------------------------ helpers
        fun resolve(name: String): File? {
            val root = config.root.canonicalFile
            if (name.isEmpty()) return root
            val parts = name.split('\\', '/').filter { it.isNotEmpty() }
            if (parts.any { it == ".." || it == "." }) return null
            var cur = root
            for (p in parts) {
                val exact = File(cur, p)
                cur = if (exact.exists()) exact else
                    cur.listFiles()?.firstOrNull { it.name.equals(p, ignoreCase = true) } ?: exact
            }
            return if (cur.canonicalPath.startsWith(root.path)) cur else null
        }

        fun rel(f: File): String = f.absolutePath.removePrefix(config.root.canonicalFile.absolutePath).trimStart('/')
    }

    private fun wildcard(pattern: String, name: String): Boolean {
        if (pattern == "*" || pattern == "*.*" || pattern.isEmpty()) return true
        val p = pattern.replace('<', '*').replace('>', '?').replace('"', '.')
        val rx = buildString {
            append("(?i)")
            p.forEach { ch ->
                when (ch) {
                    '*' -> append(".*"); '?' -> append(".")
                    else -> append(Regex.escape(ch.toString()))
                }
            }
        }
        return Regex(rx).matches(name)
    }

    private fun times(b: Buf, f: File) {
        val t = SmbTime.fromMillis(if (f.exists()) f.lastModified() else System.currentTimeMillis())
        b.u64(t).u64(t).u64(t).u64(t)
    }

    private fun alloc(f: File): Long = if (f.isFile) (f.length() + 4095) / 4096 * 4096 else 0
    private fun attrs(f: File): Int {
        var a = if (f.isDirectory) 0x10 else 0x20
        if (config.readOnly && !f.isDirectory) a = a or 0x1
        return a
    }
    private fun fileIndex(f: File): Long = f.absolutePath.hashCode().toLong() and 0x7fffffffL

    private fun errorBody() = byteArrayOf(9, 0, 0, 0, 0, 0, 0, 0, 0)

    // ---------------------------------------------------------------- byte helpers
    class Buf {
        private val o = ByteArrayOutputStream()
        fun size() = o.size()
        fun u8(v: Int) = apply { o.write(v and 0xff) }
        fun u16(v: Int) = apply { o.write(v and 0xff); o.write((v shr 8) and 0xff) }
        fun u32(v: Int) = apply { u16(v and 0xffff); u16((v ushr 16) and 0xffff) }
        fun u64(v: Long) = apply { u32(v.toInt()); u32((v ushr 32).toInt()) }
        fun bytes(b: ByteArray) = apply { o.write(b) }
        private var patches = ArrayList<Pair<Int, Int>>()
        fun patch32(pos: Int, v: Int) { patches += pos to v }
        fun toByteArray(): ByteArray {
            val a = o.toByteArray()
            patches.forEach { (p, v) -> put32(a, p, v) }
            return a
        }
    }
}

internal fun le16(b: ByteArray, o: Int) = (b[o].toInt() and 0xff) or ((b[o + 1].toInt() and 0xff) shl 8)
internal fun le32(b: ByteArray, o: Int) = le16(b, o) or (le16(b, o + 2) shl 16)
internal fun le64(b: ByteArray, o: Int) = (le32(b, o).toLong() and 0xffffffffL) or (le32(b, o + 4).toLong() shl 32)
internal fun put16(b: ByteArray, o: Int, v: Int) { b[o] = v.toByte(); b[o + 1] = (v shr 8).toByte() }
internal fun put32(b: ByteArray, o: Int, v: Int) { put16(b, o, v); put16(b, o + 2, v ushr 16) }
internal fun put64(b: ByteArray, o: Int, v: Long) { put32(b, o, v.toInt()); put32(b, o + 4, (v ushr 32).toInt()) }
