"""SEND TO MASSO (10-19, Joe: the capability of a plugin that "allows you to send files to the Masso" - our own code).

What the MASSO G3 offers (docs.masso.com.au "Wi-Fi Connectivity", read 10-19): files reach the controller over Wi-Fi ONLY through MASSO's
own MASSO Link app (UDP ports 11000-11050 out, 65535 back; no FTP / SMB / HTTP and no published protocol), and they land on the USB
stick plugged INTO the Masso. Writing our own client would mean decompiling MASSO Link or probing the live Masso - both off limits - so
Bois D'Arc Design sends two ways, both behind the same gates:

  stick        the REMOVABLE_USB_DRIVE (or any stick, by volume LABEL - never by drive letter) on Rowan, then Joe carries it down. Joe's stick
               rules (joe-dont-send-me-upstairs, joe-plain-program-names):
                 1 back the whole stick up to Drive first;
                 2 the root holds ONLY what he runs now: anything else in the root moves to "Old Files <date>" on the stick
                   (never deleted; the MASSO folder and system folders stay);
                 3 copy the programs to the root, every file's sha256 = PUBLISHED.json;
                 4 eject, and prove it by the label being gone;
                 5 tell him the bit, the zero and the stock in one block (read from the program headers)
  masso_link   the checked programs staged in an outbox folder for MASSO Link (Joe drags them in and presses Send File - the app is the
               network route); hashes checked the same way

GATES (all routes): only a PUBLISHED folder (PUBLISHED.json: every program own audit + CozyCheck PASS) and only files whose sha256 still
match it; nothing to the real stick unless the LIVE gate is on (shopdata/masso_send.json {"live_enabled": true} - it ships OFF) AND the
caller is Joe (his click in the window). Without them it runs against a FAKE stick folder (a test) and refuses any removable drive.
First real send = Joe's click."""
from . import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import ctypes
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

KEEP_IN_ROOT = {"masso", "system volume information", "$recycle.bin"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def live_enabled(shopdata=None):
    from .libs.shop import SHOPDATA
    p = os.path.join(shopdata or SHOPDATA, "masso_send.json")
    if not os.path.exists(p):
        return False
    try:
        with open(p, encoding="utf-8") as f:
            return bool(json.load(f).get("live_enabled"))
    except (OSError, ValueError):
        return False


NC_EXT = (".nc", ".tap", ".cnc", ".eia", ".txt")              # what MASSO reads
RESERVED = {"con", "prn", "aux", "nul", *[f"com{i}" for i in range(1, 10)], *[f"lpt{i}" for i in range(1, 10)]}


def plain_name(n):
    """a manifest name must be ONE plain program file name: no folders, no drive, no '..', a MASSO extension, not a device name"""
    n = str(n)
    if (os.path.basename(n) != n or "/" in n or "\\" in n or ":" in n or n in (".", "..") or n.strip() != n or not n.lower().endswith(NC_EXT)
            or os.path.splitext(n)[0].lower() in RESERVED):
        raise PermissionError(f"{n!r} is not a plain program file name - refused")
    return n


def inside(root, path):
    r, p = os.path.realpath(root), os.path.realpath(path)
    if os.path.commonpath([r, p]) != r:
        raise PermissionError(f"{path} is outside {root} - refused")
    return p


def safe_word(s):
    return re.sub(r"[^A-Za-z0-9 _.-]", "_", str(s))[:60].strip(" .") or "job"


def verify_state(cozy, man, progs):
    """the engine's OWN record (the job's cam state: every program generated green and its file hash) for each program - so a hand-made
    PUBLISHED.json cannot send anything. Returns None when the job is not in this engine's store"""
    doc = man.get("doc")
    if not doc or not cozy.store.exists(doc):
        return None
    sp = cozy.store.p(doc, "cam", "vector", "state.json")
    if not os.path.exists(sp):
        return None
    with open(sp, encoding="utf-8") as f:
        st = json.load(f)
    good = {os.path.basename(r.get("file") or ""): r.get("sha") for r in st.values() if r.get("pass")}
    for n, _, h in progs:
        if n not in good or not good[n] or not h.startswith(good[n]):
            raise PermissionError(f"{n}: the engine has no green record of this exact file for {doc} - regenerate + publish it")
    return True


# ------------------------------------------------------------------------------------------------ the published set
def published(nc_dir, only=None):
    """the programs of a PUBLISHED folder, each re-hashed against PUBLISHED.json: [(name, path, sha256)]; refuses anything else"""
    nc_dir = os.path.abspath(nc_dir)
    man_p = os.path.join(os.path.dirname(nc_dir.rstrip("\\/")), "PUBLISHED.json")
    if not os.path.exists(man_p):
        raise PermissionError(f"{nc_dir}: no PUBLISHED.json beside it - only a published, all-green set can go to the Masso (vector_publish)")
    with open(man_p, encoding="utf-8") as f:
        man = json.load(f)
    if isinstance(man, dict) and "jobs" in man:        # a body publish of several jobs: ONE manifest, an entry per job folder
        job = os.path.basename(nc_dir.rstrip("\\/"))
        entry = man["jobs"].get(job) if isinstance(man["jobs"], dict) else None
        if not isinstance(entry, dict):
            raise PermissionError(f"{man_p}: no entry for {job} - a job goes out on its own published record only, never another job's")
        man = entry
    if "PASS" not in str(man.get("checks", "")):
        raise PermissionError(f"{man_p}: it does not say every program passed our audit + CozyCheck")
    progs = man.get("programs") or []
    if not progs:
        raise PermissionError(f"{man_p}: no programs")
    out = []
    for p in progs:
        plain_name(p["file"])
        if only and p["file"] not in only:
            continue
        path = inside(nc_dir, os.path.join(nc_dir, p["file"]))
        if not os.path.exists(path):
            raise FileNotFoundError(f"{p['file']} is in PUBLISHED.json but not in {nc_dir}")
        h = sha256(path)
        if h != p["sha256"]:
            raise PermissionError(f"{p['file']} changed after it was checked (sha256 {h[:12]} != {p['sha256'][:12]}) - publish it again")
        out.append((p["file"], path, h))
    if only:
        miss = set(only) - {n for n, _, _ in out}
        if miss:
            raise KeyError(f"not in this published set: {sorted(miss)}")
    return out, man


def brief(path):
    """the bit, zero and stock from a program header (our post writes them)"""
    want = {"TOOL": None, "DATUM": None, "SETUP": None, "RUN": None}
    with open(path, encoding="ascii", errors="ignore") as f:
        for _ in range(40):
            ln = f.readline()
            if not ln:
                break
            m = re.match(r"\((TOOL|DATUM|SETUP|RUN)\b[^:]*:\s*(.*)\)\s*$", ln.strip())
            if m and want[m.group(1)] is None:
                want[m.group(1)] = (m.group(0)[1:].split(":", 1)[0].strip() + ": " + m.group(2)).strip()
    return want


# ------------------------------------------------------------------------------------------------ the stick
def _drive_type(root):
    return ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(os.path.abspath(root))[0] + "\\")


def _label(root):
    buf = ctypes.create_unicode_buffer(261)
    ok = ctypes.windll.kernel32.GetVolumeInformationW(os.path.splitdrive(os.path.abspath(root))[0] + "\\", buf, 261, None, None, None, None, 0)
    return buf.value if ok else None


def find_stick(label="REMOVABLE_USB_DRIVE"):
    """the root of the removable volume with this label (never trust a drive letter or Test-Path after an eject)"""
    for i in range(26):
        if not (ctypes.windll.kernel32.GetLogicalDrives() >> i) & 1:
            continue
        root = f"{chr(65 + i)}:\\"
        if ctypes.windll.kernel32.GetDriveTypeW(root) == 2 and (_label(root) or "").upper() == label.upper():
            return root
    return None


def plan_stick(nc_dir, stick_root, only=None, date=None):
    """what a send would do (nothing written): the files, their hashes, what moves out of the root, the brief"""
    progs, man = published(nc_dir, only)
    date = date or _RD.job_date()
    names = {n for n, _, _ in progs}
    root_items = sorted(os.listdir(stick_root)) if os.path.isdir(stick_root) else []
    move = []
    for it in root_items:
        if it.lower() in KEEP_IN_ROOT or it.lower().startswith("old files"):
            continue
        p = os.path.join(stick_root, it)
        if it in names and os.path.isfile(p) and sha256(p) == dict((n, h) for n, _, h in progs)[it]:
            continue                                             # already there, identical: stays
        move.append(it)
    bits = {}
    for n, p, h in progs:
        b = brief(p)
        bits[n] = b
    tools = sorted({b["TOOL"] for b in bits.values() if b["TOOL"]})
    return dict(doc=man.get("doc"), programs=[dict(file=n, sha256=h) for n, _, h in progs], move_to_old=move,
                old_folder=f"Old Files {date}", stick=stick_root, brief=bits, bits_needed=tools,
                say=_say(bits))


def _say(bits):
    """the one block Joe reads before he goes down: bit, zero, stock per program"""
    lines = []
    for n, b in bits.items():
        lines.append(f"{n}: {b['TOOL'] or 'bit ?'}; {b['DATUM'] or 'zero ?'}; {b['SETUP'] or 'stock ?'}")
    return "\n".join(lines)


def snapshot(progs, approved=None):
    """the verified programs copied into a private folder, each re-hashed against what was approved: the send uses THESE bytes, so a
    file changed after the check / Joe's Yes cannot go out. Returns [(name, snapshot path, sha256)] + the folder"""
    import tempfile
    d = tempfile.mkdtemp(prefix="cozy_send_")
    out = []
    for n, p, h in progs:
        if approved is not None and approved.get(n) != h:
            raise PermissionError(f"{n} is not the file that was approved")
        dst = inside(d, os.path.join(d, plain_name(n)))
        shutil.copyfile(p, dst)
        if sha256(dst) != h:
            raise PermissionError(f"{n} changed while it was being taken - nothing sent")
        out.append((n, dst, h))
    return out, d


def send_stick(nc_dir, stick_root, backup_root, only=None, date=None, eject=False, log=print, progs=None):
    """the send itself (the caller has passed the gates): backup -> old files aside -> copy + verify -> (eject + prove).
    progs = the exact (name, path, sha256) set that was verified and confirmed (a snapshot); without it the published folder is read"""
    pl = plan_stick(nc_dir, stick_root, only, date)
    if progs is None:
        progs, _ = published(nc_dir, only)
    elif sorted((n, h) for n, _, h in progs) != sorted((p["file"], p["sha256"]) for p in pl["programs"]):
        raise PermissionError("the published set changed after it was confirmed - nothing sent")
    stamp = time.strftime("%Y-%m-%d %H%M%S")
    # 1 back the whole stick up (copy + verify size of every file)
    bk = os.path.join(backup_root, f"{os.path.basename(os.path.normpath(stick_root)) or 'stick'} backup {stamp}")
    k = 2
    while os.path.exists(bk):                                    # never mix two backups
        bk = os.path.join(backup_root, f"{os.path.basename(os.path.normpath(stick_root)) or 'stick'} backup {stamp} ({k})")
        k += 1
    n_bk = 0
    for dp, dn, fn in os.walk(stick_root):
        dn[:] = [d for d in dn if d.lower() not in ("system volume information", "$recycle.bin")]
        for f in fn:
            src = os.path.join(dp, f)
            dst = os.path.join(bk, os.path.relpath(src, stick_root))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            if os.path.getsize(dst) != os.path.getsize(src) or sha256(dst) != sha256(src):
                raise IOError(f"backup of {src} does not match - nothing was changed on the stick")
            n_bk += 1
    log(f"backed up {n_bk} files to {bk}")
    # 2 the root keeps only what Joe runs now: everything else to Old Files <date> (never deleted)
    old = os.path.join(stick_root, pl["old_folder"])
    for it in pl["move_to_old"]:
        os.makedirs(old, exist_ok=True)
        dst = os.path.join(old, it)
        if os.path.exists(dst):
            base, ext = os.path.splitext(it)
            dst = os.path.join(old, f"{base} ({stamp}){ext}")
        shutil.move(os.path.join(stick_root, it), dst)
    log(f"moved {len(pl['move_to_old'])} old item(s) to {old}" if pl["move_to_old"] else "the root held nothing else")
    # 3 copy + verify
    sent = []
    for n, p, h in progs:
        if sha256(p) != h:                                       # the approved bytes, re-checked right before the copy
            raise PermissionError(f"{n} changed after it was approved - nothing more sent")
        dst = inside(stick_root, os.path.join(stick_root, plain_name(n)))
        tmp = dst + ".part"
        shutil.copyfile(p, tmp)
        os.replace(tmp, dst)
        if sha256(dst) != h:
            raise IOError(f"{n} on the stick does not match its checked file - do NOT run it")
        sent.append(dict(file=n, sha256=h))
    root_now = sorted(x for x in os.listdir(stick_root) if x.lower() not in KEEP_IN_ROOT and not x.lower().startswith("old files"))
    extra = sorted(set(root_now) - {s["file"] for s in sent})
    if extra:
        raise RuntimeError(f"the stick root still holds {extra} - not only what Joe runs now")
    out = dict(sent=sent, backup=bk, backed_up=n_bk, moved=pl["move_to_old"], old_folder=old if pl["move_to_old"] else None, root=root_now,
               say=pl["say"], bits_needed=pl["bits_needed"])
    # 4 eject + prove it by the label
    if eject:
        out["ejected"] = eject_stick(stick_root)
    return out


def eject_stick(root):
    """eject through the shell (like Explorer's Eject), then prove it: the label must be gone"""
    label = _label(root)
    drive = os.path.splitdrive(os.path.abspath(root))[0]
    ps = f"(New-Object -comObject Shell.Application).Namespace(17).ParseName('{drive}').InvokeVerb('Eject')"
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=60, creationflags=0x08000000)
    for _ in range(20):
        time.sleep(0.5)
        if find_stick(label or "REMOVABLE_USB_DRIVE") is None:
            return dict(ejected=True, label=label)
    return dict(ejected=False, label=label, note="Windows did not let go of the stick - eject it from the tray before pulling it")


# ------------------------------------------------------------------------------------------------ MASSO Link outbox
def stage_link(nc_dir, outbox_root, only=None):
    """the checked programs copied (hash-verified) into a fresh outbox folder for MASSO Link"""
    progs, man = published(nc_dir, only)
    d = inside(outbox_root, os.path.join(outbox_root, f"{time.strftime('%Y-%m-%d %H%M%S')} {safe_word(man.get('doc', 'job'))}"))
    os.makedirs(d)
    for n, p, h in progs:
        dst = inside(d, os.path.join(d, plain_name(n)))
        shutil.copyfile(p, dst)
        if sha256(dst) != h:
            raise IOError(f"{n}: the outbox copy does not match")
    bits = {n: brief(p) for n, p, _ in progs}
    note = ("Open MASSO Link, connect to the Masso (192.0.2.10, 2.4 GHz Wi-Fi), drag these files in and press Send File. Leave the "
            "folder name EMPTY so they land in the stick ROOT. If MASSO Link reports 'file transfer' failed on the root (a known MASSO "
            "Link fault), type today's date as the folder name and pick them from that folder at the Masso. The stick's old root files "
            "cannot be moved aside remotely - clear them at the Masso so only these are in the root.")
    with open(os.path.join(d, "READ FIRST - MASSO Link.txt"), "w", encoding="utf-8") as f:
        f.write(note + "\n\n" + _say(bits) + "\n")
    return dict(outbox=d, files=[dict(file=n, sha256=h) for n, _, h in progs], note=note, say=_say(bits))


def joe_confirms(say, files, stick):
    """an OS prompt on Rowan's own screen (Yes / No) that Joe answers with his hand - the one thing an HTTP caller cannot do for him"""
    MB_YESNO, MB_ICONQUESTION, MB_TOPMOST, MB_SETFOREGROUND, MB_DEFBUTTON2, IDYES = 0x4, 0x20, 0x40000, 0x10000, 0x100, 6
    nl = chr(10)
    text = (f"Send {len(files)} program(s) to the stick {stick}?" + nl * 2 + nl.join(files) + nl * 2 + say + nl * 2 +
            "The stick is backed up first; other root files move to 'Old Files'.")
    t0 = time.monotonic()
    r = ctypes.windll.user32.MessageBoxW(None, text[:3000], "Bois D'Arc Design - Send to Masso",
                                         MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND | MB_DEFBUTTON2)   # No is the default
    return r == IDYES and time.monotonic() - t0 >= 1.5          # a Yes faster than a person reads (a queued keypress) counts as No


def rehearsal_root(path, sandboxes):
    """a FAKE stick only inside a sandbox (the temp folder or the engine's projects/_stick_rehearsal), never a drive root, never a link"""
    if str(path).startswith(("\\\\", "//")):
        raise PermissionError("a network path cannot be a rehearsal stick")
    p = os.path.abspath(path)
    if os.path.splitdrive(p)[1].strip(chr(92) + "/") == "":
        raise PermissionError(f"{p} is a drive root - a rehearsal runs in a sandbox folder")
    if os.path.realpath(p) != p and os.path.exists(p):
        raise PermissionError(f"{p} is a link / junction - refused")
    rp = os.path.realpath(p)
    sb_ok = [sb for sb in sandboxes if os.path.commonpath([os.path.realpath(sb), rp]) == os.path.realpath(sb) and rp != os.path.realpath(sb)]
    if not sb_ok:
        raise PermissionError(f"{p} is not a folder INSIDE a rehearsal sandbox ({', '.join(sandboxes)})")
    vol = ctypes.create_unicode_buffer(261)
    ctypes.windll.kernel32.GetVolumePathNameW(os.path.realpath(p), vol, 261)
    if ctypes.windll.kernel32.GetDriveTypeW(vol.value) == 2 or (_label(vol.value) or "").upper() == "REMOVABLE_USB_DRIVE":
        raise PermissionError(f"{p} is on a removable drive - a rehearsal never touches a real stick")
    return p, os.path.realpath(sb_ok[0])
