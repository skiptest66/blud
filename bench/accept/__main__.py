"""Acceptance checks against a running bench app.

    python3 -I bench/accept PORT           against `app PORT 1`
    python3 -I bench/accept PORT workers   against `app PORT 2`: both workers serve
    python3 -I bench/accept PORT idle      against `app PORT 1 2`: quiet connections are closed
    python3 -I bench/accept PORT helpers   against `app PORT 1 1 4`: handlers that wait
    python3 -I bench/accept PORT rival P2  `/json` has the same bytes as the rival on port P2
"""
import sys

if len(sys.argv) < 2:
    sys.exit(__doc__)

import basic
import bodies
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
    case ["rival", port]:
        basic.check_rival(int(port))
    case _:
        sys.exit(__doc__)
