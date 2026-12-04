package com.pocketap

import com.pocketap.smb.Crypto
import com.pocketap.smb.SmbConfig
import com.pocketap.smb.SmbServer
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.util.concurrent.TimeUnit

class SmbServerTest {
    private lateinit var root: File
    private lateinit var server: SmbServer
    private val port get() = server.port

    @Before fun setUp() {
        root = Files.createTempDirectory("smbroot").toFile()
        File(root, "hello.txt").writeText("Hallo Welt")
        File(root, "Ferien").mkdir()
        File(root, "Ferien/bild.jpg").writeBytes(ByteArray(300_000) { (it % 251).toByte() })
        server = SmbServer(SmbConfig(root, "share", mapOf("pocket" to "geheim123")))
        server.start(0, "127.0.0.1")
    }

    @After fun tearDown() { server.stop(); root.deleteRecursively() }

    private fun smb(vararg args: String, user: String = "pocket%geheim123", proto: String? = null): Pair<Int, String> {
        val cmd = mutableListOf("smbclient", "//127.0.0.1/share", "-p", "$port", "-U", user)
        if (proto != null) cmd += listOf("-m", proto, "--option=client min protocol=$proto")
        cmd += args
        val p = ProcessBuilder(cmd).redirectErrorStream(true).start()
        val out = p.inputStream.bufferedReader().readText()
        p.waitFor(60, TimeUnit.SECONDS)
        return p.exitValue() to out
    }

    private fun hasSmbclient() = File("/usr/bin/smbclient").exists()

    @Test fun md4KnownVector() {
        // RFC 1320: MD4("abc")
        val h = Crypto.md4("abc".toByteArray()).joinToString("") { "%02x".format(it) }
        assertEquals("a448017aaf21d8525fc10ae87aa6729d", h)
    }

    @Test fun aesCmacKnownVector() {
        // RFC 4493 example 2
        val key = hex("2b7e151628aed2a6abf7158809cf4f3c")
        val msg = hex("6bc1bee22e409f96e93d7e117393172a")
        assertArrayEquals(hex("070a16b46b4d4144f79bdd9dd04a287c"), Crypto.aesCmac(key, msg))
        assertArrayEquals(hex("bb1d6929e95937287fa37d129b756746"), Crypto.aesCmac(key, ByteArray(0)))
    }

    @Test fun listReadWriteRenameDelete() {
        assumeTrue(hasSmbclient())
        for (proto in listOf("SMB2_02", "SMB2_10", "SMB3_00", "SMB3_02", null)) {
            val local = Files.createTempDirectory("dl").toFile()
            val upload = File(local, "up.bin").apply { writeBytes(ByteArray(2_500_000) { (it * 7).toByte() }) }
            val (code, out) = smb("-c",
                "ls; cd Ferien; ls; lcd ${local.path}; get bild.jpg; put up.bin; rename up.bin neu.bin; ls; get neu.bin back.bin; mkdir sub; rmdir sub; del neu.bin; cd ..; get hello.txt",
                proto = proto)
            assertEquals("proto=$proto\n$out", 0, code)
            assertTrue(out, out.contains("hello.txt") && out.contains("Ferien"))
            assertArrayEquals(File(root, "Ferien/bild.jpg").readBytes(), File(local, "bild.jpg").readBytes())
            assertArrayEquals(upload.readBytes(), File(local, "back.bin").readBytes())
            assertEquals("Hallo Welt", File(local, "hello.txt").readText())
            assertFalse(File(root, "Ferien/neu.bin").exists())
            assertFalse(File(root, "Ferien/sub").exists())
            local.deleteRecursively()
        }
    }

    @Test fun wrongPasswordRejected() {
        assumeTrue(hasSmbclient())
        val (code, out) = smb("-c", "ls", user = "pocket%falsch")
        assertTrue(out, code != 0 && out.contains("LOGON_FAILURE"))
    }

    @Test fun pathTraversalBlocked() {
        assumeTrue(hasSmbclient())
        val (_, out) = smb("-c", "get ..\\..\\etc\\passwd /dev/null")
        assertTrue(out, out.contains("NT_STATUS_OBJECT_NAME_INVALID") || out.contains("NT_STATUS_OBJECT_PATH"))
    }

    private fun hex(s: String) = ByteArray(s.length / 2) { s.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
}
