package com.pocketap.ui

import android.graphics.Bitmap
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter

object QrPayload {
    private fun esc(s: String) = buildString { s.forEach { c -> if (c in "\\;,:\"") append('\\'); append(c) } }

    /** Standard Wi-Fi QR format understood by Android and iOS cameras. */
    fun wifi(ssid: String, pass: String): String = "WIFI:T:WPA;S:${esc(ssid)};P:${esc(pass)};;"

    fun matrix(text: String, size: Int = 512): Array<BooleanArray> {
        val m = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, size, size, mapOf(EncodeHintType.MARGIN to 1))
        return Array(m.height) { y -> BooleanArray(m.width) { x -> m[x, y] } }
    }
}

@Composable
fun QrCode(text: String, size: Dp = 200.dp, tag: String = "qr") {
    val bmp = remember(text) {
        val m = QrPayload.matrix(text)
        val h = m.size; val w = m[0].size
        val px = IntArray(w * h) { i -> if (m[i / w][i % w]) 0xFF000000.toInt() else 0xFFFFFFFF.toInt() }
        Bitmap.createBitmap(px, w, h, Bitmap.Config.ARGB_8888).asImageBitmap()
    }
    Image(bmp, "QR-Code", Modifier.testTag(tag).background(Color.White).padding(6.dp).size(size), filterQuality = FilterQuality.None)
}
