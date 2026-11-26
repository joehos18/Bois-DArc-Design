"""R2-3 (Rowan gate 2a, Esme 11-01): publish's drive check fails CLOSED. Every Windows call goes through an injected `win`
object, so these run anywhere; the real ctypes backend is publish._Win (Windows gate). No module patching."""
import json
import os

import pytest

from cozy import publish as P


class FakeWin:
    def __init__(self, root="/", label="DATA", kind=3, bus=11, label_fails=False, path_fails=False):
        self.root, self.label, self.kind, self.bus = root, label, kind, bus
        self.label_fails, self.path_fails, self.asked = label_fails, path_fails, []

    def volume_path(self, path):
        self.asked.append(path)
        if self.path_fails:
            raise OSError("GetVolumePathNameW failed")
        return self.root

    def volume_label(self, root):
        if self.label_fails:
            raise OSError("GetVolumeInformationW failed (21)")
        return self.label

    def drive_type(self, root):
        return self.kind

    def bus_type(self, root):
        return self.bus


def test_a_failed_volume_information_call_refuses(tmp_path):
    with pytest.raises(PermissionError, match="could not be checked"):
        P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(label_fails=True))


def test_a_failed_volume_path_call_refuses(tmp_path):
    with pytest.raises(PermissionError, match="could not be checked"):
        P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(path_fails=True))


def test_dest_resolves_through_its_nearest_existing_ancestor_realpath(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        import subprocess
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("directory symlink/junction creation not permitted")
    w = FakeWin()
    P.refuse_machine_paths(str(link / "River" / "NC"), win=w)
    assert w.asked == [os.path.realpath(str(real))]


def test_a_removable_drive_keeps_its_refusal(tmp_path):
    with pytest.raises(PermissionError, match="never writes the REMOVABLE_USB_DRIVE or a stick"):
        P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(kind=2))


@pytest.mark.parametrize("kind", [0, 1, 4, 5, 6])
def test_only_a_fixed_drive_passes(tmp_path, kind):
    with pytest.raises(PermissionError, match="not on a fixed drive"):
        P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(kind=kind))


@pytest.mark.parametrize("bus", [7, 12, 13])
def test_usb_sd_and_mmc_buses_refuse_even_as_a_fixed_drive(tmp_path, bus):
    with pytest.raises(PermissionError, match="USB, SD or MMC"):
        P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(bus=bus))


@pytest.mark.parametrize("bus", [None, 11, 17, 8])
def test_a_fixed_drive_passes_when_the_bus_query_cannot_answer_or_is_not_removable(tmp_path, bus):
    P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(bus=bus))   # G: answers 122 (no bus) and must pass


def test_the_REMOVABLE_USB_DRIVE_label_still_refuses(tmp_path):
    with pytest.raises(PermissionError, match="REMOVABLE_USB_DRIVE"):
        P.refuse_machine_paths(str(tmp_path / "NC"), win=FakeWin(label="REMOVABLE_USB_DRIVE"))


def test_a_drive_root_as_dest_refuses(tmp_path):
    with pytest.raises(PermissionError, match="drive root"):
        P.refuse_machine_paths(str(tmp_path), win=FakeWin(root=os.path.realpath(str(tmp_path))))


def test_off_windows_without_a_backend_it_refuses(tmp_path):
    if os.name == "nt":
        pytest.skip("the real backend runs on Windows")
    with pytest.raises(PermissionError, match="could not be checked"):
        P.refuse_machine_paths(str(tmp_path / "NC"))


def summary(tmp_path, names):
    nc = tmp_path / "run"
    nc.mkdir(exist_ok=True)
    for n in names:
        if os.path.basename(n) == n and n not in ("", ".", ".."):
            (nc / n).write_text("G0 X0\n")
    return dict(all_pass=True, nc_dir=str(nc), files=list(names), doc="D",
                cozycheck=dict(jobs=[dict(programs=[dict(program=n, pass_=True) for n in names])]),
                joinery=dict(programs=[dict(file=n, audit=dict(**{"pass": True})) for n in names]),
                relief={"audit": {"pass": False}, "files": []})


@pytest.mark.parametrize("name", ["../escape.nc", "sub/x.nc", "sub\\x.nc", "..", ""])
def test_a_program_name_that_is_not_a_plain_file_name_refuses_and_writes_nothing(tmp_path, name):
    dest = tmp_path / "River" / "NC"
    with pytest.raises(PermissionError, match="not a plain file name"):
        P.publish(summary(tmp_path, [name]), str(dest), win=FakeWin())
    assert not dest.exists()


def test_extras_never_overwrite_different_content(tmp_path):
    dest = tmp_path / "River" / "NC"
    (tmp_path / "River").mkdir()
    (tmp_path / "River" / "notes.txt").write_text("Joe's")
    extra = tmp_path / "notes.txt"
    extra.write_text("new")
    with pytest.raises(FileExistsError, match="DIFFERENT content"):
        P.publish(summary(tmp_path, ["a.nc"]), str(dest), [str(extra)], win=FakeWin())
    assert (tmp_path / "River" / "notes.txt").read_text() == "Joe's"


def test_extras_with_the_same_content_and_a_plain_publish_still_work(tmp_path):
    dest = tmp_path / "River" / "NC"
    (tmp_path / "River").mkdir()
    (tmp_path / "River" / "notes.txt").write_text("same")
    extra = tmp_path / "notes.txt"
    extra.write_text("same")
    man = P.publish(summary(tmp_path, ["a.nc"]), str(dest), [str(extra)], win=FakeWin())
    assert [p["file"] for p in man["programs"]] == ["a.nc"]
    assert json.loads((tmp_path / "River" / "PUBLISHED.json").read_text())["extra"] == ["notes.txt"]
