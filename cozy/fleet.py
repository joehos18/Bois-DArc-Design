"""Small fleet helpers for lockstep work (Rowan -> Area51 / GOLF_SIM), copy only - nothing is downloaded.
  ps(host, script)                      run PowerShell on a host (sent -EncodedCommand: the remote shell is cmd.exe, pipes would break)
  push(host, src_parent, name, dst_parent, excludes)   stream a folder with tar over ssh (binary-safe through cmd.exe, no temp zip)"""
import base64
import os
import subprocess

OPENSSH = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH", "ssh.exe")
HOSTS = {"Area51": "jhos1@198.51.100.10", "GOLF_SIM": "jhos1@198.51.100.10"}
NOWIN = 0x08000000


def ps(host, script, timeout=600):
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    r = subprocess.run([OPENSSH, "-F", "NUL", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "powershell", "-NoProfile",
                        "-NonInteractive", "-EncodedCommand", enc], capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)
    out = "\n".join(l for l in r.stdout.splitlines() if not l.startswith(("#< CLIXML", "<Objs")))
    return r.returncode, out.strip(), r.stderr.strip()


def push(host, src_parent, name, dst_parent, excludes=(), timeout=3600):
    """tar -c -C src_parent name | ssh host tar -x -C dst_parent   (Windows bsdtar both ends)"""
    ex = " ".join(f'--exclude="{e}"' for e in excludes)
    cmd = (f'tar -c -f - {ex} -C "{src_parent}" "{name}" | "{OPENSSH}" -F NUL -o BatchMode=yes {host} '
           f'"tar -x -f - -C \\"{dst_parent}\\""')
    r = subprocess.run('cmd /s /c "' + cmd + '"', capture_output=True, text=True, timeout=timeout, creationflags=NOWIN)   # a string: no list re-quoting
    return r.returncode, r.stderr.strip()[-800:]
