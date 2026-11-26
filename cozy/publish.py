"""Publish a CAM run (plan 3d-9): copy the programs to a River folder with a hash check - ONLY programs whose own audit AND CozyCheck
passed. It refuses the REMOVABLE_USB_DRIVE and any removable drive (the stick is Joe's step, with its own checks - joe-dont-send-me-upstairs),
never overwrites a different file of the same name, and never sends anything to the Masso."""
import ctypes
import hashlib
import json
import os
import shutil
import time


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


class _Win:
    """the real drive checks (Windows, kernel32 through ctypes). Every call that fails raises OSError - a check that cannot be done
    refuses (R2-3, fail closed)."""

    def __init__(self):
        from ctypes import wintypes
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k.CreateFileW.restype = wintypes.HANDLE

    def volume_path(self, path):
        buf = ctypes.create_unicode_buffer(261)
        if not self.k.GetVolumePathNameW(path, buf, 261):
            raise OSError(f"GetVolumePathNameW failed ({ctypes.get_last_error()})")
        return buf.value

    def volume_label(self, root):
        buf = ctypes.create_unicode_buffer(261)
        if not self.k.GetVolumeInformationW(root, buf, 261, None, None, None, None, 0):
            raise OSError(f"GetVolumeInformationW failed ({ctypes.get_last_error()})")
        return buf.value

    def drive_type(self, root):
        return self.k.GetDriveTypeW(root)

    def bus_type(self, root):
        """STORAGE_DEVICE_DESCRIPTOR.BusType via IOCTL_STORAGE_QUERY_PROPERTY, or None when the query cannot answer (G: gives 122)"""
        from ctypes import wintypes
        h = self.k.CreateFileW("\\\\.\\" + root.rstrip("\\"), 0, 3, None, 3, 0, None)
        if h in (None, wintypes.HANDLE(-1).value):
            return None
        try:
            query = (ctypes.c_ubyte * 12)()                         # StorageDeviceProperty (0), PropertyStandardQuery (0)
            out = (ctypes.c_ubyte * 1024)()
            got = wintypes.DWORD(0)
            if not self.k.DeviceIoControl(h, 0x002D1400, query, 12, out, 1024, ctypes.byref(got), None) or got.value < 32:
                return None
            return int.from_bytes(bytes(out[28:32]), "little")
        finally:
            self.k.CloseHandle(h)


FIXED = 3
REMOVABLE_BUS = {7: "USB", 12: "SD", 13: "MMC"}


def _nearest_existing(path):
    p = os.path.abspath(path)
    while not os.path.exists(p):
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    return os.path.realpath(p)


def volume_of(path, win=None):
    """(label, drive type, bus type or None, volume root) of the drive that holds path. Raises OSError when it cannot be told."""
    if win is None:
        if os.name != "nt":
            raise OSError("the drive check needs Windows")
        win = _Win()
    root = win.volume_path(_nearest_existing(path))
    return win.volume_label(root), win.drive_type(root), win.bus_type(root), root


def refuse_machine_paths(dest, win=None):
    """the REMOVABLE_USB_DRIVE, a removable drive, a USB/SD/MMC disk or a drive root is Joe's step; a check that cannot be done refuses too"""
    try:
        label, kind, bus, root = volume_of(dest, win)
    except OSError as e:
        raise PermissionError(f"{dest}: the drive could not be checked ({e}) - nothing is published (refused)") from None
    if label.upper() == "REMOVABLE_USB_DRIVE" or kind == 2:
        raise PermissionError(f"{dest} is on {label or 'a removable drive'} - Cozy never writes the REMOVABLE_USB_DRIVE or a stick; that is Joe's step")
    if kind != FIXED:
        raise PermissionError(f"{dest} is not on a fixed drive (drive type {kind}) - nothing is published (refused)")
    if bus in REMOVABLE_BUS:
        raise PermissionError(f"{dest} is on a USB, SD or MMC disk ({REMOVABLE_BUS[bus]}) - Cozy never writes a stick; that is Joe's step")
    if os.path.normcase(os.path.realpath(os.path.abspath(dest))).rstrip("\\/") == os.path.normcase(os.path.realpath(root)).rstrip("\\/"):
        raise PermissionError(f"{dest} is a drive root - publish into a folder (refused)")


def check(summary, dest_nc, extra_files=(), win=None):
    """everything publish() refuses, with NOTHING written - a refusal leaves the folder as it was (11-11, Esme's guard-order ruling):
    the drive, every program's PASS, plain program names inside dest_nc, and a program or an extra file already there with
    DIFFERENT content. -> the program names in the order they are published"""
    refuse_machine_paths(dest_nc, win)
    if not summary.get("all_pass"):
        why = []
        if any(not p["audit"]["pass"] for p in (summary.get("joinery") or {}).get("programs", [])):
            why.append("joinery did not pass")
        ra = (summary.get("relief") or {}).get("audit") or {}
        if ra and not ra.get("pass"):
            rwhy = ra.get("why")
            why.append(f"relief audit did not pass: {rwhy}" if rwhy else "relief audit did not pass")
        if any(not p["pass_"] for j in (summary.get("cozycheck") or {}).get("jobs", []) for p in j.get("programs", [])):
            why.append("CozyCheck did not pass")
        tail = ": " + "; ".join(why) if why else ""
        raise RuntimeError(f"the run did not pass every check - nothing published{tail}")
    passed = {p["program"] for j in summary["cozycheck"]["jobs"] for p in j["programs"] if p["pass_"]}
    audit_ok = {p["file"] for p in summary["joinery"]["programs"] if p["audit"]["pass"]}
    if summary["relief"]["audit"]["pass"]:
        audit_ok |= {f["file"] for f in summary["relief"]["files"]}
    files = sorted(summary["files"])
    missing = [f for f in files if f not in passed or f not in audit_ok]
    if missing:
        raise RuntimeError(f"no PASS for {missing}")
    for f in files:
        if not f or f in (".", "..") or os.path.basename(f) != f or "/" in f or "\\" in f:
            raise PermissionError(f"{f!r} is not a plain file name - nothing published (refused)")
    real_dest = os.path.realpath(os.path.abspath(dest_nc))
    for f in files:
        src, dst = os.path.join(summary["nc_dir"], f), os.path.join(dest_nc, f)
        if os.path.dirname(os.path.realpath(dst)) != real_dest:
            raise PermissionError(f"{f}: would land outside {dest_nc} - refused")
        if os.path.exists(dst) and sha256(dst) != sha256(src):
            raise FileExistsError(f"{dst} exists with DIFFERENT content - not overwritten (move it to a superseded folder first)")
    parent = os.path.dirname(dest_nc.rstrip("\\/"))
    for e in extra_files:
        to = os.path.join(parent, os.path.basename(e))
        if os.path.exists(to) and sha256(to) != sha256(e):
            raise FileExistsError(f"{to} exists with DIFFERENT content - not overwritten (move it to a superseded folder first)")
    return files


CHECKS = "own audit PASS + CozyCheck PASS for every program"


def manifest_of(summary, dest_nc, extra_files=(), caller="Rowan"):
    """the manifest publish() will write for this run, read from the STAGED programs (so it can be compared with a PUBLISHED.json
    already there before anything is written); `published` is the time of asking"""
    progs = [dict(file=f, sha256=sha256(os.path.join(summary["nc_dir"], f)), bytes=os.path.getsize(os.path.join(summary["nc_dir"], f)))
             for f in sorted(summary["files"])]
    man = dict(published=time.strftime("%Y-%m-%d %H:%M:%S"), by=caller, doc=summary["doc"], nc=dest_nc, programs=progs,
               extra=[os.path.basename(e) for e in extra_files], checks=CHECKS)
    if summary.get("machine"):                                  # TASK_013: Cash or Tango, said in the packet
        man["machine"] = summary["machine"]
    return man


def publish(summary, dest_nc, extra_files=(), caller="Rowan", win=None, manifest=True):
    """summary = cam_summary.json of a run. Returns the manifest (also written to dest_nc/../PUBLISHED.json; manifest=False leaves
    that to the caller: a body publish of several jobs writes ONE for them all). Everything is checked before anything is written."""
    files = check(summary, dest_nc, extra_files, win)
    real_dest = os.path.realpath(os.path.abspath(dest_nc))
    os.makedirs(dest_nc, exist_ok=True)
    out = []
    for f in files:
        src, dst = os.path.join(summary["nc_dir"], f), os.path.join(dest_nc, f)
        if os.path.dirname(os.path.realpath(dst)) != real_dest:
            raise PermissionError(f"{f}: would land outside {dest_nc} - refused")
        hs = sha256(src)
        if os.path.exists(dst) and sha256(dst) != hs:
            raise FileExistsError(f"{dst} exists with DIFFERENT content - not overwritten (move it to a superseded folder first)")
        shutil.copy2(src, dst)
        hd = sha256(dst)
        if hd != hs:
            raise IOError(f"{f}: copy hash mismatch")
        out.append(dict(file=f, sha256=hs, bytes=os.path.getsize(dst)))
    parent = os.path.dirname(dest_nc.rstrip("\\/"))
    for e in extra_files:
        to = os.path.join(parent, os.path.basename(e))
        if os.path.exists(to) and sha256(to) != sha256(e):
            raise FileExistsError(f"{to} exists with DIFFERENT content - not overwritten (move it to a superseded folder first)")
        shutil.copy2(e, to)
        if sha256(e) != sha256(os.path.join(parent, os.path.basename(e))):
            raise IOError(f"{e}: copy hash mismatch")
    man = dict(published=time.strftime("%Y-%m-%d %H:%M:%S"), by=caller, doc=summary["doc"], nc=dest_nc, programs=out,
               extra=[os.path.basename(e) for e in extra_files], checks="own audit PASS + CozyCheck PASS for every program")
    if summary.get("machine"):                                  # TASK_013: Cash or Tango, said in the packet
        man["machine"] = summary["machine"]
    if manifest:
        with open(os.path.join(parent, "PUBLISHED.json"), "w") as f:
            json.dump(man, f, indent=1)
    return man
