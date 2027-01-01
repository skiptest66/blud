// Runs a command without io_uring, as in a container with Docker's default seccomp profile: its three
// system calls fail with EPERM, or with ENOSYS if the first argument is `-n`.
//
//     cc -O2 -o noring bench/noring.c        noring [-n] COMMAND [ARGUMENTS...]
#include <errno.h>
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(int argc, char **argv) {
    int error = EPERM, first = 1;
    if (argc > 1 && !strcmp(argv[1], "-n")) error = ENOSYS, first = 2;
    if (argc <= first) return fprintf(stderr, "usage: %s [-n] COMMAND [ARGUMENTS...]\n", argv[0]), 2;
    struct sock_filter code[] = {
        BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(struct seccomp_data, nr)),
        BPF_JUMP(BPF_JMP | BPF_JGE | BPF_K, __NR_io_uring_setup, 0, 2),
        BPF_JUMP(BPF_JMP | BPF_JGT | BPF_K, __NR_io_uring_register, 1, 0),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | error),
        BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    struct sock_fprog filter = {sizeof code / sizeof *code, code};
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) || prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &filter))
        return perror("seccomp"), 1;
    execvp(argv[first], argv + first);
    return perror(argv[first]), 127;
}
