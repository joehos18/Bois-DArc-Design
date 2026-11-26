"""DATE-1 (11-18-2026): ONE job date per run.

The job date is part of every program's inputs hash (vector/workspace._inputs_hash), so a run that read TODAY afresh at each step
staled its own programs when it crossed midnight and refused the next one ("one piece at a time ... must PASS before ..."). A run - a
Generate, a Publish, a Send, a background job - now fixes the date ONCE at its start (one_date / @run) and every date read inside it
(job_date) gets that date. Outside a run job_date() is today, exactly as before: a program made yesterday and opened today is stale.
COZY_JOB_DATE (MM-DD-YYYY), when set, pins the date for everything, as it did for the vector plan.
It imports nothing of the engine (the shop library and the vector workspace load it; cozy.core.rundate is the same module's
name for the API side)."""
import contextlib
import contextvars
import datetime
import functools
import os
import re

_RUN = contextvars.ContextVar("cozy_run_date", default=None)
_FMT = re.compile(r"\d\d-\d\d-\d{4}")


def job_date():
    """the job date, MM-DD-YYYY: the pin, else the run's date, else today"""
    pinned = os.environ.get("COZY_JOB_DATE", "").strip()
    if _FMT.fullmatch(pinned):
        return pinned
    return _RUN.get() or datetime.date.today().strftime("%m-%d-%Y")


def job_day():
    """the job date as a date (to count days from: the timing and the cut list)"""
    m, d, y = job_date().split("-")
    return datetime.date(int(y), int(m), int(d))


def current():
    """the date of the run this thread is in (None: not in a run)"""
    return _RUN.get()


@contextlib.contextmanager
def one_date(date=None):
    """a run: the date fixed once, now (or `date`, a run's date handed to another thread); a run inside a run keeps the outer date"""
    if _RUN.get() is not None:
        yield _RUN.get()
        return
    token = _RUN.set(date if date and _FMT.fullmatch(str(date)) else job_date())
    try:
        yield _RUN.get()
    finally:
        _RUN.reset(token)


def run(fn):
    """fn is one run (its job date fixed at its start)"""
    @functools.wraps(fn)
    def wrapped(*a, **k):
        with one_date():
            return fn(*a, **k)
    return wrapped
