package com.pocketap.service

import android.app.Service
import android.content.Intent
import android.os.Binder
import android.os.IBinder
import android.os.Process
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

/**
 * Reticulum transport node + LXMF (Python: RNS and LXMF unmodified, via Chaquopy) in its own process
 * ":mesh". Bound by HomelabService, so it lives exactly as long as PocketAP runs. Reticulum cannot be
 * restarted inside a process: unbinding ends the whole process, a new binding starts a fresh one.
 */
class MeshService : Service() {
    private var started = false

    override fun onBind(intent: Intent): IBinder {
        if (!started) {
            started = true
            val port = intent.getIntExtra(EXTRA_PORT, 0)
            val token = intent.getStringExtra(EXTRA_TOKEN) ?: ""
            val settings = intent.getStringExtra(EXTRA_SETTINGS) ?: "{}"
            val ifaces = intent.getStringExtra(EXTRA_IFACES) ?: "[]"
            Thread({
                // An uncaught error would crash this process and Android would restart it in a loop.
                try {
                    if (!Python.isStarted()) Python.start(AndroidPlatform(this))
                    Python.getInstance().getModule("meshsvc")
                        .callAttr("start", filesDir.path + "/mesh", settings, ifaces, port, token)
                } catch (e: Throwable) {
                    android.util.Log.e("PocketAP", "Reticulum-Start fehlgeschlagen", e)
                }
            }, "mesh-start").start()
        }
        return Binder()
    }

    override fun onUnbind(intent: Intent?): Boolean {
        stopSelf()
        return false
    }

    override fun onDestroy() {
        super.onDestroy()
        Process.killProcess(Process.myPid())  // Reticulum has no clean in-process shutdown
    }

    companion object {
        const val EXTRA_PORT = "port"
        const val EXTRA_TOKEN = "token"
        const val EXTRA_SETTINGS = "settings"
        const val EXTRA_IFACES = "ifaces"
    }
}
