// How many completions of ready sockets one `io_uring_enter` adds. N socket pairs get a multishot
// POLL_ADD each in a ring set up as Blud's (SINGLE_ISSUER and DEFER_TASKRUN), then one byte each. Each
// further call waits for MIN_COMPLETE, and the completions it added are printed until all N are there.
// No completion is consumed, so MIN_COMPLETE counts from the first one and may be at most N.
//
//     cc -O2 -o waits bench/waits.c        waits N MIN_COMPLETE
#define _GNU_SOURCE
#include <linux/io_uring.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <unistd.h>

// Two descriptors each, so that N pairs stay under the usual limit of 1024.
#define MAXN 500

static void die(const char *what) { perror(what); exit(1); }

int main(int argc, char **argv) {
    int n = argc == 3 ? atoi(argv[1]) : 0, min = argc == 3 ? atoi(argv[2]) : 0;
    if (n < 1 || n > MAXN || min < 0 || min > n) return fprintf(stderr, "usage: %s N MIN_COMPLETE\n", argv[0]), 2;
    struct io_uring_params p = {.flags = IORING_SETUP_SINGLE_ISSUER | IORING_SETUP_DEFER_TASKRUN};
    int ring = syscall(SYS_io_uring_setup, MAXN, &p);
    if (ring < 0) die("io_uring_setup");
    char *sq = mmap(0, p.sq_off.array + p.sq_entries * sizeof(unsigned), PROT_READ | PROT_WRITE, MAP_SHARED, ring, IORING_OFF_SQ_RING);
    char *cq = mmap(0, p.cq_off.cqes + p.cq_entries * sizeof(struct io_uring_cqe), PROT_READ | PROT_WRITE, MAP_SHARED, ring, IORING_OFF_CQ_RING);
    struct io_uring_sqe *sqes = mmap(0, p.sq_entries * sizeof *sqes, PROT_READ | PROT_WRITE, MAP_SHARED, ring, IORING_OFF_SQES);
    if (sq == MAP_FAILED || cq == MAP_FAILED || sqes == MAP_FAILED) die("mmap");
    unsigned *sq_tail = (void *)(sq + p.sq_off.tail), *array = (void *)(sq + p.sq_off.array);
    unsigned *cq_tail = (void *)(cq + p.cq_off.tail);

    static int pairs[MAXN][2];
    for (int i = 0; i < n; i++) {
        if (socketpair(AF_UNIX, SOCK_STREAM, 0, pairs[i])) die("socketpair");
        sqes[i] = (struct io_uring_sqe){.opcode = IORING_OP_POLL_ADD, .fd = pairs[i][0], .len = IORING_POLL_ADD_MULTI,
                                        .poll32_events = POLLIN, .user_data = i};
        array[i] = i;
    }
    __atomic_store_n(sq_tail, n, __ATOMIC_RELEASE);
    if (syscall(SYS_io_uring_enter, ring, n, 0, IORING_ENTER_GETEVENTS, 0, 0) != n) die("io_uring_enter");
    for (int i = 0; i < n; i++)
        if (write(pairs[i][1], "x", 1) != 1) die("write");

    printf("%d ready, min_complete %d:", n, min);
    unsigned seen = __atomic_load_n(cq_tail, __ATOMIC_ACQUIRE);
    // Every call that adds nothing counts too, so the bound ends a kernel that stops short.
    for (int i = 0; i < n && seen < (unsigned)n; i++) {
        if (syscall(SYS_io_uring_enter, ring, 0, min, IORING_ENTER_GETEVENTS, 0, 0) < 0) die("\nio_uring_enter");
        unsigned now = __atomic_load_n(cq_tail, __ATOMIC_ACQUIRE);
        printf(" %u", now - seen);
        seen = now;
    }
    puts("");
    return seen < (unsigned)n;
}
