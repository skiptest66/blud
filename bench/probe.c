// Design probe, not framework code: one thread, one listener, one fixed reply, several I/O patterns.
// It bounds what the socket pattern alone costs, with no parser, router or handler in the way.
//   mshot     : multishot RECV into provided buffers + SEND SQE, wait for 1 completion
//   mshot-n   : the same, but wait for (SENDs queued this turn + 1), so replies alone never wake it
//   mshot-skip: the same with IOSQE_CQE_SKIP_SUCCESS on SEND (std.sys.Uring cannot do this)
//   mshot-sys : multishot RECV + plain send(2)
//   poll      : multishot POLL_ADD, recv(2), SEND SQE, recv(2) again after the send, one TIMEOUT SQE
//               and two clock reads per turn (the pattern read in pkg/http)
//   poll-sys  : multishot POLL_ADD, recv(2), send(2)
//   epoll     : epoll_wait, recv(2), send(2)
//   epoll-et  : the same, edge-triggered
//   mshot-spin: mshot, but a turn that did work is followed by a non-blocking one (16 empty turns, then block)
//   reread    : `poll` without the TIMEOUT SQE and the clock reads
//   reread-off: `reread`, but a socket is only polled while its re-read came back empty (one-shot POLL_ADD)
//   ep-batch  : epoll-et in phases: recv all ready, send all, recv those again, wait only when all are empty
// Build: cc -O2 -o probe probe.c     Run: ./probe MODE PORT
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <linux/io_uring.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define SQN 512u
#define CQN 2048u
#define NBUF 128u
#define BUFSZ 16384u
#define MAXFD 65536
#define SLAB 65536
enum { ACCEPT = 1, RECV, SEND, POLLIN_, TMO };

static const char REPLY[] =
    "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nDate: Fri, 01 Jan 2027 00:00:00 GMT\r\nContent-Length: 2\r\n\r\nok";
#define RLEN (sizeof REPLY - 1)

static char *tx[MAXFD];
static unsigned char busy[MAXFD];
static char scratch[BUFSZ];

static unsigned long enters, recvs, empties, sends_, reqs; // printed on SIGTERM
static void bye(int sig) {
    (void)sig;
    fprintf(stderr, "per 1000 requests: waits=%lu recv=%lu recv_empty=%lu send=%lu\n", enters * 1000 / reqs, recvs * 1000 / reqs, empties * 1000 / reqs, sends_ * 1000 / reqs);
    _exit(0);
}
static void die(const char *w) { perror(w); exit(1); }
static unsigned long now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ul + t.tv_nsec; }

static int listener(int port) {
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0), on = 1;
    struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on);
    if (bind(fd, (void *)&a, sizeof a) || listen(fd, 1024)) die("listen");
    return fd;
}

// Counts request ends in `n` bytes. The probe assumes no request is split across reads.
static unsigned heads(const char *b, int n) {
    unsigned k = 0;
    const char *p = b, *e = b + n;
    while (p < e && (p = memmem(p, e - p, "\r\n\r\n", 4))) { k++; p += 4; }
    return k;
}
static int fill(int fd, unsigned k) {
    reqs += k; sends_++;
    if (!tx[fd]) tx[fd] = malloc(SLAB);
    for (unsigned i = 0; i < k; i++) memcpy(tx[fd] + i * RLEN, REPLY, RLEN);
    return k * RLEN;
}

static int rfd;
static unsigned *sqh, *sqt, *cqh, *cqt, sqm, cqm, tail, pend;
static struct io_uring_sqe *sqes;
static struct io_uring_cqe *cqes;
static struct io_uring_buf_ring *br;
static char *pool;
static unsigned short brt;

static void ring_open(void) {
    struct io_uring_params p = {.cq_entries = CQN, .flags = IORING_SETUP_SINGLE_ISSUER | IORING_SETUP_SUBMIT_ALL | IORING_SETUP_CQSIZE | IORING_SETUP_DEFER_TASKRUN};
    rfd = syscall(SYS_io_uring_setup, SQN, &p);
    if (rfd < 0) die("io_uring_setup");
    size_t sz = p.cq_off.cqes + p.cq_entries * sizeof *cqes, s2 = p.sq_off.array + p.sq_entries * 4;
    char *m = mmap(0, sz > s2 ? sz : s2, 3, MAP_SHARED, rfd, IORING_OFF_SQ_RING);
    sqes = mmap(0, p.sq_entries * sizeof *sqes, 3, MAP_SHARED, rfd, IORING_OFF_SQES);
    sqh = (void *)(m + p.sq_off.head); sqt = (void *)(m + p.sq_off.tail); sqm = *(unsigned *)(m + p.sq_off.ring_mask);
    cqh = (void *)(m + p.cq_off.head); cqt = (void *)(m + p.cq_off.tail); cqm = *(unsigned *)(m + p.cq_off.ring_mask);
    cqes = (void *)(m + p.cq_off.cqes);
    for (unsigned i = 0; i < p.sq_entries; i++) ((unsigned *)(m + p.sq_off.array))[i] = i;
    br = mmap(0, 4096, 3, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    pool = mmap(0, NBUF * BUFSZ, 3, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    struct io_uring_buf_reg r = {.ring_addr = (unsigned long)br, .ring_entries = NBUF};
    if (syscall(SYS_io_uring_register, rfd, IORING_REGISTER_PBUF_RING, &r, 1)) die("pbuf ring");
}
static void give(unsigned short bid) {
    struct io_uring_buf *b = &br->bufs[brt & (NBUF - 1)];
    b->addr = (unsigned long)(pool + bid * BUFSZ); b->len = BUFSZ; b->bid = bid; brt++;
}
static void enter(unsigned min) {
    enters++;
    __atomic_store_n(&br->tail, brt, __ATOMIC_RELEASE);
    __atomic_store_n(sqt, tail, __ATOMIC_RELEASE);
    int rc = syscall(SYS_io_uring_enter, rfd, pend, min, IORING_ENTER_GETEVENTS, 0, 0);
    if (rc < 0 && errno != EINTR) die("enter");
    pend = tail - __atomic_load_n(sqh, __ATOMIC_ACQUIRE);
}
static struct io_uring_sqe *sqe(int op, int fd, unsigned long tag) {
    if (pend == SQN) enter(0);
    struct io_uring_sqe *s = &sqes[tail++ & sqm];
    memset(s, 0, sizeof *s);
    s->opcode = op; s->fd = fd; s->user_data = tag << 32 | (unsigned)fd; pend++;
    return s;
}
static void arm_accept(int l) { sqe(IORING_OP_ACCEPT, l, ACCEPT)->accept_flags = SOCK_NONBLOCK; }
static void arm_recv(int fd) { struct io_uring_sqe *s = sqe(IORING_OP_RECV, fd, RECV); s->flags = IOSQE_BUFFER_SELECT; s->ioprio = IORING_RECV_MULTISHOT; }
static void arm_poll(int fd) { struct io_uring_sqe *s = sqe(IORING_OP_POLL_ADD, fd, POLLIN_); s->len = IORING_POLL_ADD_MULTI; s->poll32_events = POLLIN | POLLRDHUP; }
static void arm_send(int fd, int n) { struct io_uring_sqe *s = sqe(IORING_OP_SEND, fd, SEND); s->addr = (unsigned long)tx[fd]; s->len = n; s->msg_flags = MSG_NOSIGNAL; }

static int rd(int fd) {
    int n = recv(fd, scratch, sizeof scratch, 0);
    recvs++; empties += n < 0;
    return n;
}
static int oneshot;
static void arm_poll1(int fd) { arm_poll(fd); sqes[(tail - 1) & sqm].len = 0; }
static int drain(int fd) { // the `poll` mode read: returns 0 when the socket ended
    int n = rd(fd);
    if (oneshot && n < 0 && errno == EAGAIN) arm_poll1(fd);
    if (n == 0 || (n < 0 && errno != EAGAIN)) return 0;
    if (n > 0) { arm_send(fd, fill(fd, heads(scratch, n))); busy[fd] = 1; }
    return 1;
}

enum { M_SEND, M_COUNT, M_SKIP, M_SYS, M_SPIN, M_BARE, M_OFF };
static void reply(int fd, int n, int how) {
    if (how == M_SYS) { if (send(fd, tx[fd], n, MSG_NOSIGNAL) != n) die("send"); return; }
    arm_send(fd, n);
    if (how == M_SKIP) sqes[(tail - 1) & sqm].flags = IOSQE_CQE_SKIP_SUCCESS;
}

static void run_ring(int l, int polling, int how) {
    unsigned sends = 0, idle = 99;
    oneshot = how == M_OFF;
    int clocked = polling && how == M_SEND;
    struct __kernel_timespec ts = {.tv_sec = 5};
    int tmo = 0;
    ring_open();
    for (unsigned i = 0; i < NBUF; i++) give(i);
    arm_accept(l);
    for (;;) {
        if (clocked) {
            (void)now();
            if (!tmo) { struct io_uring_sqe *s = sqe(IORING_OP_TIMEOUT, -1, TMO); s->addr = (unsigned long)&ts; s->len = 1; s->off = 1; tmo = 1; }
        }
        enter(how == M_COUNT ? sends + 1 : how == M_SPIN && idle < 16 ? 0 : 1);
        idle = sends ? 0 : idle + 1;
        sends = 0;
        if (clocked) (void)now();
        unsigned h = *cqh, t = __atomic_load_n(cqt, __ATOMIC_ACQUIRE);
        for (; h != t; h++) {
            struct io_uring_cqe *c = &cqes[h & cqm];
            int op = c->user_data >> 32, fd = (int)c->user_data, res = c->res;
            if (op == TMO) tmo = 0;
            else if (op == ACCEPT) {
                if (res >= 0) { if (oneshot) arm_poll1(res); else if (polling) arm_poll(res); else arm_recv(res); }
                arm_accept(l);
            } else if (op == RECV) {
                if (res > 0) {
                    unsigned short bid = c->flags >> IORING_CQE_BUFFER_SHIFT;
                    memcpy(scratch, pool + bid * BUFSZ, res); // std.sys.Uring only offers a copy
                    give(bid);
                    reply(fd, fill(fd, heads(scratch, res)), how);
                    sends++;
                } else if (res != -ENOBUFS) { close(fd); continue; }
                if (!(c->flags & IORING_CQE_F_MORE)) arm_recv(fd);
            } else if (op == POLLIN_) {
                if (!oneshot && !(c->flags & IORING_CQE_F_MORE)) { close(fd); continue; }
                if (how == M_SYS) {
                    int n = rd(fd);
                    if (n > 0) reply(fd, fill(fd, heads(scratch, n)), M_SYS);
                    else if (n == 0) shutdown(fd, SHUT_RDWR);
                } else if (!busy[fd] && !drain(fd)) shutdown(fd, SHUT_RDWR);
            } else if (op == SEND && polling) { busy[fd] = 0; drain(fd); }
        }
        __atomic_store_n(cqh, h, __ATOMIC_RELEASE);
    }
}

static void run_epoll(int l, unsigned et) {
    int ep = epoll_create1(0);
    struct epoll_event e = {.events = EPOLLIN, .data.fd = l}, ev[512];
    epoll_ctl(ep, EPOLL_CTL_ADD, l, &e);
    for (;;) {
        int n = epoll_wait(ep, ev, 512, -1);
        enters++;
        for (int i = 0; i < n; i++) {
            int fd = ev[i].data.fd;
            if (fd == l) {
                int c = accept4(l, 0, 0, SOCK_NONBLOCK);
                if (c >= 0) { e.events = EPOLLIN | et; e.data.fd = c; epoll_ctl(ep, EPOLL_CTL_ADD, c, &e); }
                continue;
            }
            int r = rd(fd);
            if (r <= 0) { close(fd); continue; }
            int k = fill(fd, heads(scratch, r));
            if (send(fd, tx[fd], k, MSG_NOSIGNAL) != k) die("send");
        }
    }
}

static void run_phases(int l) {
    static int hot[MAXFD], len[MAXFD];
    static unsigned char queued[MAXFD];
    int ep = epoll_create1(0), n = 0;
    struct epoll_event e = {.events = EPOLLIN, .data.fd = l}, ev[512];
    epoll_ctl(ep, EPOLL_CTL_ADD, l, &e);
    for (;;) {
        int k = epoll_wait(ep, ev, 512, n ? 0 : -1);
        enters++;
        for (int i = 0; i < k; i++) {
            int fd = ev[i].data.fd;
            if (fd == l) {
                int c = accept4(l, 0, 0, SOCK_NONBLOCK);
                if (c >= 0) { e.events = EPOLLIN | EPOLLET; e.data.fd = c; epoll_ctl(ep, EPOLL_CTL_ADD, c, &e); }
            } else if (!queued[fd]) { queued[fd] = 1; hot[n++] = fd; }
        }
        for (int i = 0; i < n;) {
            int fd = hot[i], r = rd(fd);
            if (r > 0) { len[fd] = fill(fd, heads(scratch, r)); i++; continue; }
            queued[fd] = 0; hot[i] = hot[--n];
            if (r == 0) close(fd);
        }
        for (int i = 0; i < n; i++) if (send(hot[i], tx[hot[i]], len[hot[i]], MSG_NOSIGNAL) != len[hot[i]]) die("send");
    }
}

int main(int argc, char **argv) {
    if (argc < 3) return fprintf(stderr, "usage: probe MODE PORT\n"), 2;
    int l = listener(atoi(argv[2]));
    signal(SIGTERM, bye);
    const char *m = argv[1];
    if (!strcmp(m, "epoll")) run_epoll(l, 0);
    if (!strcmp(m, "epoll-et")) run_epoll(l, EPOLLET);
    if (!strcmp(m, "ep-batch")) run_phases(l);
    if (!strcmp(m, "mshot")) run_ring(l, 0, M_SEND);
    if (!strcmp(m, "mshot-n")) run_ring(l, 0, M_COUNT);
    if (!strcmp(m, "mshot-skip")) run_ring(l, 0, M_SKIP);
    if (!strcmp(m, "mshot-sys")) run_ring(l, 0, M_SYS);
    if (!strcmp(m, "mshot-spin")) run_ring(l, 0, M_SPIN);
    if (!strcmp(m, "poll")) run_ring(l, 1, M_SEND);
    if (!strcmp(m, "poll-sys")) run_ring(l, 1, M_SYS);
    if (!strcmp(m, "reread")) run_ring(l, 1, M_BARE);
    if (!strcmp(m, "reread-off")) run_ring(l, 1, M_OFF);
    return fprintf(stderr, "unknown mode\n"), 2;
}
