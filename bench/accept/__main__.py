"""Acceptance checks against a running bench app.

    python3 -I bench/accept PORT           against `app PORT 1`
    python3 -I bench/accept PORT workers   against `app PORT 2`: both workers serve
    python3 -I bench/accept PORT idle      against `app PORT 1 2`: quiet connections are closed
    python3 -I bench/accept PORT helpers   against `app PORT 1 1 4`: handlers that wait
    python3 -I bench/accept PORT rival P2  `/json` has the same bytes as the rival on port P2
    python3 -I bench/accept PORT stop APP  starts APP itself, on the ports after PORT: how it stops
    python3 -I bench/accept PORT files APP  the same, with a directory of files: what `Res.file` sends
    python3 -I bench/accept PORT limits APP the same: slow and vanished clients, bounds, start and end
    python3 -I bench/accept PORT bursts APP the same: many connects at once, at the bounds and around SIGTERM
    python3 -I bench/accept PORT busy APP LOAD  the same, beside 1000 busy connections of `bench/load.c`, built as LOAD
    python3 -I bench/accept PATH unix APP  the same, on a Unix socket: its file, and what else can be at the path

A `PORT` that is not a number is the path of a Unix socket, for the server that runs and for the checks that start
their own.
"""
import sys

if len(sys.argv) < 2:
    sys.exit(__doc__)

import basic
import bodies
import bursts
import busy
import files
import limits
import stop
import unix
import waiting

match sys.argv[2:]:
    case []:
        basic.run()
    case ["workers"]:
        basic.check_workers()
    case ["idle"]:
        waiting.check_idle()
    case ["helpers"]:
        waiting.check_helpers()
        bodies.check_expect([b"/echo", b"/pass"])
        bodies.check_chunks([b"/echo", b"/pass"])
    case ["stop", app]:
        stop.run(app)
    case ["limits", app]:
        limits.run(app)
    case ["bursts", app]:
        bursts.run(app)
    case ["busy", app, load]:
        busy.run(app, load)
    case ["files", app]:
        files.run(app)
    case ["unix", app]:
        unix.run(app)
    case ["rival", port]:
        basic.check_rival(int(port))
    case _:
        sys.exit(__doc__)
