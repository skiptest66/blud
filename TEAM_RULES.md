# Blud team rules

Blud is an HTTP/1.1 framework for Blood v0.0.30. It has one goal: fewer CPU nanoseconds per request than
`pkg/http`. When two designs both work, the measured faster one wins. Speed of delivery beats stability,
and a running program beats a tested one.

## Roles

At most 3 agents run at once, across all roles and helpers.

| Role | Does | Does not |
|---|---|---|
| Owner (Opus, xhigh) | Owns ARCHITECTURE.md and PLAN.md. Specifies each phase before coding starts, settles design questions, decides from benchmark results what comes next. | Write framework code. |
| Coder (Sonnet, high) | Implements one phase exactly as PLAN.md states it. Runs the acceptance check. Updates PROGRESS.md. | Change a public signature, the file list or a dependency without the owner's answer. |
| Reviewer (Opus, high) | Reviews one phase diff against the checklist below. Returns findings as `file:line, problem, fix`. | Rewrite the code, or ask for work that the phase postpones. |

The coordinator starts agents, commits and pushes. Agents do not push, and contact nobody.

## Phase loop

1. **Plan.** The owner details the phase in PLAN.md: files, types, signatures, algorithm, acceptance check.
2. **Implement.** The coder writes it. If the plan is wrong or a std API behaves differently, the coder
   picks the smallest change that works, writes it under "Deviations" in PROGRESS.md and carries on.
   Only a change of public API, threading model or I/O pattern stops for the owner.
3. **Review.** One pass over the whole diff. Every finding is `must` (wrong, unsafe or slower) or `may`.
4. **Fix.** The coder fixes every `must`. A `may` is fixed if it takes under five minutes, otherwise dropped.
   The reviewer checks the `must` fixes only. There is no third round: the owner decides what is left.
5. **Commit** to `main`, one commit per phase or per finished optimization, and update PROGRESS.md.

A phase that is blocked for an hour is cut down to what runs, and the rest goes to the next phase.

## Definition of done for a phase

- `blood check` passes and the release binary builds.
- The acceptance check in PLAN.md ran, and its command and output are in PROGRESS.md.
- From phase 2 on, the benchmark ran against the previous commit and `pkg/http`, interleaved.
- No open `must` finding.
- No commented-out code, no `TODO` without a phase number, no unused function.

## Performance rules

1. Never write a number nobody measured. Say "expected" or "unmeasured" instead.
2. Every number carries: machine (CPU, cores, kernel), commit, build command, run command, rounds, and the
   median with min and max. One run is not a result.
3. The main metric is **server CPU nanoseconds per request** (utime+stime over requests), because the client
   can be the bottleneck on a 4-core machine. Requests per second comes second, p99 latency third.
4. Compare interleaved (A, B, A, B, ...) on the same machine with the same client, pinning and payload.
   This machine is a shared VM and single runs differ by up to 2x: use at least 10 rounds.
5. One change per measurement. An optimization whose median gain is inside the noise is reverted,
   unless it also removes code.
6. Steady state means zero heap allocations per request: `std.perf.heap_allocs()` stays flat per worker.
7. Count syscalls with `strace -f -c`, never while timing.
8. Read the assembly of the hot path (`blood profile ENTRY --fn NAME --asm`) before hand-tuning it.

## Blood rules

- Use only forms that exist in `std` or `pkg` at tag v0.0.30. Cite the file in the review when one is unusual.
- `@overflow(wrap)` only on functions whose arithmetic is bounded by a checked length, and say by which.
- A trap kills the process. Bytes from the network never reach an index, slice, subtraction or `to_str`
  without a check first. Violations are always `must`.
- Hot path (everything between a completion and the queued reply): no `.clone()`, `str` building, `Map`,
  `Vec.get`, `to_str`, closure stored in a field, clock read per request, or format literal.
- Reuse `Bytes` with `.clear()`. Move buffers with `std.mem.replace`.
- Loop locals borrow: bind `let b: [u8] = buf.view_of()` once, not per access.
- `pub` on what applications use, `priv` on everything else. `///` on every `pub` item, one or two lines.
- Cold branches go in a separate `@cold` function. `@inline(always)` needs a measurement.
- Files under 400 lines, functions under 60, except a scan or event loop that is clearer whole.
- No layer, trait or option without two users today.
- Allocate at start-up, not at the first request.

## Reviewer checklist

**Logic**
- Can any input trap? Check empty, 1 byte, exactly full buffer, head split at every byte, body larger than the
  buffer, `Content-Length` near `u64.MAX`.
- Is every request answered exactly once and in order, also when pipelined?
- Is a descriptor closed exactly once, and never while a ring operation still names it?
- Can a stale completion act on a reused slot? The generation check must come first.
- Two framing headers, a space before the `:` of a framing header (other names are deliberately not validated),
  a folded line or a bare LF gives 400 and close, never a guess.

**Speed**
- Count per request: allocations, buffer copies, syscalls, ring entries, clock reads. Is each in the plan?
- Is work done per request that could be per turn, per second or at start-up?
- Are bounds or overflow checks repeated on a length already checked?

**Slop**
- Code that restates the line below it, wrappers that only forward, unused parameters, speculative options.
- Names that say less than the type. Copied blocks that should be one function.
- Docs or comments that claim a speed or a behaviour nobody verified.
- Anything PLAN.md did not ask for.

## Deliberately postponed

Test coverage beyond the acceptance checks, TLS, HTTP/2, chunked request bodies, compression, static files,
WebSocket, SSE, graceful drain, an `epoll` fallback, Windows and macOS. Reviews do not ask for them.
Request framing rules (the last logic item) are not postponed: they cost nothing on the fast path.
