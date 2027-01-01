# Blud progress

Toolchain pin: Blood **v0.0.30** (source read at tag `v0.0.30`, commit `c28f090`). The user approved
the install. It was installed from the official installer on a cloud machine (Ubuntu 24.04, Clang 18.1.3), where a new
`blood new` project checks, tests and runs. A new machine needs the steps in README.md.

No Blood code of this framework exists yet, so none has been compiled.

## State

| Phase | State |
|---|---|
| 0 Toolchain and target number | toolchain works. `bench/rival` is not written, the target number is not measured |
| 1 One worker that serves HTTP | specified, ready to code |
| 2 Routes, workers, lasting connections | specified |
| 3 to 7 | outlined in PLAN.md |

## Done

- Design, plan and team rules.
- `bench/load.c` (client), `bench/run.sh` (interleaved driver) and `bench/probe.c` (C reference for socket patterns).
  All three build with `cc -O2` and run on this machine.

## Next

1. Coder: `bench/rival`, then measure it against `floor` (phase 0).
2. Coder: phase 1. Check the UNVERIFIED items 2 to 6 and 9 of ARCHITECTURE.md first, with a few small programs:
   they decide the shape of the code.

## Measured numbers

Blud: none. `pkg/http`: none.

C probe only, as a reference for what the kernel costs. Intel Xeon 2.60 GHz, 4 virtual CPUs, Linux 6.18.44,
loopback, server on CPU 0, client on CPUs 1-3, `cc -O2`, before the first commit, 12 interleaved rounds of 0.7 s:
pattern `reread` takes 5880 ns CPU per request [5283-14564] at 64 connections and 442 ns [397-654] with 16 pipelined.
Full table and command: ARCHITECTURE.md section 1.

Spread between rounds is up to 2-3x on this shared machine. Treat any single run as noise.

## Deviations from the plan

None yet. The coder adds them here: what, why, which file.

## Open questions

- How large is the user-space share of `pkg/http`? It decides whether phase 3 or phase 4 comes first (phase 0).
- Handlers cannot do I/O, because Blood trait methods cannot declare `needs`. Phase 7 plans a second entry point.
  Should it come earlier?
- The items marked UNVERIFIED in ARCHITECTURE.md section 12.
