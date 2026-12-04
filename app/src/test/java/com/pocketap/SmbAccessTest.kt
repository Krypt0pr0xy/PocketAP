package com.pocketap

import com.pocketap.net.TrafficMonitor
import com.pocketap.net.ConnRecord
import com.pocketap.smb.SmbConfig
import com.pocketap.smb.SmbServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.concurrent.TimeUnit

/** Access-control behaviour of the SMB server (guest, read-only, unknown share). */
class SmbAccessTest {
    private fun run(cfg: SmbConfig, user: String, cmd: String, share: String = "share"): Pair<Int, String> {
        assumeTrue(File("/usr/bin/smbclient").exists())
        val srv = SmbServer(cfg).apply { start(0, "127.0.0.1") }
        try {
            val p = ProcessBuilder("smbclient", "//127.0.0.1/$share", "-p", "${srv.port}", "-U", user, "-c", cmd)
                .redirectErrorStream(true).start()
            val out = p.inputStream.bufferedReader().readText()
            p.waitFor(60, TimeUnit.SECONDS)
            return p.exitValue() to out
        } finally { srv.stop() }
    }

    private fun root() = Files.createTempDirectory("acc").toFile().apply { File(this, "a.txt").writeText("A") }

    @Test fun guestDeniedByDefault() {
        val (code, out) = run(SmbConfig(root(), users = mapOf("u" to "p")), "fremd%x", "ls")
        assertTrue(out, code != 0)
    }

    @Test fun guestAllowedWhenEnabled() {
        val (code, out) = run(SmbConfig(root(), users = mapOf("u" to "p"), allowGuest = true), "fremd%x", "ls")
        assertEquals(out, 0, code)
        assertTrue(out, out.contains("a.txt"))
    }

    @Test fun readOnlyRejectsWrites() {
        val r = root()
        val local = Files.createTempFile("up", ".txt").toFile().apply { writeText("neu") }
        val (_, out) = run(SmbConfig(r, users = mapOf("u" to "p"), readOnly = true), "u%p",
            "lcd ${local.parent}; put ${local.name}; del a.txt; mkdir x")
        assertFalse(File(r, local.name).exists())
        assertTrue(File(r, "a.txt").exists())
        assertFalse(File(r, "x").exists())
        assertTrue(out, out.contains("NT_STATUS_MEDIA_WRITE_PROTECTED") || out.contains("ACCESS_DENIED"))
    }

    @Test fun unknownShareRejected() {
        val (code, out) = run(SmbConfig(root(), users = mapOf("u" to "p")), "u%p", "ls", share = "geheim")
        assertTrue(out, code != 0 && out.contains("BAD_NETWORK_NAME"))
    }

    @Test fun signingRequiredByClientWorks() {
        assumeTrue(File("/usr/bin/smbclient").exists())
        val srv = SmbServer(SmbConfig(root(), users = mapOf("u" to "p"))).apply { start(0, "127.0.0.1") }
        try {
            for (proto in listOf("SMB2_02", "SMB2_10", "SMB3_00", "SMB3_02")) {
                val p = ProcessBuilder("smbclient", "//127.0.0.1/share", "-p", "${srv.port}", "-U", "u%p", "-m", proto,
                    "--option=client min protocol=$proto", "--client-protection=sign", "-c", "ls; get a.txt /dev/null")
                    .redirectErrorStream(true).start()
                val out = p.inputStream.bufferedReader().readText()
                p.waitFor(60, TimeUnit.SECONDS)
                assertEquals("$proto: $out", 0, p.exitValue())
            }
        } finally { srv.stop() }
    }

    @Test fun trafficMonitorAggregates() {
        val m = TrafficMonitor(capacity = 3)
        repeat(5) { m.record(ConnRecord(it.toLong(), "10.0.0.2", "h$it.com", 443, "CONNECT", it == 4)) }
        m.addBytes("10.0.0.2", 10, 20)
        assertEquals(3, m.recent().size)
        assertEquals("h4.com", m.recent().first().host)
        val c = m.clients["10.0.0.2"]!!
        assertEquals(5, c.requests.get()); assertEquals(1, c.blocked.get())
        assertEquals(10, c.up.get()); assertEquals(20, c.down.get())
    }
}
