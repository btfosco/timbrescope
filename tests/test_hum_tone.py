"""A tone on the mains or its first multiples hides any hum inside THD+N's notch (Metzler, AMH p.25), and a dip in
THD+N against frequency at the mains is the sign of a hum problem (pp.31-32)."""
from app import engine as E
from app import settings as ST
from qa403 import QA403
from qa403.fake import FakeAnalyzer


def test_which_tones_hide_the_hum():
    assert E.mains_hit(100.0, 50, E.HUM_HIDE_HZ) == 2 and E.mains_hit(120.0, 60, E.HUM_HIDE_HZ) == 2
    assert E.mains_hit(1000.0, 50, E.HUM_HIDE_HZ) is None                         # the 20th: beyond the multiples that matter
    assert E.mains_hit(35.0, 50, E.HUM_HIDE_HZ) is None and E.mains_hit(35.0, 60, E.HUM_HIDE_HZ) is None
    w = E.hum_checks(100.0, 50)
    assert w[0]["level"] == "warn" and "100 Hz" in w[0]["text"] and "second multiple" in w[0]["text"]
    clear = float(w[0]["text"].split(". ")[-1].split(" Hz")[0])
    assert E.mains_hit(clear, 50, E.HUM_HIDE_HZ) is None
    assert E.hum_checks(1000.0, 60) == []
    h = E.hum_checks(20.0, 60)                                                       # H3 of 20 Hz is 60 Hz itself
    assert len(h) == 1 and h[0]["level"] == "ok" and "H3" in h[0]["text"]


def test_a_sweep_with_hum_dips_at_the_mains_and_says_so():
    fake = FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, hum=[(60.0, 3e-4)])
    qa = QA403(fake, relock_s=0)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.validate_patch(ST.defaults(), {"noise": {"mains": 60}, "tvf": {"start": 40.0, "stop": 100.0, "pts": "3", "level": -20.0, "fft": 32768}})
    r = E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)
    texts = " ".join(c["text"] for c in r["checks"])
    assert "sit on the mains" in texts and "dips by" in texts and "hum problem" in texts


def _push_pull_sweep(hum=None):
    from qa403.dut import demo_fake_kwargs
    kw, _ = demo_fake_kwargs("Push-pull amp")
    kw.pop("wiring", None)
    if hum is not None:
        kw["hum"] = hum
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, **kw), settle_s=0.0, relock_s=0, sample_rate=48000)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    for g, kv in {"tvf": {"level": -40.0, "settle": None, "stop": 200.0}, "session": {"load": 8.0}, "noise": {"mains": 60}}.items():
        s = ST.validate_patch(s, {g: kv})
    return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)


def test_a_frequency_sweep_leaves_out_harmonics_that_fall_on_the_mains_and_says_so():
    """sweeps2-6: the Push-pull demo amplifier at 10 mV in (its own THD -104 dB): H3, H6 and H9 of 20.5 Hz fall on 60, 120
    and 180 Hz and read its hum as -59 dB of THD, which 'THD at the first step' and 'Worst THD, normalised' took up."""
    r = _push_pull_sweep()
    for c in "LR":
        ch = r["channels"][c]
        assert ch["thdFirst"] is None or ch["thdFirst"] < -70, ch
        assert ch["worstThdNorm"] is None or ch["worstThdNorm"] < -70, ch
        assert ch["thdFirstLeftOut"] and 3 in ch["thdFirstLeftOut"]
    first = r["steps"][0]
    assert first["L"]["thd"] is not None and first["L"]["thd"] > -70          # the table keeps THD as measured
    hit = [x["text"] for x in r["checks"] if "harmonics fall on the mains" in x["text"]]
    assert len(hit) == 1 and "20.5 Hz" in hit[0] and "H3" in hit[0], hit
    quiet = _push_pull_sweep(hum=[])                                         # the same amplifier, its hum taken away
    assert not any("harmonics fall on the mains" in x["text"] for x in quiet["checks"])
    assert all(quiet["channels"][c]["thdFirstLeftOut"] is None for c in "LR")
