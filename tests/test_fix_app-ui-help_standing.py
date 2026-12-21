"""The standing topic says where THD+N at full level can be judged, and why a figure reads "not judged" [design 2.2,
7.6, 11.2; AES17 5.2.11].

The characterisation holds the generator GEN_UNDER_MIN_DB under its output range's full scale [design 7.6], judged on
each output leg, and it is made on the loopback of the wiring it is for (since 0.51.0 unbalanced or balanced,
Controller.characterise's `wiring`, unbalanced when left out, whatever the project's wiring), so its loudest harmonics
tone is about +10 dBV (3.2 V) unbalanced and about +16 dBV (6.3 V) balanced, where each leg plays half the voltage, and
only with the level chosen on its sheet that high (never above an open project's ceiling: Controller.char_armed_dbv). A
run read with balanced inputs looks up the characterisation for balanced inputs (CH.kept by the project's input
wiring), and is judged against it alone. A DAC's tone louder than any characterised point on its range is judged against no
figure: a figure held from a quieter tone is not judged (dac.meas.aes17.held_standing). The analyzer's own gain
non-linearity is not in the characterisation at all, so 6.3.7 reads not judged on every run whatever the person does
(LIN_ACCURACY_UNKNOWN)."""
import json
import math
import time
from pathlib import Path

import pytest

import dac.native as N
from app import characterise as CH
from app import settings as ST
from app.controller import Controller
from app.store import Store
from dac.meas import aes17 as A17
from dac.meas import aes17more as A17M
from conftest import char_confirm  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HELP = json.loads((ROOT / "app" / "ui" / "help.json").read_text(encoding="utf-8"))


def _standing() -> str:
    return " ".join(HELP["topics"]["dac_standing"]["paras"])


def _top_dbv(out_scale: float) -> float:
    """The loudest tone (dBV at the device, to 0.1 dB) the characterisation's generator plays with this wiring."""
    lv = 30.0
    while CH._gen_range(lv, out_scale) is None:
        lv -= 0.1
    return round(lv, 1)


def test_the_characterised_level_is_about_10_dbv_unbalanced():
    assert _top_dbv(1.0) == 10.0
    assert _top_dbv(0.5) == 16.0          # balanced: each leg half the voltage (since 0.51.0)
    # not reached under the project's ceiling as it stands unless raised
    assert Controller.char_armed_dbv(ST.defaults()) == ST.CEILING_DBV == 0.0


@pytest.fixture
def ctl(tmp_path, monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    c = Controller(Store(tmp_path / "projects", config_dir=tmp_path / "config"), demo=True, fake_realtime=False)
    c.new_project("Balanced")
    c.patch_settings({"analyzer": {"settle": 0.1}})
    c.connect()
    yield c
    c.shutdown()
    N.reset()


def _wait(c, jid, states, timeout=120.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.01)
    raise AssertionError(f"job {jid} never reached {states}: {c.job_info(jid)}")


def test_a_balanced_project_has_no_characterisation_to_be_judged_against(ctl):
    """Control on the code the help describes: a characterisation made under a balanced project without `wiring` is
    kept for unbalanced inputs (the API's default), and the project's balanced inputs find none: never the other
    wiring's."""
    ctl.patch_settings({"path": {"mode": "Balanced"}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="test")
    ctl.qa.settle_s = 0.0
    job = ctl.characterise(by="test at the bench", steps=["loopback"], confirm=char_confirm(ctl))
    while True:
        j = _wait(ctl, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="test", prompt=j["prompt"]["n"])
        _wait(ctl, job["id"], ("running", "done", "failed", "cancelled"))
    assert j["state"] == "done", j
    got = ctl.characterisation()
    assert got["wiring"] == "balanced" and got["figures"] is None, got
    rate = got["rate"]
    unit = ctl.qa.info.serial if ctl.qa.info else ""
    assert CH.kept(ctl.store, rate, "unbalanced", unit=unit) is not None


def test_a_tone_above_the_characterised_levels_is_not_judged():
    """Control: a figure held from a quieter tone stays not judged (the earlier fix holds)."""
    st = A17.held_standing({"dbc": -110.0, "heldFromDb": 8.0})
    assert st.word == "not judged"


def test_the_help_names_the_balanced_characterisation_truly():
    # (changed on purpose, 0.51.0: balanced inputs are characterised, their loudest harmonics tone about +16 dBV)
    text = _standing()
    assert "for outputs of 2 to 5 V" not in text, text
    v_bal = 10 ** (_top_dbv(0.5) / 20)
    assert f"+{_top_dbv(0.5):.0f} dBV ({v_bal:.1f} V RMS) with balanced inputs" in text, text
    assert "wired balanced" not in text, text


def test_the_help_says_what_a_louder_output_and_a_balanced_run_get():
    text = _standing()
    v_unbal = 10 ** (_top_dbv(1.0) / 20)
    assert f"+{_top_dbv(1.0):.0f} dBV ({v_unbal:.1f} V RMS) with unbalanced inputs" in text, text
    # (changed on purpose, 0.51.0: each wiring its own characterisation, a run judged against its wiring's alone)
    assert "made on that wiring’s own loopback" in text, text
    assert "ceiling" in text
    assert "SINAD" in text and "ENOB" in text           # what a louder tone leaves not judged
    assert "judged only against the one saved for the wiring it reads with" in text, text
    para = next(p for p in HELP["topics"]["dac_standing"]["paras"] if "Not judged" in p)
    nj = para[para.index("Not judged"):]
    assert "each wiring has its own" in nj, nj


def test_not_judged_says_characterising_does_not_clear_gain_non_linearity():
    assert "gain non-linearity is not known" in A17M.LIN_ACCURACY_UNKNOWN     # the code: never in the characterisation
    para = next(p for p in HELP["topics"]["dac_standing"]["paras"] if "Not judged" in p)
    nj = para[para.index("Not judged"):]
    assert "gain non-linearity" in nj and "6.3.7" not in nj, nj           # no clause number in the window's words
    assert "every run" in nj, nj
    assert "as loud as the DAC’s" in nj, nj
    assert not nj.rstrip().endswith("characterise the analyzer first."), nj


def test_the_figures_kept_are_still_the_design_s():
    """Control: the full-level limit of [design 2.2] and the three-times margin are still quoted."""
    text = _standing()
    assert "about −104 to −107 dB" in text
    assert "three times better than what it verifies: 9.54 dB" in text and "5.2.11" not in text
    assert math.isclose(20 * math.log10(3), 9.54, abs_tol=0.005)
