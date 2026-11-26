"""Jobs, not hanging calls (plan 3d-2). Every long command returns a job id at once; the caller polls status (progress %, step),
reads the result or the log, or cancels. Cancel REALLY stops: a job running a worker process has that process tree killed; a job
running in the engine is stopped at its next ctx.check(). A time limit turns into a cancel + status "timeout"."""
import itertools
import json
import os
import subprocess
import threading
import time
import traceback

TERMINAL = ("done", "failed", "cancelled", "timeout")


# refusals the engine writes for people ("not built yet", "the import cannot prove this part"): said without a Python type name
PLAIN = (NotImplementedError,)


class Cancelled(Exception):
    pass


class Job:
    _ids = itertools.count(1)

    def __init__(self, kind, caller, time_limit):
        self.id = f"job-{time.strftime('%Y%m%d-%H%M%S')}-{next(Job._ids):04d}"
        self.kind, self.caller, self.time_limit = kind, caller, time_limit
        self.status, self.progress, self.step = "queued", 0.0, ""
        self.result = self.error = None
        self.log = []
        self.created, self.started, self.ended = time.time(), None, None
        self._cancel = threading.Event()
        self._procs = []
        self._done = threading.Event()

    def to_dict(self, with_log=False):
        d = dict(id=self.id, kind=self.kind, caller=self.caller, status=self.status, progress=round(self.progress, 1), step=self.step,
                 result=self.result, error=self.error, created=self.created, started=self.started, ended=self.ended,
                 seconds=round((self.ended or time.time()) - (self.started or self.created), 2), time_limit=self.time_limit)
        if with_log:
            d["log"] = list(self.log)
        return d


class Ctx:
    """What a running job sees: progress, log, cancel check, and process registration (so cancel can kill it)."""

    def __init__(self, job):
        self.job = job

    def progress(self, pct, step=None):
        self.job.progress = max(0.0, min(100.0, float(pct)))
        if step is not None:
            self.job.step = str(step)
        self.check()

    def log(self, msg):
        self.job.log.append([round(time.time(), 3), str(msg)])
        self.check()  # a job that logs stops at its next line once cancelled (the CAM jobs are handed only ctx.log)

    @property
    def cancelled(self):
        return self.job._cancel.is_set()

    def check(self):
        if self.job._cancel.is_set():
            raise Cancelled(self.job.status if self.job.status == "timeout" else "cancelled")

    def attach(self, proc):
        self.job._procs.append(proc)
        if self.job._cancel.is_set():
            _kill_tree(proc)


def _kill_tree(proc):
    if proc.poll() is None:
        # taskkill /T takes the worker's children too (a plugin may start its own processes); no window is shown
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=0x08000000)
        try:
            proc.wait(5)
        except Exception:
            proc.kill()


class JobManager:
    def __init__(self, record_dir=None):
        self.jobs = {}
        self.record_dir = record_dir
        self._lock = threading.Lock()
        threading.Thread(target=self._watchdog, daemon=True).start()

    def submit(self, fn, *args, kind="job", caller="unknown", time_limit=3600.0, **kw):
        """Run fn(ctx, *args, **kw) in the background; returns the job id immediately."""
        job = Job(kind, caller, time_limit)
        with self._lock:
            self.jobs[job.id] = job
        ctx = Ctx(job)
        from .. import rundate as _RD
        day = _RD.current()                          # DATE-1: a job started inside a run carries the run's date

        def run():
            job.status, job.started = "running", time.time()
            try:
                with _RD.one_date(day):                  # DATE-1: the job is one run - its date fixed at its start
                    job.result = fn(ctx, *args, **kw)
                if job._cancel.is_set():
                    raise Cancelled()
                job.status, job.progress = "done", 100.0
            except Cancelled:
                job.status = "timeout" if job.status == "timeout" else "cancelled"
            except Exception as e:  # the job failed: say why, never hide it
                if job._cancel.is_set():
                    job.status = "timeout" if job.status == "timeout" else "cancelled"
                else:
                    # a refusal written for a person reads as it was written; a bug keeps its type (the fixer needs it) - Sawyer 10-23:
                    # "NotImplementedError: this door has parts..." on the command line
                    job.status, job.error = "failed", (str(e) if isinstance(e, PLAIN) else f"{type(e).__name__}: {e}")
                    job.log.append([round(time.time(), 3), traceback.format_exc()])
            finally:
                job.ended = time.time()
                for p in job._procs:
                    _kill_tree(p)
                self._record(job)
                job._done.set()

        threading.Thread(target=run, daemon=True, name=job.id).start()
        return job.id

    def _record(self, job):
        if self.record_dir:
            os.makedirs(self.record_dir, exist_ok=True)
            with open(os.path.join(self.record_dir, job.id + ".json"), "w") as f:
                json.dump(job.to_dict(with_log=True), f, indent=1, default=str)

    def _watchdog(self):
        while True:
            time.sleep(0.25)
            now = time.time()
            for job in list(self.jobs.values()):
                if job.status == "running" and job.time_limit and job.started and now - job.started > job.time_limit:
                    job.status = "timeout"
                    job.log.append([round(now, 3), f"time limit {job.time_limit} s reached - stopped"])
                    self._stop(job)

    def _stop(self, job):
        job._cancel.set()
        for p in job._procs:
            _kill_tree(p)

    def _get(self, job_id):
        if job_id not in self.jobs:
            raise KeyError(f"no job {job_id!r} (jobs live while this engine runs; job_list shows them)")
        return self.jobs[job_id]

    def cancel(self, job_id):
        job = self._get(job_id)
        if job.status in TERMINAL:
            return job.to_dict()
        self._stop(job)
        job._done.wait(10)
        return job.to_dict()

    def status(self, job_id, with_log=False):
        return self._get(job_id).to_dict(with_log)

    WAIT_MAX = 3600.0

    def wait(self, job_id, timeout=None):
        """block until the job ends or `timeout` s pass (never longer than WAIT_MAX: a caller over the HTTP door must not tie up a
        server thread for good), then its status - still 'running' when the time ran out"""
        if job_id not in self.jobs:
            raise KeyError(f"no job {job_id!r} (jobs live while this engine runs; job_list shows them)")
        t = self.WAIT_MAX if timeout is None else max(0.0, min(float(timeout), self.WAIT_MAX))
        self.jobs[job_id]._done.wait(t)
        return self.status(job_id, with_log=True)

    def list(self):
        return [j.to_dict() for j in self.jobs.values()]
