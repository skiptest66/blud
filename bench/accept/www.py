"""Writes the directory that the mode `files` serves.

    python3 -I bench/accept/www.py DIR         the files of the checks
    python3 -I bench/accept/www.py DIR bench   the sizes of the benchmark
"""
import os
import pathlib
import random
import sys

KB = 1024
# Name and length. `big.bin` is far over what the socket buffers take. `step.bin` is one `sendfile` step
# and a little, so its last piece goes through the ring.
FILES = {"zero": 0, "one.txt": 1, "small.bin": 36 * KB, "large.bin": 36 * KB + 1, "f100.txt": 100 * KB,
         "big.bin": 20 * KB * KB, "step.bin": KB * KB + 1000, "sub/dir/app.js": 3000, "sub/dir/app.js.br": 700, "sub/dir/app.js.gz": 900,
         "lib.js": 200 * KB, "lib.js.gz": 60 * KB, "with space.txt": 100, ".secret": 10}
BENCH = {f"f{kb}.txt": kb * KB for kb in (16, 40, 56, 100, 240)}


def write(root, files):
    """Writes `files`, each with bytes of its own that show a wrong offset."""
    root = pathlib.Path(root)
    for name, length in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(random.Random(name).randbytes(length))


def build(root):
    write(root, FILES)
    os.symlink("f100.txt", os.path.join(root, "link.txt"))
    os.symlink("sub", os.path.join(root, "linked"))
    os.symlink("nowhere", os.path.join(root, "broken"))


if __name__ == "__main__":
    match sys.argv[1:]:
        case [root]:
            build(root)
        case [root, "bench"]:
            write(root, BENCH)
        case _:
            sys.exit(__doc__)
