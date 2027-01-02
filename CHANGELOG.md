# Changelog

## Unreleased

- New: `Options.unix` listens on a Unix socket in place of a port, for a proxy on the same machine, and `unix_mode`
  (0666) sets the permissions of its file. A stop removes the file, and a file that a killed server left is replaced.
  On GitHub's runners it takes 35 to 62% off the CPU per request, and nginx in front serves 16 to 20% more.
- **`Options` is no longer `Copy`**: code that copied one writes `.clone()`.
- **`serve` and `serve_with` need `std.sys.Unix`**: a function of your own that calls one of them adds it to its
  `needs`. A `main` that provides `std.sys.Host` changes nothing, one that lists
  its layers provides `std.sys.Unix.Live` too.
- On the ring a connection is read behind a reply only if something may be left on it. What arrives later is answered
  in the order of its events, so a connection that was just answered no longer goes first. On GitHub's runners the p99 is 40% lower at 16 connections
  and 45% at 64, and the CPU per request 2 to 5% lower or the same. With 16 requests pipelined the p99 is 4 to 13% higher.
- New and quiet connections no longer wait behind busy ones on the ring: beside 256 busy ones a new one waits a median
  4 ms instead of 21.
- A worker on the ring takes up to 32 new connections per turn instead of one: beside 256 busy ones 5000 new connections
  a second are served, before about 1000. Beside 1000 busy ones 2000 a second are, before 3.
- Beside several hundred busy connections a worker on the ring could go seconds without answering a helper's reply,
  taking a new connection, setting `Date`, ending idle connections or hearing a stop. Fixed.
- A stop while the descriptors are used up no longer drops the connections that wait to be accepted: they get their turn
  as others end.
- After a silence longer than `idle_secs`, the sweep could close connections whose requests were just arriving, when the
  first of them came right before a whole second. Fixed.
- Requests handed over with `Res.later` cost less CPU on a busy server: 22% less with 4 helpers and 37% less with 16, for
  a handler that returns at once, at 64 connections. Nothing changes in an application. A request that waits on an
  otherwise idle server costs a helper 6 to 7 us more.
- HTTP/1.1 without `Host`, or with two, gets 400.
- A request whose best pattern lacks the method goes to the next pattern that has it. `Allow` lists the methods of all.
- `res.header`: `Connection: close` closes, `Content-Type` replaces the type instead of adding a line, `Date` is ignored.
- `Res.file` answers one `Range` with 206 or 416, and knows `If-Range`.
- New: `Res.redirect`, and `blud.answer` to test a handler without a socket.
- Accepted now: an empty line before a request, absolute-form targets, `OPTIONS *`.
- A steady upload is no longer cut after `idle_secs`, and a slow reader of a large reply from memory gets 8 times that.
- `idle_secs` is 75 by default (was 60, as in many load balancers), and idle time no longer follows the wall clock.
- New options `queue_max`, `queue_secs` and `max_buffered`.
- A second server on the same port fails to start, also with several workers. A restart right after `kill -9` works.
- A server that loses a worker, or all its helpers, drains and returns an error, also when their functions returned `Ok`.
- New: `Worker.stats` counts the replies that Blud refused requests with, by status, over the whole server.
- New option `addr6` listens on an IPv6 address, and with `::` on IPv4 too. Not yet run on a machine with IPv6.
- `res.header("Connection", "keep-alive")` is ignored: it left a closing reply with two `Connection` lines.
- `blud.Res` is now `linear`. Handlers borrow it as before, and no application changes.
- `serve` warns when `ulimit -n` is too low for `max_conns`. For that `blud.Io` holds `std.sys.Stdio` too: code that builds
  its own `provide` for `serve` needs a layer for it, which `std.sys.Host` has.

## v0.2.0

**Breaking.** An application that used v0.1.0 changes two lines:

1. In `package.blood`, `.Fs` joins the `caps` of the `Dep` for Blud:

   ```blood
   caps: [.Clock, .Fs, .Net, .Process, .Scheduler]
   ```

   If the package lists its own `caps`, `.Fs` joins those too.

2. Each worker function takes the group of services that Blud uses, in place of its list:

   ```blood
   needs { blud.Io }
   ```

   Add what the function uses itself, for example `needs { blud.Io, std.sys.Stdio }`.

Why: files need `std.sys.Fs` and the fallback `std.sys.Poll`, and a library cannot provide either to itself. `blud.Io`
holds them all, so a service that Blud needs later does not change the line again. A function of your own that calls
`serve` or `serve_with` needs `{ blud.Io, std.sys.Threads, std.sys.Signals }`; a `main` that provides `std.sys.Host`
and `std.sys.Threads.Live` changes nothing. Helper functions do not change.

**Added**

- Where io_uring is blocked (a container's seccomp profile, `kernel.io_uring_disabled`, a kernel before 6.0), Blud runs
  on `epoll` instead of failing at start. `Worker.on_epoll` says so. It takes more CPU per request than the ring: see
  "Without io_uring" in [README.md](README.md).
- `pub layer blud.Io`.
- `Routes.files(dir)` and `Res.file(req, name)`: files of a directory, read or opened at start. `ETag` and 304, `HEAD`,
  `.br` and `.gz` files that lie beside a file. Files over 36 KiB go from the page cache to the socket with `sendfile`.
  Also from a helper.

**Changed**

- Framing headers are recognised with fewer instructions.

**Limits**

- The directory of `Routes.files` is read once, at start. There are no ranges, and nothing is compressed on the fly. A
  file that is not in the page cache makes its worker wait. While a file is sent the idle timeout is 8 times
  `idle_secs`, and a very slow reader is cut by it (measured on the ring). More under "Files" in [README.md](README.md).
- The fallback was tried with the io_uring calls blocked by a filter only: not yet under Docker, not with the sysctl and
  not on an old kernel.

## v0.1.0

First release: an HTTP/1.1 server framework for Blood 0.0.30 on io_uring. Needs only `std`.

**Has**

- Routes with `{name}` and `*name` parameters, automatic 404 and 405, `HEAD` through the `GET` route.
- Handlers that can do I/O, with state of their own on each worker thread, and `res.later()` for helper threads.
- Several workers on `SO_REUSEPORT`, keep-alive, pipelining, an idle timeout, limits on head, body and connections.
- Text, HTML, JSON, bytes and other replies, own headers, large replies written in place, JSON requests.
- Request bodies with a length or chunked, `Expect: 100-continue`, percent-decoded parameters and cookies.
- A graceful stop on SIGTERM and SIGINT.

**Limits**

- Linux x86-64 with AVX2 and io_uring only, with no fallback. No TLS, HTTP/2, compression, static files, WebSocket or
  SSE.
- A trap, also in a handler, ends the whole process. A handler that blocks stops its worker.
- The whole request body is kept in memory, up to `max_body`. A handler never sees it in pieces.
- With more than one worker a second server on the same port starts and shares the connections.
- The idle timeout also limits how long one request may take to arrive and one reply to be read.
- `header` does not filter `Content-Type`, `Date` or `Connection`.

More under "Known limits" in [PROGRESS.md](PROGRESS.md). Measured against `pkg/http`: [bench/RESULTS.md](bench/RESULTS.md).
