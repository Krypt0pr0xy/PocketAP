package com.pocketap.net

import android.content.Context
import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager

data class UsbInfo(val name: String, val vendorId: Int, val productId: Int, val isNetwork: Boolean, val detail: String) {
    val ids: String get() = "%04x:%04x".format(vendorId, productId)
}

/** Lists attached USB devices (USB-OTG) and recognises network adapters. Enumeration needs no permission. */
object UsbAdapters {
    private val NIC_VENDORS = mapOf(
        0x0bda to "Realtek", 0x0b95 to "ASIX", 0x2001 to "D-Link", 0x0df6 to "Sitecom", 0x13b1 to "Linksys",
        0x17ef to "Lenovo", 0x04e8 to "Samsung", 0x0fe6 to "Kontron/ICS", 0x9710 to "MosChip", 0x0424 to "Microchip/SMSC",
        0x2357 to "TP-Link", 0x05ac to "Apple",
    )

    /** CDC-ECM/NCM/EEM, RNDIS or a known USB-Ethernet chip vendor with vendor-specific class. */
    fun isNetwork(classes: List<Triple<Int, Int, Int>>, vendorId: Int): Boolean =
        classes.any { (c, sub, _) ->
            (c == UsbConstants.USB_CLASS_COMM && sub in setOf(0x06, 0x0c, 0x0d)) ||
                (c == UsbConstants.USB_CLASS_WIRELESS_CONTROLLER && sub == 0x01) ||
                (c == UsbConstants.USB_CLASS_MISC && sub == 0x04) ||
                c == UsbConstants.USB_CLASS_CDC_DATA
        } || (vendorId in setOf(0x0bda, 0x0b95, 0x9710, 0x0424) && classes.any { it.first == UsbConstants.USB_CLASS_VENDOR_SPEC })

    fun list(ctx: Context): List<UsbInfo> = runCatching {
        val um = ctx.getSystemService(Context.USB_SERVICE) as? UsbManager ?: return emptyList()
        um.deviceList.values.map { d -> info(d) }
    }.getOrDefault(emptyList())

    private fun info(d: UsbDevice): UsbInfo {
        val classes = (0 until d.interfaceCount).map { d.getInterface(it).let { i -> Triple(i.interfaceClass, i.interfaceSubclass, i.interfaceProtocol) } }
        val vendor = runCatching { d.manufacturerName }.getOrNull() ?: NIC_VENDORS[d.vendorId] ?: "USB"
        val product = runCatching { d.productName }.getOrNull() ?: d.deviceName
        val net = isNetwork(classes, d.vendorId)
        return UsbInfo("$vendor $product".trim(), d.vendorId, d.productId, net,
            if (net) "Netzwerkadapter" else "USB-Gerät (Klasse ${classes.joinToString { "%02x".format(it.first) }})")
    }
}
