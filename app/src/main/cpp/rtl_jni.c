// SPDX-License-Identifier: GPL-2.0-or-later
// RTL-SDR stick for the rtl_tcp server (net/RtlTcpServer.kt): opens the stick from the USB file
// descriptor, reads samples asynchronously into a ring buffer and executes rtl_tcp commands.
#include <jni.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <errno.h>
#include <android/log.h>
#include "rtl-sdr.h"

#define TAG "PocketAP-RTL"
#define RING (8u << 20)          // 8 MB = ~1.7 s at 2.4 MS/s
#define BUF_LEN (16 * 16384)

typedef struct {
    rtlsdr_dev_t* dev;
    pthread_t thread;
    pthread_mutex_t mx;
    pthread_cond_t cv;
    unsigned char* ring;
    size_t head, fill;
    volatile int running, dead, active;
    unsigned long long dropped;
} Stick;

static void cb(unsigned char* buf, uint32_t len, void* ctx) {
    Stick* s = ctx;
    pthread_mutex_lock(&s->mx);
    if (!s->active) { pthread_mutex_unlock(&s->mx); return; }   // nobody connected: discard
    if (s->fill + len > RING) { s->dropped += len; pthread_mutex_unlock(&s->mx); return; }  // client too slow
    size_t tail = (s->head + s->fill) % RING;
    size_t first = len < RING - tail ? len : RING - tail;
    memcpy(s->ring + tail, buf, first);
    memcpy(s->ring, buf + first, len - first);
    s->fill += len;
    pthread_cond_signal(&s->cv);
    pthread_mutex_unlock(&s->mx);
}

static void* reader(void* p) {
    Stick* s = p;
    while (s->running) {
        int r = rtlsdr_read_async(s->dev, cb, s, 0, BUF_LEN);
        if (s->running) {
            __android_log_print(ANDROID_LOG_WARN, TAG, "read_async ended: %d", r);
            s->dead = 1; s->running = 0;
        }
    }
    pthread_mutex_lock(&s->mx); pthread_cond_broadcast(&s->cv); pthread_mutex_unlock(&s->mx);
    return NULL;
}

JNIEXPORT jlong JNICALL Java_com_pocketap_net_RtlStick_nOpen(JNIEnv* e, jclass c, jint fd) {
    rtlsdr_dev_t* d = NULL;
    int r = rtlsdr_open_fd(&d, fd);
    if (r < 0 || !d) { __android_log_print(ANDROID_LOG_ERROR, TAG, "open_fd: %d", r); return 0; }
    Stick* s = calloc(1, sizeof(Stick));
    s->ring = malloc(RING);
    s->dev = d;
    pthread_mutex_init(&s->mx, NULL); pthread_cond_init(&s->cv, NULL);
    // same defaults as rtl_tcp
    rtlsdr_set_sample_rate(d, 2048000);
    rtlsdr_set_center_freq(d, 100000000);
    rtlsdr_set_tuner_gain_mode(d, 0);
    rtlsdr_reset_buffer(d);
    s->running = 1;
    pthread_create(&s->thread, NULL, reader, s);
    return (jlong)(intptr_t)s;
}

JNIEXPORT jint JNICALL Java_com_pocketap_net_RtlStick_nTuner(JNIEnv* e, jclass c, jlong h) {
    return rtlsdr_get_tuner_type(((Stick*)(intptr_t)h)->dev);
}

JNIEXPORT jint JNICALL Java_com_pocketap_net_RtlStick_nGainCount(JNIEnv* e, jclass c, jlong h) {
    return rtlsdr_get_tuner_gains(((Stick*)(intptr_t)h)->dev, NULL);
}

JNIEXPORT jstring JNICALL Java_com_pocketap_net_RtlStick_nName(JNIEnv* e, jclass c, jlong h) {
    static const char* names[] = {"Unbekannt", "E4000", "FC0012", "FC0013", "FC2580", "R820T", "R828D"};
    int t = rtlsdr_get_tuner_type(((Stick*)(intptr_t)h)->dev);
    return (*e)->NewStringUTF(e, t >= 0 && t <= 6 ? names[t] : "?");
}

/** Start/stop buffering (a client connected / left). Starting clears old samples. */
JNIEXPORT void JNICALL Java_com_pocketap_net_RtlStick_nActive(JNIEnv* e, jclass c, jlong h, jboolean on) {
    Stick* s = (Stick*)(intptr_t)h;
    pthread_mutex_lock(&s->mx);
    s->active = on; s->head = 0; s->fill = 0;
    pthread_cond_broadcast(&s->cv);
    pthread_mutex_unlock(&s->mx);
}

/** Copies up to len buffered bytes into buf; waits up to timeoutMs. Returns bytes, 0 on timeout, -1 if the stick is gone. */
JNIEXPORT jint JNICALL Java_com_pocketap_net_RtlStick_nRead(JNIEnv* e, jclass c, jlong h, jbyteArray buf, jint timeoutMs) {
    Stick* s = (Stick*)(intptr_t)h;
    jsize len = (*e)->GetArrayLength(e, buf);
    struct timespec ts; clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_sec += timeoutMs / 1000; ts.tv_nsec += (long)(timeoutMs % 1000) * 1000000L;
    if (ts.tv_nsec >= 1000000000L) { ts.tv_sec++; ts.tv_nsec -= 1000000000L; }
    pthread_mutex_lock(&s->mx);
    while (s->fill == 0 && !s->dead) {
        if (pthread_cond_timedwait(&s->cv, &s->mx, &ts) == ETIMEDOUT) break;
    }
    if (s->fill == 0) { int d = s->dead; pthread_mutex_unlock(&s->mx); return d ? -1 : 0; }
    size_t n = s->fill < (size_t)len ? s->fill : (size_t)len;
    size_t first = n < RING - s->head ? n : RING - s->head;
    (*e)->SetByteArrayRegion(e, buf, 0, (jsize)first, (const jbyte*)(s->ring + s->head));
    if (n > first) (*e)->SetByteArrayRegion(e, buf, (jsize)first, (jsize)(n - first), (const jbyte*)s->ring);
    s->head = (s->head + n) % RING; s->fill -= n;
    pthread_mutex_unlock(&s->mx);
    return (jint)n;
}

JNIEXPORT jlong JNICALL Java_com_pocketap_net_RtlStick_nDropped(JNIEnv* e, jclass c, jlong h) {
    return (jlong)((Stick*)(intptr_t)h)->dropped;
}

static int gain_by_index(rtlsdr_dev_t* d, unsigned idx) {
    int n = rtlsdr_get_tuner_gains(d, NULL);
    if (n <= 0 || (unsigned)n <= idx) return -1;
    int* g = malloc(sizeof(int) * n);
    rtlsdr_get_tuner_gains(d, g);
    int r = rtlsdr_set_tuner_gain(d, g[idx]);
    free(g);
    return r;
}

/** One rtl_tcp command (same numbers and meaning as rtl_tcp.c). */
JNIEXPORT jint JNICALL Java_com_pocketap_net_RtlStick_nCommand(JNIEnv* e, jclass c, jlong h, jint cmd, jint param) {
    rtlsdr_dev_t* d = ((Stick*)(intptr_t)h)->dev;
    uint32_t p = (uint32_t)param;
    switch (cmd) {
        case 0x01: return rtlsdr_set_center_freq(d, p);
        case 0x02: return rtlsdr_set_sample_rate(d, p);
        case 0x03: return rtlsdr_set_tuner_gain_mode(d, (int)p);
        case 0x04: return rtlsdr_set_tuner_gain(d, (int)p);
        case 0x05: return rtlsdr_set_freq_correction(d, (int)p);
        case 0x06: return rtlsdr_set_tuner_if_gain(d, (int)(p >> 16), (short)(p & 0xffff));
        case 0x07: return rtlsdr_set_testmode(d, (int)p);
        case 0x08: return rtlsdr_set_agc_mode(d, (int)p);
        case 0x09: return rtlsdr_set_direct_sampling(d, (int)p);
        case 0x0a: return rtlsdr_set_offset_tuning(d, (int)p);
        case 0x0b: return rtlsdr_set_xtal_freq(d, p, 0);
        case 0x0c: return rtlsdr_set_xtal_freq(d, 0, p);
        case 0x0d: return gain_by_index(d, p);
        case 0x0e: return rtlsdr_set_bias_tee(d, (int)p);
        default: return -1;
    }
}

JNIEXPORT void JNICALL Java_com_pocketap_net_RtlStick_nClose(JNIEnv* e, jclass c, jlong h) {
    Stick* s = (Stick*)(intptr_t)h;
    if (!s) return;
    if (s->running) { s->running = 0; rtlsdr_cancel_async(s->dev); }
    pthread_join(s->thread, NULL);
    rtlsdr_close(s->dev);
    pthread_mutex_destroy(&s->mx); pthread_cond_destroy(&s->cv);
    free(s->ring); free(s);
}
