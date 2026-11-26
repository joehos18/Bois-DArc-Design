"""T3d (11-18-2026): ONE safe save for every file more than one writer shares - the shop's files (CAM defaults, tools, feeds, tool
controllers, machines, the bits Joe added, the design clock, loose tenons) and a design's own (recipe.json, the CAM and vector states,
the body-jobs index and last Send, the proof cache, a picture's sidecar).

  * A save writes a temp file of its OWN (pid, thread, random) and puts it in place in one step (os.replace); a file another program
    holds open is waited for, up to SAVE_WAIT_S, then refused in words that name the file - never a raw PermissionError / WinError.
  * held(path): a writer's read - change - write holds the file for itself (a lock file beside it), so no write loses another's.
    The record of what THIS thread holds is the thread's own (a writer that calls another writer of the same file does not wait for
    itself; another thread of the same engine does). A lock whose writer has died is taken over at once (its process is gone), and
    one older than LOCK_STALE_S is taken over whatever it says.
  * read_bytes / load_json wait the same way while another program replaces the file.
It imports nothing of the engine."""
import contextlib
import json
import os
import threading
import time
import uuid

SAVE_WAIT_S = 10.0          # how long a save or a read waits for another program to let go of a file
LOCK_STALE_S = 60.0         # a lock older than this was left by a writer that died: it is taken over


class FileBusy(RuntimeError):
    """a file another program kept hold of for longer than the wait - said in words, nothing changed"""


_HELD = threading.local()                               # the files THIS thread holds (never shared between threads)


def _busy(path, what, wait, who):
    return FileBusy(f"{who} {path} could not be {what}: another program kept it open for over {wait:g} s - nothing was changed. "
                    "Close what has it open (or wait for the other engine) and try again")


def retry(path, what, fn, wait=None, who="the file"):
    """fn() again while Windows says the file is held (being replaced, or open elsewhere), up to `wait` seconds, then refused in words"""
    wait = SAVE_WAIT_S if wait is None else wait
    end = time.monotonic() + wait
    while True:
        try:
            return fn()
        except PermissionError:
            if time.monotonic() > end:
                raise _busy(path, what, wait, who) from None
            time.sleep(0.01)


def _alive(pid):
    """is the process that wrote a lock still running? (unknown: yes)"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5         # access denied: it exists; anything else (87: no such process): gone
        try:
            code = ctypes.c_ulong()
            k.GetExitCodeProcess(h, ctypes.byref(code))
            return code.value == 259                    # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _lock_text(lock):
    """what a lock says (its writer's pid, thread, a token of its own), or None while it cannot be read"""
    try:
        fd = os.open(lock, os.O_RDONLY)
        try:
            return os.read(fd, 200).decode("ascii", "replace")
        finally:
            os.close(fd)
    except OSError:
        return None


def _dead_lock(lock, stale):
    """the lock's text when its writer is gone (dead, or the lock older than `stale`); None while it is a live writer's"""
    text = _lock_text(lock)
    if not text:
        return None
    try:
        age = time.time() - os.path.getmtime(lock)
    except OSError:
        return None
    return text if (age > stale or not _alive((text.split() or [None])[0])) else None


def _remove(lock, wait, only_if=None):
    """take the lock away, retrying while Windows says another program has it open; with only_if, only while it still says that"""
    end = time.monotonic() + wait
    while True:
        if only_if is not None and _lock_text(lock) != only_if:
            return False                                # it changed hands meanwhile: not ours to take away
        try:
            os.remove(lock)
            return True
        except FileNotFoundError:
            return False
        except PermissionError:
            if time.monotonic() > end:
                return False
            time.sleep(0.005)


@contextlib.contextmanager
def held(path, wait=None, stale=None, who="the file"):
    """the file for this writer alone while it reads, changes and writes it"""
    wait = SAVE_WAIT_S if wait is None else wait
    stale = LOCK_STALE_S if stale is None else stale
    mine = getattr(_HELD, "paths", None)
    if mine is None:
        mine = _HELD.paths = set()
    key = os.path.normcase(os.path.abspath(path))
    if key in mine:                                     # this thread already holds it (a writer calling another writer)
        yield
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    lock, end = path + ".lock", time.monotonic() + wait
    mark = f"{os.getpid()} {threading.get_ident()} {uuid.uuid4().hex}"
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, mark.encode())
            finally:
                os.close(fd)
            break
        except (FileExistsError, PermissionError):
            dead = _dead_lock(lock, stale)
            if dead is not None and _remove(lock, 1.0, only_if=dead):
                continue                                # its writer died: taken over (only that very lock)
            if time.monotonic() > end:
                raise _busy(path, "saved", wait, who) from None
            time.sleep(0.005)
    mine.add(key)
    try:
        yield
    finally:
        mine.discard(key)
        _remove(lock, max(wait, 5.0), only_if=mark)   # released for certain - a lock left behind would stall every writer


def read_bytes(path, wait=None, who="the file"):
    """the file's bytes, waiting while another program replaces it (None: no file)"""
    def read():
        if not os.path.exists(path):
            return None
        try:
            with open(path, "rb") as f:
                return f.read()
        except FileNotFoundError:                       # replaced between the two calls: read it again
            raise PermissionError(path)
    return retry(path, "read", read, wait, who)


def load_json(path, default=None, wait=None, who="the file"):
    raw = read_bytes(path, wait, who)
    return default if raw is None else json.loads(raw.decode("utf-8"))


def save_text(path, text, wait=None, who="the file"):
    """the file written whole, through a temp file of its own, and put in place in one step (waited for while it is held open)"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        retry(path, "saved", lambda: os.replace(tmp, path), wait, who)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def save_json(path, data, wait=None, who="the file", **dump):
    save_text(path, json.dumps(data, indent=dump.pop("indent", 1), **dump), wait, who)


def save_bytes(path, data, wait=None, who="the file"):
    """bytes written whole the same way (a download, a picture, a sound)"""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        retry(path, "saved", lambda: os.replace(tmp, path), wait, who)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def copy_file(src, dst, wait=None, who="the file"):
    """src copied to dst whole the same way"""
    import shutil
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        shutil.copyfile(src, tmp)
        retry(dst, "saved", lambda: os.replace(tmp, dst), wait, who)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
