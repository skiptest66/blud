# Changelog

## Unreleased

**Breaking**

- `std.sys.Fs` is in the `needs` of `Worker.run`, `serve` and `serve_with`, and `.Fs` in the `caps` of Blud. An
  application adds `std.sys.Fs` to the `needs` of its worker function and of whoever calls `serve` or `serve_with`, and
  `.Fs` to the `caps` of its `Dep` for Blud, also when it sends no file.

**Added**

- `Routes.files(dir)` and `Res.file(req, name)`: files of a directory, read or opened at start. `ETag` and 304, `HEAD`,
  `.br` and `.gz` files that lie beside a file. Files over 36 KiB go from the page cache to the socket with `sendfile`.
  Also from a helper.

**Changed**

- Framing headers are recognised with fewer instructions.

**Limits of files**

- The directory is read once, at start. There are no ranges, and nothing is compressed on the fly. A file that is not
  in the page cache makes its worker wait. While a file is sent the idle timeout is 8 times `idle_secs`, and a very
  slow reader is cut by it. More under "Files" in [README.md](README.md).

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
