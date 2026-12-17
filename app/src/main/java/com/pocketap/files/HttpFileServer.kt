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
import org.json.JSONArray
import org.json.JSONObject

/**
 * Tiny browser-based file sharing server (works on every device incl. iPhones, no app needed).
 * Serves the PocketAP web GUI (same as the Linux edition, from the app's assets) with its JSON API
 * for the file manager, the legacy /f/ paths (HTTP Basic auth, for scripts) and the proxy
 * auto-config file (/proxy.pac) for internet sharing.
 */
/** Thrown by a [WebBackend]: HTTP status and message for the web GUI. */
class WebError(val code: Int, msg: String) : Exception(msg)

/**
 * Admin part of the web API (status, settings, users, mesh …), see service/WebAdmin.kt.
 * Roles: "admin", "user" (own account: files + own LXMF chats), "files" (share user / no login).
 */
interface WebBackend {
    /** Role for admin or a user account, or null (then the share user is tried). */
    fun login(user: String, password: String): String?
    fun userExists(name: String): Boolean
    fun features(): JSONObject
    /** Answer for [method] [path] or null if unknown; throws [WebError]. */
    fun handle(role: String, user: String, method: String, path: String, query: Map<String, String>, body: String): JSONObject?
}

class HttpFileServer(
    @Volatile var root: File,
    private val log: (String) -> Unit = {},
) {
    @Volatile var readOnly = false
    /** Share user + password (null: no login for files). A change logs out the browsers of the share user. */
    @Volatile var credentials: Pair<String, String>? = null
        set(v) { if (v != field) sessions.entries.removeIf { it.value.role == "files" }; field = v }
    @Volatile var backend: WebBackend? = null
    @Volatile var pac: String = ""
    @Volatile var clientFilter: (String) -> Boolean = { true }
    @Volatile var onTransfer: (String, Long, Long) -> Unit = { _, _, _ -> }
    /** Web GUI files (index.html, app.js, …) or null: then the simple built-in page is served. */
    @Volatile var assets: ((String) -> ByteArray?)? = null
    @Volatile var version: String = ""
    @Volatile var theme: Pair<String, String> = "STANDARD" to "SYSTEM"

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

    private fun cookieToken(r: Req): String? =
        r.headers["cookie"]?.split(';')?.map { it.trim() }?.firstOrNull { it.startsWith("pa=") }?.removePrefix("pa=")

    /** Constant-time comparison (no timing hints about the password). */
    private fun same(a: String, b: String) = java.security.MessageDigest.isEqual(a.toByteArray(), b.toByteArray())

    /** (role, user) of the request's session, or null. */
    private fun session(r: Req): Pair<String, String>? {
        val tok = cookieToken(r) ?: return null
        val s = sessions[tok] ?: return null
        if (s.exp < System.currentTimeMillis() || (s.role == "user" && backend?.userExists(s.user) != true)) {
            sessions.remove(tok); return null
        }
        return s.role to s.user
    }

    /** Role and user for the API: session, else "files" when no login is needed. */
    private fun who(r: Req): Pair<String, String>? = session(r) ?: if (credentials == null) "files" to "" else null

    private fun authorized(r: Req): Boolean {
        val cred = credentials ?: return true
        if (session(r) != null) return true
        val auth = r.headers["authorization"]
        return auth?.startsWith("Basic ") == true && try {
            same(String(Base64.getDecoder().decode(auth.removePrefix("Basic "))), "${cred.first}:${cred.second}")
        } catch (e: IllegalArgumentException) { false }
    }

    private fun handle(r: Req, inp: InputStream, out: OutputStream, ip: String): Boolean {
        if (r.path == "/proxy.pac" || r.path == "/wpad.dat") {
            send(out, 200, "application/x-ns-proxy-autoconfig", pac.toByteArray()); return true
        }
        if (r.path.startsWith("/api/")) return api(r, inp, out, ip)
        val gui = assets
        if (gui != null && r.method == "GET" && !r.path.startsWith("/f/")) {
            val name = r.path.trim('/').ifEmpty { "index.html" }
            val body = if (name.split('/').any { it == ".." || it.isEmpty() }) null else gui(name)
            val (n, b) = if (body != null) name to body else "index.html" to (gui("index.html") ?: ByteArray(0))
            send(out, 200, staticMime(n), b, "Content-Security-Policy: default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'\r\n" +
                "X-Content-Type-Options: nosniff\r\nX-Frame-Options: DENY\r\n")
            return true
        }
        val cred = credentials
        if (cred != null) {
            val ok = authorized(r)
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

    // ------------------------------------------------------------------ JSON API (web GUI)
    private class ApiError(val code: Int, msg: String) : Exception(msg)

    private fun api(r: Req, inp: InputStream, out: OutputStream, ip: String): Boolean {
        var bodyRead = false
        try {
            val get = r.method == "GET" || r.method == "HEAD"
            if (!get && r.headers["x-pocketap"] != "1") throw ApiError(403, "Header X-PocketAP fehlt")
            val res: JSONObject? = when (r.method to r.path) {
                "GET" to "/api/info" -> JSONObject().put("platform", "android").put("version", version).put("name", "PocketAP")
                    .put("defaultUser", if (backend != null) "admin" else credentials?.first ?: "")
                    .put("features", backend?.features() ?: JSONObject().put("ap", false).put("smb", true).put("rtl", false).put("mesh", false)
                        .put("proxy", true).put("update", false).put("scan", false).put("dnsFilter", true))
                "GET" to "/api/me" -> who(r).let { w ->
                    JSONObject().put("role", w?.first ?: JSONObject.NULL).put("user", if (w?.first == "admin") "admin" else w?.second ?: "")
                        .put("webAuth", credentials != null).put("theme", theme.first).put("themeMode", theme.second)
                }
                "POST" to "/api/login" -> {
                    val j = JSONObject(readBody(r, inp, 64 * 1024)); bodyRead = true
                    val user = j.optString("user"); val pw = j.optString("password")
                    val cred = credentials
                    val role = backend?.login(user, pw)
                        ?: if (cred == null || (same(user, cred.first) and same(pw, cred.second))) "files" else null
                    if (role == null) {
                        Thread.sleep(1000)
                        log("Web-Anmeldung fehlgeschlagen von $ip")
                        throw ApiError(401, "Benutzer oder Passwort falsch")
                    }
                    val name = if (role == "user") user else ""
                    val now = System.currentTimeMillis()
                    sessions.entries.removeIf { it.value.exp < now }
                    val tok = ByteArray(24).also { java.security.SecureRandom().nextBytes(it) }
                        .let { Base64.getUrlEncoder().withoutPadding().encodeToString(it) }
                    sessions[tok] = Session(role, name, now + 12 * 3600_000L)
                    sendJson(out, 200, JSONObject().put("role", role).put("user", name),
                        "Set-Cookie: pa=$tok; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200\r\n")
                    return true
                }
                "POST" to "/api/logout" -> {
                    drain(r, inp); bodyRead = true
                    cookieToken(r)?.let { sessions.remove(it) }  // invalid at once, not only in this browser
                    sendJson(out, 200, JSONObject().put("ok", true), "Set-Cookie: pa=; Path=/; Max-Age=0; SameSite=Strict\r\n")
                    return true
                }
                else -> null
            }
            if (res != null) { if (!get) drain(r, inp); sendJson(out, 200, res); return true }
            val (role, user) = who(r) ?: throw ApiError(401, "Anmeldung nötig")
            val rel = (r.query["path"] ?: "").trim('/')
            val ro = readOnly && role != "admin"
            when (r.method to r.path) {
                "GET" to "/api/files" -> {
                    val d = resolve(rel) ?: throw ApiError(403, "ausserhalb der Freigabe")
                    if (!d.isDirectory) throw ApiError(404, "nicht gefunden")
                    val arr = JSONArray()
                    (d.listFiles() ?: emptyArray()).filter { !it.name.startsWith(".") }
                        .sortedWith(compareBy({ !it.isDirectory }, { it.name.lowercase() })).forEach {
                            arr.put(JSONObject().put("name", it.name).put("dir", it.isDirectory).put("size", it.length()).put("mtime", it.lastModified() / 1000))
                        }
                    val base = root.canonicalFile
                    sendJson(out, 200, JSONObject().put("path", d.canonicalPath.removePrefix(base.path).trim('/')).put("files", arr)
                        .put("readOnly", ro).put("free", base.usableSpace).put("total", base.totalSpace))
                }
                "GET" to "/api/file", "HEAD" to "/api/file" -> {
                    val f = resolve(rel) ?: throw ApiError(403, "ausserhalb der Freigabe")
                    if (!f.isFile) throw ApiError(404, "nicht gefunden")
                    download(f, Req(r.method, r.path, mapOf("dl" to "1"), r.headers), out) // always attachment: no uploaded HTML runs in our origin
                    onTransfer(ip, f.length(), 0)
                }
                "PUT" to "/api/file" -> {
                    if (ro) throw ApiError(403, "Freigabe ist schreibgeschützt")
                    val f = resolve(rel) ?: throw ApiError(403, "ausserhalb der Freigabe")
                    if (rel.isEmpty() || f.isDirectory) throw ApiError(409, "Ordner mit diesem Namen existiert")
                    val len = r.headers["content-length"]?.toLongOrNull() ?: throw ApiError(411, "Länge fehlt")
                    f.parentFile?.mkdirs()
                    val tmp = File(f.path + ".part")
                    FileOutputStream(tmp).use { fo -> copy(inp, fo, len) }
                    bodyRead = true
                    if (!tmp.renameTo(f)) { tmp.delete(); throw ApiError(500, "Speichern fehlgeschlagen") }
                    log("Web-Upload von $ip: /$rel (${len / 1024} KB)")
                    onTransfer(ip, 0, len)
                    sendJson(out, 200, JSONObject().put("ok", true))
                }
                "DELETE" to "/api/file" -> {
                    if (ro) throw ApiError(403, "Freigabe ist schreibgeschützt")
                    val f = resolve(rel) ?: throw ApiError(403, "ausserhalb der Freigabe")
                    if (rel.isEmpty()) throw ApiError(403, "Freigabe selbst kann nicht gelöscht werden")
                    if (!f.exists()) throw ApiError(404, "nicht gefunden")
                    val ok = if (f.isDirectory) f.deleteRecursively() else f.delete()
                    if (!ok) throw ApiError(500, "Löschen fehlgeschlagen")
                    log("Web: gelöscht /$rel von $ip")
                    sendJson(out, 200, JSONObject().put("ok", true))
                }
                "POST" to "/api/mkdir" -> {
                    if (ro) throw ApiError(403, "Freigabe ist schreibgeschützt")
                    val f = resolve(rel) ?: throw ApiError(403, "ausserhalb der Freigabe")
                    f.mkdirs()
                    sendJson(out, 200, JSONObject().put("ok", true))
                }
                else -> {
                    val b = backend ?: throw ApiError(404, "nicht gefunden")
                    val body = if (get) "" else readBody(r, inp, 1_000_000)
                    bodyRead = true
                    val j = try { b.handle(role, user, r.method, r.path, r.query, body) } catch (e: WebError) { throw ApiError(e.code, e.message ?: "") }
                        catch (e: IllegalArgumentException) { throw ApiError(400, e.message ?: "ungültig") }
                    sendJson(out, 200, j ?: throw ApiError(404, "unbekannt"))
                }
            }
            if (!bodyRead && r.method != "PUT") drain(r, inp)
            return true
        } catch (e: ApiError) {
            if (!bodyRead) drain(r, inp)
            sendJson(out, e.code, JSONObject().put("error", e.message))
            return !(r.method == "PUT" && !bodyRead)
        } catch (e: org.json.JSONException) {
            sendJson(out, 400, JSONObject().put("error", "ungültiges JSON")); return false
        }
    }

    private fun readBody(r: Req, inp: InputStream, max: Int): String {
        val len = r.headers["content-length"]?.toIntOrNull() ?: 0
        if (len > max) throw ApiError(413, "zu gross")
        val b = ByteArray(len)
        var o = 0
        while (o < len) { val n = inp.read(b, o, len - o); if (n < 0) throw IOException("EOF"); o += n }
        return String(b, Charsets.UTF_8)
    }

    private fun sendJson(out: OutputStream, code: Int, j: JSONObject, extra: String = "") =
        send(out, code, "application/json; charset=utf-8", j.toString().toByteArray(), "X-Content-Type-Options: nosniff\r\n$extra")

    private fun staticMime(n: String) = when (n.substringAfterLast('.')) {
        "html" -> "text/html; charset=utf-8"; "js" -> "application/javascript; charset=utf-8"; "css" -> "text/css; charset=utf-8"
        "svg" -> "image/svg+xml"; "png" -> "image/png"; "json" -> "application/json"; else -> "application/octet-stream"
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
        val msg = when (code) { 200 -> "OK"; 201 -> "Created"; 206 -> "Partial Content"; 400 -> "Bad Request"; 401 -> "Unauthorized"; 403 -> "Forbidden"; 404 -> "Not Found"; 409 -> "Conflict"; 411 -> "Length Required"; 413 -> "Payload Too Large"; else -> "Error" }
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

    private class Session(val role: String, val user: String, val exp: Long)

    companion object {
        /** Sessions of all web servers (one per interface): a password change or deletion ends them everywhere. */
        private val sessions = ConcurrentHashMap<String, Session>()

        fun logoutUser(name: String) = sessions.entries.removeIf { it.value.role == "user" && it.value.user == name }
        fun logoutAll() = sessions.clear()

        fun mimeOf(name: String): String = when (name.substringAfterLast('.', "").lowercase()) {
            "jpg", "jpeg" -> "image/jpeg"; "png" -> "image/png"; "gif" -> "image/gif"; "webp" -> "image/webp"; "heic" -> "image/heic"
            "mp4" -> "video/mp4"; "mov" -> "video/quicktime"; "mkv" -> "video/x-matroska"; "mp3" -> "audio/mpeg"
            "pdf" -> "application/pdf"; "txt", "log" -> "text/plain; charset=utf-8"; "html", "htm" -> "text/html"
            "zip" -> "application/zip"; "json" -> "application/json"
            else -> "application/octet-stream"
        }
    }
}
