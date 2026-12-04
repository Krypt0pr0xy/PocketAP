package com.pocketap.files

import java.io.BufferedInputStream
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Base64
import java.util.Date
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap

/**
 * Tiny browser-based file sharing server (works on every device incl. iPhones, no app needed).
 * Also serves the proxy auto-config file (/proxy.pac) for internet sharing.
 */
class HttpFileServer(
    @Volatile var root: File,
    private val log: (String) -> Unit = {},
) {
    @Volatile var readOnly = false
    @Volatile var credentials: Pair<String, String>? = null
    @Volatile var pac: String = ""
    @Volatile var clientFilter: (String) -> Boolean = { true }
    @Volatile var onTransfer: (String, Long, Long) -> Unit = { _, _, _ -> }

    private var server: ServerSocket? = null
    private val sockets = ConcurrentHashMap.newKeySet<Socket>()
    val port: Int get() = server?.localPort ?: -1

    fun start(port: Int, bind: String? = null) {
        val ss = ServerSocket()
        ss.reuseAddress = true
        ss.bind(if (bind != null) InetSocketAddress(bind, port) else InetSocketAddress(port))
        server = ss
        log("Web-Dateiserver läuft auf Port ${ss.localPort}")
        Thread({
            while (!ss.isClosed) {
                val s = try { ss.accept() } catch (e: IOException) { break }
                val ip = s.inetAddress.hostAddress ?: ""
                if (!clientFilter(ip)) { s.close(); continue }
                sockets += s
                Thread({ serve(s, ip) }, "http").apply { isDaemon = true }.start()
            }
        }, "http-accept").apply { isDaemon = true }.start()
    }

    fun stop() {
        try { server?.close() } catch (_: IOException) {}
        server = null
        sockets.forEach { try { it.close() } catch (_: IOException) {} }
        sockets.clear()
    }

    private class Req(val method: String, val path: String, val query: Map<String, String>, val headers: Map<String, String>)

    private fun serve(s: Socket, ip: String) {
        try {
            s.soTimeout = 60_000
            val inp = BufferedInputStream(s.getInputStream())
            val out = s.getOutputStream()
            while (true) {
                val req = readRequest(inp) ?: break
                val keep = handle(req, inp, out, ip)
                out.flush()
                if (!keep || req.headers["connection"]?.equals("close", true) == true) break
            }
        } catch (_: IOException) {
        } finally {
            try { s.close() } catch (_: IOException) {}
            sockets -= s
        }
    }

    private fun readRequest(inp: InputStream): Req? {
        val line = readLine(inp) ?: return null
        val parts = line.split(" ")
        if (parts.size < 2) return null
        val headers = HashMap<String, String>()
        while (true) {
            val h = readLine(inp) ?: return null
            if (h.isEmpty()) break
            headers[h.substringBefore(':').trim().lowercase()] = h.substringAfter(':').trim()
        }
        val rawPath = parts[1].substringBefore('?')
        val query = parts[1].substringAfter('?', "").split('&').filter { it.contains('=') }
            .associate { dec(it.substringBefore('=')) to dec(it.substringAfter('=')) }
        return Req(parts[0].uppercase(), dec(rawPath), query, headers)
    }

    private fun readLine(inp: InputStream): String? {
        val sb = StringBuilder()
        while (true) {
            val c = inp.read()
            if (c < 0) return if (sb.isEmpty()) null else sb.toString()
            if (c == '\n'.code) return sb.toString().trimEnd('\r')
            sb.append(c.toChar())
            if (sb.length > 16384) return null
        }
    }

    private fun handle(r: Req, inp: InputStream, out: OutputStream, ip: String): Boolean {
        if (r.path == "/proxy.pac" || r.path == "/wpad.dat") {
            send(out, 200, "application/x-ns-proxy-autoconfig", pac.toByteArray()); return true
        }
        val cred = credentials
        if (cred != null) {
            val auth = r.headers["authorization"]
            val ok = auth?.startsWith("Basic ") == true && try {
                String(Base64.getDecoder().decode(auth.removePrefix("Basic "))) == "${cred.first}:${cred.second}"
            } catch (e: IllegalArgumentException) { false }
            if (!ok) {
                drain(r, inp)
                send(out, 401, "text/plain", "Login erforderlich".toByteArray(), "WWW-Authenticate: Basic realm=\"PocketAP\"\r\n")
                return true
            }
        }
        val rel = r.path.removePrefix("/f").trim('/')
        when {
            r.method == "GET" && r.path == "/" -> { send(out, 200, "text/html; charset=utf-8", page(r.query["p"] ?: "").toByteArray()); return true }
            r.method == "GET" && r.path.startsWith("/f/") -> {
                val f = resolve(rel) ?: return notFound(out)
                if (!f.isFile) return notFound(out)
                download(f, r, out); onTransfer(ip, f.length(), 0); return true
            }
            r.method == "PUT" && r.path.startsWith("/f/") -> {
                if (readOnly) { drain(r, inp); send(out, 403, "text/plain", "Nur lesen".toByteArray()); return true }
                val f = resolve(rel) ?: run { drain(r, inp); return notFound(out) }
                f.parentFile?.mkdirs()
                val len = r.headers["content-length"]?.toLongOrNull() ?: run { send(out, 411, "text/plain", ByteArray(0)); return false }
                FileOutputStream(f).use { fo -> copy(inp, fo, len) }
                log("Web-Upload von $ip: /$rel (${len / 1024} KB)")
                onTransfer(ip, 0, len)
                send(out, 201, "text/plain", "OK".toByteArray()); return true
            }
            r.method == "DELETE" && r.path.startsWith("/f/") -> {
                if (readOnly) { send(out, 403, "text/plain", ByteArray(0)); return true }
                val f = resolve(rel) ?: return notFound(out)
                val ok = if (f.isDirectory) f.deleteRecursively() else f.delete()
                if (ok) log("Web: gelöscht /$rel von $ip")
                send(out, if (ok) 200 else 500, "text/plain", ByteArray(0)); return true
            }
            r.method == "POST" && r.path == "/mkdir" -> {
                if (readOnly) { send(out, 403, "text/plain", ByteArray(0)); return true }
                val f = resolve((r.query["p"] ?: "").trim('/')) ?: return notFound(out)
                f.mkdirs(); send(out, 201, "text/plain", ByteArray(0)); return true
            }
        }
        drain(r, inp)
        return notFound(out)
    }

    private fun drain(r: Req, inp: InputStream) {
        val len = r.headers["content-length"]?.toLongOrNull() ?: return
        copy(inp, object : OutputStream() {
            override fun write(b: Int) {}
            override fun write(b: ByteArray, off: Int, len: Int) {}
        }, len)
    }

    private fun notFound(out: OutputStream): Boolean { send(out, 404, "text/plain", "Nicht gefunden".toByteArray()); return true }

    private fun download(f: File, r: Req, out: OutputStream) {
        val total = f.length()
        var start = 0L; var end = total - 1
        val range = r.headers["range"]
        var status = 200
        if (range != null && range.startsWith("bytes=")) {
            val spec = range.removePrefix("bytes=").substringBefore(',')
            val a = spec.substringBefore('-').toLongOrNull()
            val b = spec.substringAfter('-').toLongOrNull()
            if (a != null) { start = a; if (b != null) end = minOf(b, total - 1) } else if (b != null) start = maxOf(0, total - b)
            status = 206
        }
        val len = maxOf(0, end - start + 1)
        val mime = mimeOf(f.name)
        val extra = StringBuilder("Accept-Ranges: bytes\r\n")
        if (status == 206) extra.append("Content-Range: bytes $start-$end/$total\r\n")
        if (r.query["dl"] != null) extra.append("Content-Disposition: attachment; filename*=UTF-8''${enc(f.name)}\r\n")
        header(out, status, mime, len, extra.toString())
        if (r.method == "HEAD") return
        FileInputStream(f).use { fi ->
            fi.skip(start)
            copy(fi, out, len)
        }
    }

    private fun copy(i: InputStream, o: OutputStream, len: Long) {
        val buf = ByteArray(64 * 1024)
        var left = len
        while (left > 0) {
            val n = i.read(buf, 0, minOf(buf.size.toLong(), left).toInt())
            if (n < 0) throw IOException("unexpected EOF")
            o.write(buf, 0, n); left -= n
        }
    }

    private fun header(out: OutputStream, code: Int, type: String, len: Long, extra: String = "") {
        val msg = when (code) { 200 -> "OK"; 201 -> "Created"; 206 -> "Partial Content"; 401 -> "Unauthorized"; 403 -> "Forbidden"; 404 -> "Not Found"; 411 -> "Length Required"; else -> "Error" }
        out.write("HTTP/1.1 $code $msg\r\nContent-Type: $type\r\nContent-Length: $len\r\nCache-Control: no-store\r\n$extra\r\n".toByteArray())
    }

    private fun send(out: OutputStream, code: Int, type: String, body: ByteArray, extra: String = "") {
        header(out, code, type, body.size.toLong(), extra); out.write(body)
    }

    private fun resolve(rel: String): File? {
        val base = root.canonicalFile
        if (rel.split('/').any { it == ".." }) return null
        val f = File(base, rel).canonicalFile
        return if (f.path == base.path || f.path.startsWith(base.path + File.separator)) f else null
    }

    private fun page(p: String): String {
        val dir = resolve(p.trim('/')) ?: root
        val relDir = dir.canonicalPath.removePrefix(root.canonicalPath).trim('/')
        val items = (dir.listFiles() ?: emptyArray()).sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() }))
        val fmt = SimpleDateFormat("dd.MM.yyyy HH:mm", Locale.GERMANY)
        val rows = StringBuilder()
        if (relDir.isNotEmpty()) rows.append("<tr><td colspan=3><a href=\"/?p=${enc(relDir.substringBeforeLast('/', ""))}\">⬆ ..</a></td></tr>")
        for (f in items) {
            val rp = if (relDir.isEmpty()) f.name else "$relDir/${f.name}"
            val name = esc(f.name)
            if (f.isDirectory) {
                rows.append("<tr><td>📁 <a href=\"/?p=${enc(rp)}\">$name</a></td><td></td><td>${del(rp)}</td></tr>")
            } else {
                val url = "/f/" + rp.split('/').joinToString("/") { enc(it) }
                val thumb = if (mimeOf(f.name).startsWith("image/")) "<img loading=lazy src=\"$url\">" else "📄"
                rows.append("<tr><td>$thumb <a href=\"$url\">$name</a><br><small>${size(f.length())} · ${fmt.format(Date(f.lastModified()))}</small></td>")
                rows.append("<td><a href=\"$url?dl=1\">⬇</a></td><td>${del(rp)}</td></tr>")
            }
        }
        val upload = if (readOnly) "" else """
            <div class=bar><label class=btn>⬆ Dateien hochladen<input type=file multiple hidden onchange="up(this.files)"></label>
            <button class=btn onclick="mk()">＋ Ordner</button></div><div id=st></div>"""
        return """<!DOCTYPE html><html lang=de><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>PocketAP Dateien</title><style>
body{font-family:system-ui,sans-serif;margin:0;background:#0f1419;color:#e6e6e6}header{padding:16px;background:#1b2530;font-size:20px}
main{padding:12px;max-width:900px;margin:auto}table{width:100%;border-collapse:collapse}td{padding:10px 6px;border-bottom:1px solid #263240;vertical-align:middle}
a{color:#7cc4ff;text-decoration:none}img{width:48px;height:48px;object-fit:cover;border-radius:6px;vertical-align:middle;margin-right:6px}
.btn{display:inline-block;background:#2b7fd1;color:#fff;border:0;border-radius:8px;padding:10px 14px;margin:4px;font-size:15px;cursor:pointer}
small{color:#8a99a8}.bar{margin:8px 0}#st{color:#9fd49f}.x{color:#ff8080;cursor:pointer}</style></head><body>
<header>📡 PocketAP · /${esc(relDir)}</header><main>$upload<table>$rows</table></main>
<script>
const dir=${jsStr(relDir)};
function path(n){return '/f/'+(dir?dir.split('/').map(encodeURIComponent).join('/')+'/':'')+encodeURIComponent(n)}
async function up(files){const st=document.getElementById('st');let i=0;for(const f of files){i++;st.textContent='Lade hoch '+i+'/'+files.length+': '+f.name;
 const r=await fetch(path(f.name),{method:'PUT',body:f});if(!r.ok){st.textContent='Fehler bei '+f.name;return}}location.reload()}
async function mk(){const n=prompt('Ordnername');if(!n)return;await fetch('/mkdir?p='+encodeURIComponent((dir?dir+'/':'')+n),{method:'POST'});location.reload()}
async function rm(p){if(!confirm('Löschen: '+p+'?'))return;await fetch('/f/'+p.split('/').map(encodeURIComponent).join('/'),{method:'DELETE'});location.reload()}
</script></body></html>"""
    }

    private fun del(rp: String) = if (readOnly) "" else "<span class=x onclick='rm(${jsStr(rp).replace("'", "\\u0027")})'>✕</span>"
    private fun jsStr(s: String) = "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"").replace("<", "\\u003c") + "\""
    private fun esc(s: String) = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;")
    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8").replace("+", "%20")
    private fun dec(s: String) = try { URLDecoder.decode(s.replace("+", "%2B"), "UTF-8") } catch (e: Exception) { s }
    private fun size(b: Long) = when { b < 1024 -> "$b B"; b < 1 shl 20 -> "${b / 1024} KB"; b < 1 shl 30 -> "%.1f MB".format(b / 1048576.0); else -> "%.2f GB".format(b / 1073741824.0) }

    companion object {
        fun mimeOf(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
            "jpg", "jpeg" -> "image/jpeg"; "png" -> "image/png"; "gif" -> "image/gif"; "webp" -> "image/webp"; "heic" -> "image/heic"
            "mp4" -> "video/mp4"; "mov" -> "video/quicktime"; "mkv" -> "video/x-matroska"; "mp3" -> "audio/mpeg"
            "pdf" -> "application/pdf"; "txt", "log" -> "text/plain; charset=utf-8"; "html", "htm" -> "text/html"
            "zip" -> "application/zip"; "json" -> "application/json"
            else -> "application/octet-stream"
        }
    }
}
