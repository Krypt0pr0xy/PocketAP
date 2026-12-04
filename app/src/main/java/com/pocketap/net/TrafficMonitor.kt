package com.pocketap.net

import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicLong

data class ConnRecord(
    val time: Long,
    val client: String,
    val host: String,
    val port: Int,
    val kind: String, // CONNECT / HTTP / DNS
    val blocked: Boolean,
    var up: Long = 0,
    var down: Long = 0,
)

class ClientStats(val ip: String) {
    val up = AtomicLong()
    val down = AtomicLong()
    val requests = AtomicLong()
    val blocked = AtomicLong()
    @Volatile var lastSeen = System.currentTimeMillis()
    val hosts: MutableMap<String, Long> = ConcurrentHashMap()
}

/** Collects per-client traffic statistics and a ring buffer of recent connections. */
class TrafficMonitor(private val capacity: Int = 500) {
    private val ring = ArrayDeque<ConnRecord>()
    val clients = ConcurrentHashMap<String, ClientStats>()
    @Volatile var version = 0L
        private set

    fun record(r: ConnRecord) {
        synchronized(ring) {
            ring.addLast(r)
            while (ring.size > capacity) ring.removeFirst()
        }
        val c = clients.getOrPut(r.client) { ClientStats(r.client) }
        c.requests.incrementAndGet()
        if (r.blocked) c.blocked.incrementAndGet()
        c.lastSeen = r.time
        c.hosts.merge(r.host, 1L, Long::plus)
        version++
    }

    fun addBytes(client: String, up: Long, down: Long) {
        val c = clients.getOrPut(client) { ClientStats(client) }
        c.up.addAndGet(up); c.down.addAndGet(down)
        c.lastSeen = System.currentTimeMillis()
        version++
    }

    fun recent(): List<ConnRecord> = synchronized(ring) { ring.toList().asReversed() }

    fun clear() {
        synchronized(ring) { ring.clear() }
        clients.clear()
        version++
    }
}
