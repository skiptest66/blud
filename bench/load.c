// Closed-loop HTTP/1.1 keep-alive load generator: T epoll threads, C connections, P pipelined GETs.
// With LOAD_BODY set in the environment, POSTs its value as `application/json` instead.
// With LOAD_HEADERS set to a file, its lines are the request's header lines, `Host` included, in
// place of the three default ones. `headers.txt` is the set the measurements use.
// The first reply on each connection fixes the reply length; any later length change is an error.
// Prints one line: requests/s, server CPU ns per request (utime+stime from /proc/PID/stat), p50/p99
// batch latency. Server CPU per request stays meaningful even when this client is the bottleneck.
// Build: cc -O2 -pthread -o load load.c   Run: ./load PORT SERVER_PID THREADS CONNS PIPELINE SECONDS [PATH]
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
#include <time.h>
#include <unistd.h>

#define BUCKETS 8192 // 1 us each below 4096 us, then 256 us each up to 1 s; the last holds the rest
struct conn { int fd; long want, got; unsigned long t0; };
struct worker { pthread_t th; int conns; unsigned long reqs; unsigned hist[BUCKETS]; };

static int port, pipe_, path_len;
static long reply_len;
static char req[65536];
static int req_len;
static volatile int phase; // 0 warm-up, 1 measuring, 2 stop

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

static int dial(void) {
    int fd = socket(AF_INET, SOCK_STREAM, 0), on = 1;
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    if (connect(fd, (void *)&a, sizeof a)) die("connect");
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    return fd;
}
static void fire(struct conn *c) {
    c->got = 0; c->t0 = now();
    if (send(c->fd, req, req_len, MSG_NOSIGNAL) != req_len) die("send");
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
    while (phase < 2) {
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
static unsigned long cpu_ticks(int pid) {
    char p[64], s[1024]; unsigned long u = 0, k = 0;
    snprintf(p, sizeof p, "/proc/%d/stat", pid);
    FILE *f = fopen(p, "r");
    if (!f) die("server pid");
    if (fgets(s, sizeof s, f)) sscanf(strrchr(s, ')') + 2, "%*c %*d %*d %*d %*d %*d %*u %*u %*u %*u %*u %lu %lu", &u, &k);
    fclose(f);
    return u + k;
}
int main(int argc, char **argv) {
    if (argc < 7) return fprintf(stderr, "usage: load PORT SERVER_PID THREADS CONNS PIPELINE SECONDS [PATH]\n"), 2;
    port = atoi(argv[1]); int pid = atoi(argv[2]), T = atoi(argv[3]), C = atoi(argv[4]); pipe_ = atoi(argv[5]);
    double secs = atof(argv[6]); const char *path = argc > 7 ? argv[7] : "/";
    static char one[8192]; path_len = strlen(path);
    const char *body = getenv("LOAD_BODY");
    char extra[128] = "";
    const char *file = getenv("LOAD_HEADERS");
    const char *headers = file ? header_file(file) : "Host: localhost\r\nUser-Agent: load\r\nAccept: */*\r\n";
    if (body) snprintf(extra, sizeof extra, "Content-Type: application/json\r\nContent-Length: %zu\r\n", strlen(body));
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
    for (int i = 0; i < T; i++) { w[i].conns = C / T + (i < C % T); pthread_create(&w[i].th, 0, run, &w[i]); }
    usleep(300000);
    unsigned long c0 = cpu_ticks(pid), t0 = now(); phase = 1;
    usleep(secs * 1e6);
    unsigned long c1 = cpu_ticks(pid), t1 = now(); phase = 2;
    unsigned long reqs = 0, batches = 0; static unsigned long h[BUCKETS];
    for (int i = 0; i < T; i++) { pthread_join(w[i].th, 0); reqs += w[i].reqs; for (int b = 0; b < BUCKETS; b++) { h[b] += w[i].hist[b]; batches += w[i].hist[b]; } }
    unsigned long acc = 0; int p50 = -1, p99 = -1;
    for (int b = 0; b < BUCKETS; b++) { acc += h[b]; if (p50 < 0 && acc * 2 >= batches) p50 = b; if (p99 < 0 && acc * 100 >= batches * 99) p99 = b; }
    double el = (t1 - t0) / 1e9, cpu = (c1 - c0) / (double)sysconf(_SC_CLK_TCK);
    printf("rps=%.0f cpu_ns_per_req=%.0f server_cores=%.2f p50_us=%ld p99_us=%ld reply_bytes=%ld\n", reqs / el, cpu * 1e9 / reqs, cpu / el, bucket_us(p50), bucket_us(p99), reply_len);
}
