"""Who plays a DSD test file, and how: a player on a real device plays none, whatever its name or its manifest says; the
simulated DAC takes one by DoP up to DSD512, and above that its bits as they are, with the same output. The rates above
DSD256 are in the program's list in these tests alone."""
import json

import numpy as np
import pytest

from conftest import need_native
from dac import model as M
from dac import run as RUN
from dac.errors import OpenRefused, Refused
from dac.files import header as H
from dac.files.dsdiff import write_dsdiff
from dac.files.dsf import write_dsf
from dac.files.manifest import MANIFEST_NAME, Manifest, file_digest
from dac.files.wav import write_wav
from dac.sink import device as DV
from dac.sink import fakehal as FH
from dac.sink import files as FS
from app import dacplayer as DP
from app import dacsource as DS

DSD64 = 2822400
DAC = "usb-dac-1"


class _Now:
    """A timer that starts at once."""

    def __init__(self, s, fn, args=()):
        self.fn, self.args, self.daemon = fn, args, True

    def start(self):
        self.fn(*self.args)

    def cancel(self):
        pass


def _device(tmp_path):
    need_native("the audio ring")
    state = tmp_path / "dac" / "devices"
    # it lists DoP's carrier rate for DSD64: the words would open and play as PCM
    hal = FH.FakeHal(state / DV.FAKE_STATE_FILE, clock="manual",
                     devices=[FH.device_state(DAC, "Bench DAC", transport="usb", rates=(44100, 48000, 176400, 192000))])
    return hal, DV.DeviceSink(hal, state, guard=False)


def _bits(n=64000, ch=2):
    return np.random.default_rng(1).integers(0, 2, (n, ch), dtype=np.uint8)


def _dsd_file(path, container):
    (write_dsf if container == "dsf" else write_dsdiff)(path, _bits(), DSD64)
    return path


# --- a player on a real device ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("container", ("dsf", "dsdiff"))
@pytest.mark.parametrize("name", ("a.dsf", "a.dff", "a.wav", "a"))
def test_a_player_on_a_real_device_refuses_every_dsd_file(tmp_path, container, name):
    """By what the file holds and by its name, before the device is opened, set or played to."""
    hal, sink = _device(tmp_path)
    found, calls = hal.state(DAC), len(hal.calls)
    f = _dsd_file(tmp_path / name, container)
    p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
    try:
        for ask in (lambda: p.prepare(f), lambda: p.play(f), lambda: p.prepare(f, lead="noise", lead_s=0.1)):
            with pytest.raises(OpenRefused) as e:
                ask()
            assert e.value.code == "not_offered" and "PCM only" in e.value.words
            assert DS._refusal_of(e.value).code == DS.CODE_FORMAT
        # nor when it is handed one as if it had been prepared
        p._start(f, p._gen)
        assert "PCM only" in p.status()["words"]
        assert p.stream is None and p.readbacks == [] and not list((tmp_path / "c").rglob("*.*"))
    finally:
        p.close()
    assert hal.state(DAC) == found and not [c for c in hal.calls[calls:] if c[0] in ("take", "rate", "format", "volume", "mute")], hal.calls


def test_a_wav_plays_on_it_as_before_whatever_its_name(tmp_path):
    hal, sink = _device(tmp_path)
    codes = (np.arange(9600).reshape(4800, 2) % 2000 - 1000).astype(np.int64)
    for name in ("a.wav", "b.WAV", "noname"):
        write_wav(tmp_path / name, codes, 44100, 16)
        p = DP.DevicePlayer(sink, DAC, folder=tmp_path / "c", timer=_Now)
        try:
            p.play(p.prepare(tmp_path / name))
            assert p.status()["words"] == "" and p.status()["startedAt"] is not None
        finally:
            p.close()


def test_macos_player_starts_on_no_dsd_file(tmp_path):
    f = _dsd_file(tmp_path / "a.wav", "dsf")
    p = DP.ComputerPlayer(popen=lambda *a, **k: pytest.fail("a player was started"), folder=tmp_path / "c")
    try:
        with pytest.raises(OpenRefused, match="PCM only"):
            p.play(f)
    finally:
        p.close()


@pytest.mark.parametrize("container, ext", (("wav", "dsf"), ("wav", "dff"), ("dsf", "wav"), ("dsf", "dff"), ("dsdiff", "dsf")))
def test_a_manifest_whose_container_is_not_its_files_name_is_no_set_of_this_program(tmp_path, monkeypatch, container, ext):
    monkeypatch.setattr(H, "header_dsd", lambda number, r, profile="quiet", seed=1: np.ones((64, 2), np.uint8))
    spec = M.spec("sine", 48000, bits=16)
    FS.write_set(tmp_path, [RUN.Plan("t", spec, seconds=0.05, ranges="one")], "wav")
    assert FS.earlier_set(tmp_path) is not None
    man = json.loads((tmp_path / MANIFEST_NAME).read_text())
    e = man["files"][0]
    (tmp_path / e["path"]).unlink()
    e["path"], e["container"] = f"0001-t.{ext}", container
    _dsd_file(tmp_path / e["path"], "dsf" if ext != "dff" else "dsdiff")
    e["fileDigest"] = file_digest(tmp_path / e["path"])
    (tmp_path / MANIFEST_NAME).write_text(json.dumps(man))
    assert Manifest.read(tmp_path).files[0].container == container
    with pytest.raises(Refused) as r:
        FS.earlier_set(tmp_path)
    assert e["path"] in r.value.words
