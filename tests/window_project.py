"""A project with one run of each analogue measurement, on the simulated analyzer, for the tests that read every page
of the window as it is drawn: a 20 dB amplifier into 8 ohms with some hum, the hookup confirmed, then Noise & hum,
Frequency response, both stepped sweeps, Square & triangle, Intermodulation, Crosstalk, Output impedance (its load
swapped half-way, as a person would), Readings over time and Level & distortion, each run once; and a converter whose
DAC page shows its check, with a run of its Noise & hum, Intermodulation and Readings over time kept beside it.
Nothing of the person's."""
from __future__ import annotations

import time
from pathlib import Path

RUNS = ("noise", "fr", "tvf", "tvl", "wave", "imd", "xtalk", "zout", "trend", "thd")


def serve_analogue(tmp: Path):
    """(controller, server) with every run made and Level & distortion on show; the caller shuts both down."""
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    from qa403.dut import OutputStage
    from qa403.fake import FakeAnalyzer

    stage = OutputStage(r_ohm=1.1, l_h=25e-6, load_ohm=8.0)
    factory = lambda: FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, dut_gain_db=20.0, dut_clip_v=12.0,  # noqa: E731
                                   dut_out=stage, realtime=False, hum=[(60.0, 3e-5), (180.0, 8e-6), (120.0, 2e-6), (17500.0, 1.5e-6)])
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False, fake_factory=factory)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.new_project("Power amplifier", {"dut": "device", "device": "Power amplifier"})
    ctl.connect()
    ctl.patch_settings({"thd": {"fft": 32768}, "tvf": {"pts": "ISO3", "fft": 8192, "settle": None}, "tvl": {"fft": 8192}})
    ctl.patch_settings({"session": {"load": 8}, "thd": {"drive": "Output watts", "outW": 1.0, "range": "Auto"},
                        "zout": {"load2": 4, "pts": "ISO3", "fft": 8192},
                        "tvl": {"drive": "Output watts", "fromW": 0.05, "toW": 10.0, "step": 1.0, "stopAt": 10},
                        "fr": {"drive": "Output volts", "outV": 2.83, "range": "Auto"},
                        "trend": {"duration": 4.0, "every": 1, "fft": 8192}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    for m in RUNS:
        job = ctl.run(m)
        if m == "zout":
            while ctl.job_info(job["id"])["state"] == "running":
                time.sleep(0.05)
            stage.load_ohm = 4.0
            ctl.continue_job(job["id"], by="the test")
        ctl.wait_job(job["id"], 300)
        if m == "zout":
            stage.load_ohm = 8.0
            ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    ctl.set_view({"page": "thd"})
    return ctl, srv


def serve_converter(tmp: Path):
    """(controller, server) for a converter: a DAC played from this computer (the simulated device), its path checked
    by a DAC run kept in the project and on show on the DAC page; the caller shuts both down."""
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.new_project("Converter", {"dut": "none"})
    ctl.connect()
    ctl.patch_settings({"analyzer": {"settle": 0.1},
                        "dac": {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.25}})
    ctl.confirm_hookup([True] * len(ctl.hookup_info()["checks"]), by="the test")
    job = ctl.run("dac")
    for _ in range(6):
        info = ctl.wait_job(job["id"], 300)
        if info["state"] != "waiting":
            break
        ctl.continue_job(job["id"], by="the test")
    assert ctl.job_info(job["id"])["state"] == "done", ctl.job_info(job["id"])
    # a converter's Noise & hum, Intermodulation and Readings over time, as a DAC run of each keeps them (the
    # fixtures beside tests/test_present_pages.py: their recordings are not kept, so nothing is analysed again)
    import gzip
    import json
    from app import engine as E
    here = Path(__file__).resolve().parent / "fixtures" / "present"
    for m in ("noise", "imd", "trend"):
        with gzip.open(here / f"pages_dc_{m}.json.gz", "rt", encoding="utf-8") as f:
            r = json.load(f)
        info = ctl.session.add_run(m, r.get("settings") or ctl.settings, E.Raw(m, 48000, {}), r["results"], r.get("verdict"))
        ctl.open_run(info["id"])
    ctl.set_view({"page": "dac"})
    return ctl, srv


# -- the words guard's projects (tests/test_window_words.py) -------------------------------------------------------------
# Every measurement page's runs, kept as runs of one project of each kind on the simulated analyzer (nothing plays): the
# runs made for the guard by this version (words_<store>_<page>, tests/fixtures/present/make_words_fixtures.py) first,
# then the runs earlier releases kept beside the page tests (their stored words as those versions wrote them: an empty
# result, one channel, a clipped run, a failed check of each kind the fixtures hold, a run stopped half way).
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "present"
WORDS_PROJECTS = {
    # the acceptance case first: a DAC fed by test files played by this computer
    "dc": ("DAC, test files", {"dut": "none"}, {"dac": {"source": "Test files", "player": "This computer"}},
           ("words_wc_*", "check_dc_*", "check_dx_*", "pages_dc_*", "pages_dx_*", "sweep_dc_*", "sweep_dx_*", "sweep_olddac_*",
            "analog2_dc_*", "ux_[abcdf]")),
    # the audio-device route: PCM, and DSD where the page has a DSD form (the DSD runs earlier releases kept were made
    # on this route)
    "da": ("DAC, audio device", {"dut": "none"}, {"dac": {"source": "Audio device"}},
           ("words_wd_*", "words_ws_*", "dac_thd", "dac_thd_old_*", "check_dc_dsd", "pages_dc_*_dsd")),
    "an": ("Power amplifier", {"dut": "device", "device": "Power amplifier"}, {"session": {"load": 8}},
           ("words_wa_*", "pages_an_*", "pages_ax_*", "sweep_aw_*", "sweep_ac_*", "sweep_old_*", "analog2_an_*", "analog2_ae_*",
            "analog2_ao_*", "analog2_ax_*", "analog2_ay_*", "analog/*", "analogue_thd*", "ux_e")),
}
# the prompts the fixture maker met, by the store they belong to
WORDS_PROMPTS = {"dc": ("wc", "wp"), "da": ("wd", "ws"), "an": ("wa",)}


def words_records(kind: str):
    """[(fixture name, record)] of a project kind, in the order they are kept (this version's runs first)."""
    import gzip
    import json
    out = []
    for pat in WORDS_PROJECTS[kind][3]:
        for f in sorted(FIXTURES.glob(pat + ".json*")):
            if kind == "dc" and "dsd" in f.name:
                continue                                  # (a DSD run: the audio-device route's)
            r = json.load(gzip.open(f, "rt", encoding="utf-8") if f.suffix == ".gz" else open(f, encoding="utf-8"))
            if isinstance(r, dict) and isinstance(r.get("results"), dict) and r.get("meas"):
                out.append((str(f.relative_to(FIXTURES)).split(".json")[0], r))
    return out


def serve_words(tmp: Path, kind: str):
    """(controller, server, empty project's path, project's path, {page: [(run id, fixture name)]}) for a project kind:
    a project with nothing run, then the project with every run of the kind kept (open, on show). The caller shuts both
    down."""
    from app import engine as E
    from app.controller import Controller
    from app.server import AppServer
    from app.store import Store
    name, fields, patch, _ = WORDS_PROJECTS[kind]
    ctl = Controller(Store(tmp / "d", config_dir=tmp / "c"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=None).start()
    ctl.patch_settings({"analyzer": {"settle": 0.1}})
    ctl.connect()
    empty = ctl.new_project(name + ", nothing run yet", dict(fields))["path"]
    ctl.patch_settings(patch)
    path = ctl.new_project(name, dict(fields))["path"]
    ctl.patch_settings(patch)
    runs: dict = {}
    for label, r in words_records(kind):
        m = r["meas"]
        extra = {k: r[k] for k in ("appVersion", "created", "createdUtc", "name", "note") if r.get(k)}
        info = ctl.session.add_run(m, r.get("settings") or ctl.settings, E.Raw(m, 48000, {}), r["results"], r.get("verdict"), extra or None)
        runs.setdefault(m, []).append((info["id"], label))
    return ctl, srv, empty, path, runs
