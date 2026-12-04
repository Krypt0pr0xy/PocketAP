package com.pocketap.security

import java.util.concurrent.ConcurrentHashMap

/** Suffix-based domain blocker: blocking "ads.com" also blocks "x.ads.com". */
class DomainBlocklist {
    private val domains = ConcurrentHashMap.newKeySet<String>()
    private val allow = ConcurrentHashMap.newKeySet<String>()

    val size: Int get() = domains.size

    fun clear() { domains.clear() }

    fun add(domain: String) { normalize(domain)?.let { domains += it } }
    fun remove(domain: String) { normalize(domain)?.let { domains -= it } }
    fun allow(domain: String) { normalize(domain)?.let { allow += it } }

    fun all(): List<String> = domains.sorted()

    /** Accepts hosts-file lines ("0.0.0.0 ads.com"), plain lists and adblock "||ads.com^" rules. */
    fun load(text: String): Int {
        var n = 0
        text.lineSequence().forEach { raw ->
            var line = raw.substringBefore('#').trim()
            if (line.isEmpty() || line.startsWith("!")) return@forEach
            if (line.startsWith("||")) line = line.removePrefix("||").substringBefore('^')
            val parts = line.split(Regex("\\s+"))
            val d = if (parts.size >= 2 && (parts[0] == "0.0.0.0" || parts[0] == "127.0.0.1" || parts[0] == "::")) parts[1] else parts[0]
            if (d == "localhost" || d.endsWith(".local")) return@forEach
            if (normalize(d)?.also { domains += it } != null) n++
        }
        return n
    }

    fun isBlocked(host: String): Boolean {
        var h = normalize(host) ?: return false
        if (domains.isEmpty()) return false
        while (true) {
            if (h in allow) return false
            if (h in domains) return true
            val i = h.indexOf('.')
            if (i < 0) return false
            h = h.substring(i + 1)
        }
    }

    private fun normalize(d: String): String? {
        val s = d.trim().trimEnd('.').lowercase()
        if (s.isEmpty() || s.length > 253 || s.contains('/') || s.contains(' ')) return null
        return s
    }

    companion object {
        /** Small built-in starter list of common ad / tracking domains. */
        val DEFAULTS = listOf(
            "doubleclick.net", "googlesyndication.com", "googleadservices.com", "google-analytics.com",
            "googletagmanager.com", "googletagservices.com", "adservice.google.com", "app-measurement.com",
            "facebook.net", "connect.facebook.net", "graph.facebook.com", "an.facebook.com",
            "ads.yahoo.com", "advertising.com", "adnxs.com", "adsrvr.org", "amazon-adsystem.com",
            "criteo.com", "criteo.net", "taboola.com", "outbrain.com", "scorecardresearch.com",
            "quantserve.com", "hotjar.com", "mixpanel.com", "segment.io", "branch.io", "appsflyer.com",
            "adjust.com", "crashlytics.com", "moatads.com", "pubmatic.com", "rubiconproject.com",
            "openx.net", "casalemedia.com", "smartadserver.com", "yieldmo.com", "unityads.unity3d.com",
            "ads.tiktok.com", "analytics.tiktok.com", "mopub.com", "inmobi.com", "applovin.com",
            "chartboost.com", "vungle.com", "flurry.com", "bat.bing.com", "clarity.ms",
        )
    }
}
