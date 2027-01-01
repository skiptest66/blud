"""What a handler reads from a request: bodies, decoded values and cookies."""
import time

from client import GET, dial, reply


def check_expect(paths):
    """`paths` answer a `POST` with its body. `/pass` among them needs helpers."""
    with dial() as s, s.makefile("rb") as f:
        head = b"Content-Length: 5"
        pipelined = [GET] + [b"GET /pass HTTP/1.1\r\n\r\n"] * (b"/pass" in paths)
        for path in paths:
            for before in [b"", *pipelined]:
                s.sendall(before + b"POST %s HTTP/1.1\r\nExpect: 100-Continue\r\n%s\r\n\r\n" % (path, head))
                if before:
                    assert reply(f)[1].endswith(b"ok")
                assert reply(f) == (100, b"HTTP/1.1 100 Continue\r\n\r\n")
                for byte in b"hello":
                    s.sendall(bytes([byte]))
                    time.sleep(0.001)
                status, whole = reply(f)
                assert status == 200 and whole.endswith(b"\r\n\r\nhello"), whole
        s.sendall(b"POST /echo HTTP/1.1\r\nExpect: 100-continue\r\nContent-Length: 5\r\n\r\nhe")
        time.sleep(0.01)
        s.sendall(b"llo")
        assert reply(f)[0] == 200
    names = b" and ".join(paths).decode()
    print(f"ok  Expect on {names}: 100 first, then the body a byte at a time; no 100 if a byte came along")


def check_decoded():
    cases = [
        (b"/decode/a%20b+c?q=a%20b+c%2B", b"a=1; sid=xyz; sid=2", b"=a b+c\n=a b c+\n=xyz"),
        (b"/decode/%zz?q=%", b"sid", b"-\n-\n-"),
        (b"/decode/a?x=100%&%71=%C3%A9&q=2", b'xsid=1;sid="q"', b'=a\n=\xc3\xa9\n="q"'),
        (b"/decode/%ff?qq=1&q", b"sid=", b"-\n=\n="),
        (b"/decode/%2e%2e%2F?q=a=b", b"", b"=../\n=a=b\n-"),
        (b"/decode/a?", b"SID=1", b"=a\n-\n-"),
        (b"/decode/\xff?q=\xff", None, b"-\n-\n-"),
        (b"/decode/a-value-longer-than-23-bytes-here?q=and+another+one+just+as+long+as+that", b" sid = x ", None),
    ]
    with dial() as s, s.makefile("rb") as f:
        for target, cookie, want in cases:
            line = b"" if cookie is None else b"Cookie: " + cookie + b"\r\n"
            s.sendall(b"GET %s HTTP/1.1\r\n%s\r\n" % (target, line))
            got = reply(f)[1].partition(b"\r\n\r\n")[2]
            want = want or b"=a-value-longer-than-23-bytes-here\n=and another one just as long as that\n-"
            assert got == want, (target, cookie, got, want)
    print(f"ok  {len(cases)} requests decode their parameter, query field and cookie, or give none")
