package com.pocketap

import android.hardware.usb.UsbConstants
import com.pocketap.core.Settings
import com.pocketap.net.IfKind
import com.pocketap.net.Interfaces
import com.pocketap.net.NetIf
import com.pocketap.net.TrafficMonitor
import com.pocketap.net.UsbAdapters
import com.pocketap.security.DomainBlocklist
import com.pocketap.service.EndpointManager
import com.pocketap.service.EndpointPolicy
import com.pocketap.service.ServerDeps
import com.pocketap.service.ServerSet
import com.pocketap.smb.SmbConfig
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.Socket
import java.net.URL
import java.nio.file.Files

class EndpointTest {
    @Test fun classifiesInterfaces() {
        assertEquals(IfKind.AP, Interfaces.classify("p2p-wlan0-0"))
        assertEquals(IfKind.AP, Interfaces.classify("ap0"))
        assertEquals(IfKind.USB_TETHER, Interfaces.classify("rndis0"))
        assertEquals(IfKind.USB_TETHER, Interfaces.classify("ncm0"))
        assertEquals(IfKind.USB_TETHER, Interfaces.classify("usb0"))
        assertEquals(IfKind.ETHERNET, Interfaces.classify("eth0"))
        assertEquals(IfKind.WIFI, Interfaces.classify("wlan0"))
        assertEquals(IfKind.MOBILE, Interfaces.classify("rmnet_data0"))
        assertEquals(IfKind.VPN, Interfaces.classify("tun0"))
    }

    @Test fun subnetMath() {
        assertTrue(Interfaces.inSubnet("192.168.49.77", "192.168.49.1", 24))
        assertFalse(Interfaces.inSubnet("192.168.50.2", "192.168.49.1", 24))
        assertTrue(Interfaces.inSubnet("10.1.200.3", "10.1.0.1", 16))
        assertFalse(Interfaces.inSubnet("10.2.0.3", "10.1.0.1", 16))
        assertTrue(Interfaces.inSubnet("192.168.42.129", "192.168.42.129", 32))
        assertFalse(Interfaces.inSubnet("::1", "192.168.42.1", 24))
    }

    private val ifs = listOf(
        NetIf("wlan0", "10.0.0.5", 24, IfKind.WIFI, true),       // hotel uplink
        NetIf("rmnet0", "100.64.1.2", 30, IfKind.MOBILE, true),
        NetIf("p2p-wlan0-0", "192.168.49.1", 24, IfKind.AP, true),
        NetIf("rndis0", "192.168.42.129", 24, IfKind.USB_TETHER, true),
        NetIf("eth0", "192.168.1.50", 24, IfKind.ETHERNET, true),
        NetIf("eth1", "192.168.2.50", 24, IfKind.ETHERNET, false),
    )

    @Test fun policyNeverServesUplinks() {
        val d = EndpointPolicy.desired(ifs, "192.168.49.1", Settings(serveUsb = true, serveEthernet = true)).map { it.name }
        assertEquals(listOf("p2p-wlan0-0", "rndis0", "eth0"), d)
        val def = EndpointPolicy.desired(ifs, "192.168.49.1", Settings()).map { it.name }
        assertEquals("ethernet is opt-in", listOf("p2p-wlan0-0", "rndis0"), def)
        val noAp = EndpointPolicy.desired(ifs, null, Settings(serveUsb = false)).map { it.name }
        assertEquals(emptyList<String>(), noAp)
    }

    @Test fun managerStartsAndStopsPerInterface() {
        val opened = mutableListOf<String>(); val closed = mutableListOf<String>()
        val m = EndpointManager { nif -> opened += nif.ip; AutoCloseable { closed += nif.ip } }
        assertTrue(m.sync(ifs.take(4)))
        assertFalse("no change", m.sync(ifs.take(4)))
        m.sync(ifs.drop(3).take(2)) // USB + eth0 remain
        assertEquals(listOf("10.0.0.5", "100.64.1.2", "192.168.49.1"), closed)
        assertEquals(listOf("192.168.42.129", "192.168.1.50"), m.endpoints().map { it.ip })
        m.closeAll()
        assertEquals(5, closed.size)
    }

    @Test fun usbNicDetection() {
        val ecm = listOf(Triple(UsbConstants.USB_CLASS_COMM, 0x06, 0), Triple(UsbConstants.USB_CLASS_CDC_DATA, 0, 0))
        assertTrue(UsbAdapters.isNetwork(ecm, 0x1234))
        val rtl8153 = listOf(Triple(UsbConstants.USB_CLASS_VENDOR_SPEC, 0xff, 0))
        assertTrue(UsbAdapters.isNetwork(rtl8153, 0x0bda))
        val stick = listOf(Triple(UsbConstants.USB_CLASS_MASS_STORAGE, 6, 0x50))
        assertFalse(UsbAdapters.isNetwork(stick, 0x0781))
    }

    @Test fun pacUsesInterfaceMask() {
        val pac = ServerSet.pac(NetIf("rndis0", "192.168.42.129", 24, IfKind.USB_TETHER, true), 8282)
        assertTrue(pac, pac.contains("isInNet(host, \"192.168.42.129\", \"255.255.255.0\")"))
        assertTrue(pac.contains("PROXY 192.168.42.129:8282"))
        assertNull(ServerSet.parseSocks("kaputt"))
        assertNotNull(ServerSet.parseSocks("127.0.0.1:9050"))
    }

    @Test fun serverSetsRunOnTwoAddressesAtOnce() {
        val root = Files.createTempDirectory("ep").toFile().apply { File(this, "x.txt").writeText("hallo") }
        val s = Settings(smbPort = 24445, webPort = 28080, proxyPort = 28282, webAuth = false, smbPassword = "p")
        val deps = ServerDeps(DomainBlocklist(), TrafficMonitor(), {}, { SmbConfig(root, users = mapOf("pocket" to "p")) }, { s }, { root })
        val m = EndpointManager { ServerSet(it, deps).start() }
        // 127.0.0.1 and 127.0.0.2 stand in for e.g. the AP and the USB-tethering interface.
        m.sync(listOf(NetIf("ap", "127.0.0.1", 8, IfKind.AP, true), NetIf("usb", "127.0.0.2", 8, IfKind.USB_TETHER, true)))
        try {
            for (ip in listOf("127.0.0.1", "127.0.0.2")) {
                val c = URL("http://$ip:28080/f/x.txt").openConnection() as HttpURLConnection
                assertEquals("hallo", c.inputStream.bufferedReader().readText())
                Socket(ip, 24445).close(); Socket(ip, 28282).close()
                val pac = URL("http://$ip:28080/proxy.pac").readText()
                assertTrue(pac.contains("PROXY $ip:28282"))
            }
            m.sync(listOf(NetIf("ap", "127.0.0.1", 8, IfKind.AP, true))) // USB unplugged
            // closing is asynchronous on a busy machine: give it a moment
            val closed = (1..20).any { runCatching { Socket("127.0.0.2", 28080).close() }.isFailure.also { ok -> if (!ok) Thread.sleep(100) } }
            assertTrue("USB endpoint closed", closed)
        } finally { m.closeAll(); root.deleteRecursively() }
    }
}
