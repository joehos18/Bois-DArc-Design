"""Every engine command through the HTTP door, on a PRIVATE engine (port 8897, temp projects / shopdata / plugins copies - never
Joe's design store, never the live engine on 8765). The walk itself is scripts/http_smoke.py; this runs it once and gives each
command its own test:

  PASS / REFUSED-CLEAR   pass
  SKIPPED                skip (GOLF_SIM / Area51 / paid - refusal checked; or heavy door CAM in the quick run)
  FAIL                   fail - unless every failing call is a KNOWN_BUGS entry (then xfail with the reason)
  a command in /api with no smoke step fails too (test_every_command_has_a_step): add one when a command is added.

  py -m pytest tests/test_http_smoke.py -q                       quick (about 3-6 min; the door CAM jobs are left out)
  set COZY_SMOKE_FULL=1 && py -m pytest tests/test_http_smoke.py  every command, heavy ones too (about 10-20 min)
  COZY_SMOKE_REPORT=<file.md> also writes the markdown report; COZY_SMOKE_PORT picks another private port."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)

import http_smoke as HS  # noqa: E402

FULL = bool(os.environ.get("COZY_SMOKE_FULL"))
COMMANDS = sorted(HS.command_modules())            # the same COMMANDS the engine registers (cozy.core.api + every module attached to it)


@pytest.fixture(scope="module")
def walk():
    rows, meta, _ = HS.run_all(full=FULL, port=int(os.environ.get("COZY_SMOKE_PORT", HS.DEFAULT_PORT)), log=lambda *a: None)
    if os.environ.get("COZY_SMOKE_REPORT"):
        HS.report(rows, os.environ["COZY_SMOKE_REPORT"], meta)
    return rows


def test_every_command_has_a_step(walk):
    missing = sorted(c for c in COMMANDS if c not in walk) + sorted(r.cmd for r in walk.values() if any("has no smoke test" in n for n in r.notes))
    assert not missing, f"commands with no smoke step in scripts/http_smoke.py: {missing}"


@pytest.mark.parametrize("cmd", COMMANDS)
def test_command(walk, cmd):
    r = walk.get(cmd)
    if r is None:
        pytest.fail(f"{cmd}: not walked")
    why = " / ".join(r.notes)
    if r.status == "SKIPPED":
        pytest.skip(why[:300])
    if r.status == "FAIL":
        if HS.known_bug(r):
            pytest.xfail(f"known engine bug: {HS.KNOWN_BUGS[cmd][0]}")
        pytest.fail(f"{cmd}: {why}\n" + "\n".join(d[-2500:] for d in r.details), pytrace=False)
    assert r.status in ("PASS", "REFUSED-CLEAR"), r.status
    if cmd in HS.KNOWN_BUGS and r.status == "PASS":
        pytest.fail(f"{cmd} passes now - its KNOWN_BUGS entry ({HS.KNOWN_BUGS[cmd][0]}) can go", pytrace=False)
