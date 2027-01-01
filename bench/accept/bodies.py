"""What a handler reads from a request: decoded values and cookies."""
from client import dial, reply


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
