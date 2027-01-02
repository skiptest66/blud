// HTTP/1.1 load generator: T epoll threads, C connections, P pipelined GETs. Without LOAD_RATE the loop is
// closed: every connection asks again at once, which measures capacity.
// LOAD_RATE=N sends N requests a second over all threads instead, with PIPELINE 1. Arrivals are Poisson with a
// fixed seed per thread, so every server sees the same ones. An arrival takes the connection that has been free
// for longest. If none is free it waits, and its latency runs from the time it was due. The client spins and
// does not wake late.
// LOAD_CLOSE=1, with a rate only: each request opens a connection, sends `Connection: close` and reads to the
// end. CONNS then bounds the connections open at once, and latency includes `connect`.
// LOAD_TAIL=S keeps the load up for S seconds after the measured ones, for a second client that still measures.
// Requests whose reply is not whole when the measured seconds end are left out, of the count and the latencies.
// With LOAD_BODY set in the environment, POSTs its value as `application/json` instead.
// With LOAD_HEADERS set to a file, its lines are the request's header lines, `Host` included, in
// place of the three default ones. `headers.txt` is the set the measurements use.
// The first reply on each connection fixes the reply length; any later length change is an error.
// Prints one line: requests/s, server CPU ns per request (the CPU clock of SERVER_PID), server cores, p50/p99
// batch latency, reply bytes, p99.9 and largest latency, the p99 of the lag (how late the client sent, from
// when the request was due and a connection free), the CPU time the host took from all CPUs meanwhile, in
// percent of one CPU, the requests a second that were due, and the busy cores of this client itself. Server CPU
// per request stays meaningful even when this client is the bottleneck.
// Build: cc -O2 -pthread -o load load.c -lm   Run: ./load PORT SERVER_PID THREADS CONNS PIPELINE SECONDS [PATH]
// A PORT with a `/` in it is the path of a Unix stream socket.
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/tcp.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <math.h>

#define BUCKETS 8192 // 1 us each below 4096 us, then 256 us each up to 1 s; the last holds the rest
struct conn { int fd, asked; long want, got; unsigned long t0; };
struct worker { pthread_t th; int id, conns; unsigned long reqs; double start; unsigned hist[BUCKETS], lag[BUCKETS]; };

static int pipe_, closing;
static long reply_len;
static char req[65536];
static int req_len;
static double rate; // requests/s of one thread, 0 for a closed loop
static volatile unsigned long t0, t1; // the measured window
static volatile int phase; // 0 warm-up, 1 measuring, 2 the tail, 3 stop

static int bucket(unsigned long us) {
    unsigned long b = us < 4096 ? us : 4096 + (us - 4096) / 256;
    return b < BUCKETS ? b : BUCKETS - 1;
}
static long bucket_us(int b) { return b < 4096 ? b : 4096 + (b - 4096) * 256L; }
static void die(const char *w) { perror(w); exit(1); }
// The non-empty lines of the file, each ended with CRLF.
static const char *header_file(const char *name) {
    static char out[4096];
    char line[1024];
    size_t n = 0;
    FILE *f = fopen(name, "r");
    if (!f) die(name);
    while (fgets(line, sizeof line, f)) {
        int len = strcspn(line, "\r\n");
        if (!len) continue;
        if (n + len + 3 > sizeof out) { fprintf(stderr, "headers too large\n"); exit(2); }
        n += sprintf(out + n, "%.*s\r\n", len, line);
    }
    fclose(f);
    return out;
}
static unsigned long now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ul + t.tv_nsec; }

static union { struct sockaddr sa; struct sockaddr_in in; struct sockaddr_un un; } server;
static socklen_t server_len;
static void server_at(const char *at) {
    if (!strchr(at, '/')) {
        server.in = (struct sockaddr_in){.sin_family = AF_INET, .sin_port = htons(atoi(at)), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
        server_len = sizeof server.in;
        return;
    }
    if (strlen(at) >= sizeof server.un.sun_path) { fprintf(stderr, "socket path too long\n"); exit(2); }
    server.un.sun_family = AF_UNIX; strcpy(server.un.sun_path, at);
    server_len = sizeof server.un;
}
static int dial(void) {
    int fd = socket(server.sa.sa_family, SOCK_STREAM, 0), on = 1;
    if (connect(fd, &server.sa, server_len)) die("connect");
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    return fd;
}
static void fire(struct conn *c) {
    c->got = 0; c->t0 = now();
    if (send(c->fd, req, req_len, MSG_NOSIGNAL) != req_len) die("send");
}
// Starts a connection for one request; it is sent when the socket turns writable.
static void dial_async(int ep, struct conn *c) {
    c->fd = socket(server.sa.sa_family, SOCK_STREAM | SOCK_NONBLOCK, 0); c->got = 0; c->asked = 0;
    if (c->fd < 0) die("socket");
    if (connect(c->fd, &server.sa, server_len) && errno != EINPROGRESS) die("connect");
    struct epoll_event e = {.events = EPOLLOUT, .data.ptr = c};
    epoll_ctl(ep, EPOLL_CTL_ADD, c->fd, &e);
}
static void ask(int ep, struct conn *c) {
    int error = 0; socklen_t len = sizeof error;
    getsockopt(c->fd, SOL_SOCKET, SO_ERROR, &error, &len);
    if (error) errno = error, die("connect");
    if (send(c->fd, req, req_len, MSG_NOSIGNAL) != req_len) die("send");
    c->asked = 1;
    struct epoll_event e = {.events = EPOLLIN, .data.ptr = c};
    epoll_ctl(ep, EPOLL_CTL_MOD, c->fd, &e);
}
// The time from one arrival of a thread to its next, in ns.
static double gap(unsigned short *seed) { return -log(1 - erand48(seed)) * 1e9 / rate; }
// Arrivals at a fixed rate, see the top of the file.
static void *run_rate(void *arg) {
    struct worker *w = arg;
    struct conn *cs = calloc(w->conns, sizeof *cs), **idle = calloc(w->conns, sizeof *idle);
    unsigned long *since = calloc(w->conns, sizeof *since);
    struct epoll_event ev[256];
    static __thread char buf[1 << 18];
    unsigned head = 0, count = w->conns;
    unsigned short seed[3] = {1, 2, w->id};
    int ep = epoll_create1(0);
    for (int i = 0; i < w->conns; i++) {
        cs[i].want = reply_len; idle[i] = &cs[i];
        if (closing) continue;
        cs[i].fd = dial();
        struct epoll_event e = {.events = EPOLLIN, .data.ptr = &cs[i]};
        epoll_ctl(ep, EPOLL_CTL_ADD, cs[i].fd, &e);
    }
    double due = w->start = now();
    while (phase < 3) {
        unsigned long t = now();
        while (count && due <= t) {
            struct conn *c = idle[head]; unsigned long free_at = since[head];
            head = (head + 1) % w->conns; count--;
            if (closing) dial_async(ep, c); else fire(c);
            c->t0 = due;
            unsigned long from = free_at > due ? free_at : due, sent = now();
            if (phase == 1) w->lag[bucket((sent - from) / 1000)]++;
            due += gap(seed);
            t = sent;
        }
        int n = epoll_wait(ep, ev, 256, 0);
        for (int i = 0; i < n; i++) {
            struct conn *c = ev[i].data.ptr;
            if (closing && !c->asked) { ask(ep, c); continue; }
            long r = recv(c->fd, buf, sizeof buf, 0);
            if (r < 0 || (!r && !closing)) die("server closed");
            if (!c->got && r >= 12 && memcmp(buf, "HTTP/1.1 200", 12)) { fprintf(stderr, "bad reply\n"); exit(1); }
            c->got += r;
            if (c->got > c->want) { fprintf(stderr, "reply length changed\n"); exit(1); }
            // With LOAD_CLOSE the reply ends where the connection does.
            if (closing ? r > 0 : c->got < c->want) continue;
            if (closing) {
                if (c->got < c->want) { fprintf(stderr, "short reply\n"); exit(1); }
                close(c->fd);
            }
            unsigned long end = now();
            if (phase == 1) { w->reqs++; w->hist[bucket((end - c->t0) / 1000)]++; }
            unsigned at = (head + count) % w->conns;
            idle[at] = c; since[at] = end; count++;
        }
    }
    return 0;
}
static void *run(void *arg) {
    struct worker *w = arg;
    struct conn *cs = calloc(w->conns, sizeof *cs);
    struct epoll_event ev[256];
    static __thread char buf[1 << 18];
    int ep = epoll_create1(0);
    for (int i = 0; i < w->conns; i++) {
        cs[i].fd = dial(); cs[i].want = reply_len * pipe_;
        struct epoll_event e = {.events = EPOLLIN, .data.ptr = &cs[i]};
        epoll_ctl(ep, EPOLL_CTL_ADD, cs[i].fd, &e);
        fire(&cs[i]);
    }
    while (phase < 3) {
        int n = epoll_wait(ep, ev, 256, 100);
        for (int i = 0; i < n; i++) {
            struct conn *c = ev[i].data.ptr;
            long r = recv(c->fd, buf, sizeof buf, 0);
            if (r <= 0) die("server closed");
            c->got += r;
            if (c->got > c->want) { fprintf(stderr, "reply length changed\n"); exit(1); }
            if (c->got < c->want) continue;
            if (memcmp(buf, "HTTP/1.1 200", 12) && r == c->want) { fprintf(stderr, "bad reply\n"); exit(1); }
            if (phase == 1) {
                unsigned long us = (now() - c->t0) / 1000;
                w->reqs += pipe_; w->hist[bucket(us)]++;
            }
            fire(c);
        }
    }
    return 0;
}
static unsigned long steal_ticks(void) {
    unsigned long v[8] = {0}; FILE *f = fopen("/proc/stat", "r");
    if (f) { if (fscanf(f, "cpu %lu %lu %lu %lu %lu %lu %lu %lu", v, v+1, v+2, v+3, v+4, v+5, v+6, v+7)) {} fclose(f); }
    return v[7];
}
static unsigned long cpu_ns(int pid) {
    clockid_t c; struct timespec t;
    if (clock_getcpuclockid(pid, &c) || clock_gettime(c, &t)) die("server pid");
    return t.tv_sec * 1000000000ul + t.tv_nsec;
}
int main(int argc, char **argv) {
    if (argc < 7) return fprintf(stderr, "usage: load PORT SERVER_PID THREADS CONNS PIPELINE SECONDS [PATH]\n"), 2;
    server_at(argv[1]); int pid = atoi(argv[2]), T = atoi(argv[3]), C = atoi(argv[4]); pipe_ = atoi(argv[5]);
    double secs = atof(argv[6]); const char *path = argc > 7 ? argv[7] : "/";
    static char one[8192];
    const char *body = getenv("LOAD_BODY");
    char extra[128] = "";
    const char *rt = getenv("LOAD_RATE"), *cl = getenv("LOAD_CLOSE");
    double total = rt ? atof(rt) : 0; rate = total / T; closing = cl && atoi(cl);
    if (total > 0 && pipe_ != 1) { fprintf(stderr, "LOAD_RATE needs PIPELINE 1\n"); return 2; }
    if (closing && total <= 0) { fprintf(stderr, "LOAD_CLOSE needs LOAD_RATE\n"); return 2; }
    const char *file = getenv("LOAD_HEADERS");
    const char *headers = file ? header_file(file) : "Host: localhost\r\nUser-Agent: load\r\nAccept: */*\r\n";
    if (body) snprintf(extra, sizeof extra, "Content-Type: application/json\r\nContent-Length: %zu\r\n", strlen(body));
    if (closing) strcat(extra, "Connection: close\r\n");
    int n = snprintf(one, sizeof one, "%s %s HTTP/1.1\r\n%s%s\r\n%s",
                     body ? "POST" : "GET", path, headers, extra, body ? body : "");
    if (n >= (int)sizeof one || (long)n * pipe_ > (long)sizeof req) { fprintf(stderr, "request too large\n"); return 2; }
    for (int i = 0; i < pipe_; i++) { memcpy(req + req_len, one, n); req_len += n; }
    int fd = dial(); static char first[1 << 18]; long got = 0;
    if (send(fd, one, n, 0) != n) die("send");
    // The whole first reply: its head and as many body bytes as Content-Length says.
    while (!reply_len || got < reply_len) {
        long r = recv(fd, first + got, sizeof first - 1 - got, 0);
        if (r <= 0) break;
        got += r; first[got] = 0;
        char *end = strstr(first, "\r\n\r\n"), *length = strstr(first, "Content-Length:");
        if (end && length && length < end) reply_len = end + 4 - first + strtol(length + 15, 0, 10);
    }
    close(fd);
    if (!reply_len || got != reply_len || memcmp(first, "HTTP/1.1 200", 12)) { fprintf(stderr, "first reply is not a whole 200\n"); return 1; }
    struct worker *w = calloc(T, sizeof *w);
    for (int i = 0; i < T; i++) { w[i].id = i; w[i].conns = C / T + (i < C % T); pthread_create(&w[i].th, 0, rate > 0 ? run_rate : run, &w[i]); }
    usleep(300000);
    unsigned long s0 = steal_ticks(), c0 = cpu_ns(pid), own0 = cpu_ns(getpid()); t0 = now(); phase = 1;
    usleep(secs * 1e6);
    unsigned long c1 = cpu_ns(pid), own1 = cpu_ns(getpid()); t1 = now(); unsigned long s1 = steal_ticks(); phase = 2;
    const char *tail = getenv("LOAD_TAIL");
    if (tail) usleep(atof(tail) * 1e6);
    phase = 3;
    unsigned long reqs = 0, batches = 0, lags = 0; static unsigned long h[BUCKETS], g[BUCKETS];
    for (int i = 0; i < T; i++) { pthread_join(w[i].th, 0); reqs += w[i].reqs; for (int b = 0; b < BUCKETS; b++) { h[b] += w[i].hist[b]; batches += w[i].hist[b]; g[b] += w[i].lag[b]; lags += w[i].lag[b]; } }
    unsigned long acc = 0; int p50 = -1, p99 = -1, p999 = -1, max = 0, l99 = -1;
    for (int b = 0; b < BUCKETS; b++) { acc += h[b]; if (h[b]) max = b; if (p50 < 0 && acc * 2 >= batches) p50 = b; if (p99 < 0 && acc * 100 >= batches * 99) p99 = b; if (p999 < 0 && acc * 1000 >= batches * 999) p999 = b; }
    acc = 0; for (int b = 0; b < BUCKETS; b++) { acc += g[b]; if (l99 < 0 && acc * 100 >= lags * 99) l99 = b; }
    double el = (t1 - t0) / 1e9, cpu = (c1 - c0) / 1e9, steal = (s1 - s0) * 100.0 / sysconf(_SC_CLK_TCK) / el;
    // The arrivals that were due in the window, drawn again from the same seeds.
    unsigned long due = 0;
    for (int i = 0; rate > 0 && i < T; i++) {
        unsigned short seed[3] = {1, 2, i};
        for (double d = w[i].start; d < t1; d += gap(seed)) due += d >= t0;
    }
    printf("rps=%.0f cpu_ns_per_req=%.0f server_cores=%.2f p50_us=%ld p99_us=%ld reply_bytes=%ld p999_us=%ld max_us=%ld lag99_us=%ld steal_pct=%.1f due_rps=%.0f client_cores=%.2f\n", reqs / el, cpu * 1e9 / reqs, cpu / el, bucket_us(p50), bucket_us(p99), reply_len, bucket_us(p999), bucket_us(max), bucket_us(l99), steal, due / el, (own1 - own0) / 1e9 / el);
}
