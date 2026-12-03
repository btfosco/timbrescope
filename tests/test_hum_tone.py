"""A tone on the mains or its first multiples hides any hum inside THD+N's notch (Metzler, AMH p.25), and a dip in
THD+N against frequency at the mains is the sign of a hum problem (pp.31-32)."""
import pytest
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


def _flat_sweep(hum, floor, mains=60, stop=200.0):
    """A device with -52.8 dB of THD (H2 -53.0, H3 -66.0) at every frequency and a flat gain, swept from 20 Hz."""
    qa = QA403(FakeAnalyzer(wiring={"IN L": "OUT L±", "IN R": "OUT R±"}, distortion=(0.01, 0.01), hum=hum), settle_s=0.0, relock_s=0,
               sample_rate=48000)
    qa.connect()
    qa.arm(ST.CEILING_DBV, output="balanced")
    s = ST.defaults()
    for g, kv in {"tvf": {"level": -10.0, "settle": None, "stop": stop, "floor": floor}, "noise": {"mains": mains}}.items():
        s = ST.validate_patch(s, {g: kv})
    return E.analyse_tvf(E.acquire_tvf(E.Ctx(qa, s)), s)


def test_a_hum_free_device_keeps_every_harmonic_on_the_mains_in_its_normalised_thd():
    """sweeps-06-b14-1, gate-b14-n2: with no hum at all, H2 of 32.2 and 63 Hz (on 60 and 120 Hz) and H3 of 20.5, 39.6,
    80.6 Hz ... were left out of each step's normalised THD: the curve read -66.0 dB for the device's -52.8 at two steps
    and -53.0 at seven. A harmonic is left out only where hum is read there."""
    for floor in ("On", "Off"):
        r = _flat_sweep([], floor, stop=1000.0)
        for st in r["steps"]:
            x = st["L"]
            if 3 * st["f"] > 1050.0:
                break                                        # H3 above the sweep's top has no gain to correct by
            assert "hMains" not in x, (floor, st["f"], x.get("hMains"))
            assert abs(x["thdNorm"] - x["thd"]) < 0.1, (floor, st["f"], x["thdNorm"], x["thd"])
            assert x["hNorm"][0] is not None and x["hNorm"][1] is not None, (floor, st["f"], x["hNorm"])
        assert not any(c["text"].startswith("Hum was read") for c in r["checks"]), r["checks"]
        unsure = [c["text"] for c in r["checks"] if "can't be told from them" in c["text"]]
        # with the floor read, a quiet multiple is known to be quiet; without it, the steps on a multiple are named
        assert (not unsure) if floor == "On" else (len(unsure) == 1 and "H3 at 20.5 Hz" in unsure[0] and "32.2 Hz" in unsure[0]), unsure
        assert r["channels"]["L"]["thdFirstLeftOut"] is None and abs(r["channels"]["L"]["thdFirst"] + 52.8) < 0.1


def test_hum_read_on_a_multiple_leaves_its_harmonic_out_and_each_step_is_named():
    """gate-b14-n2: where hum is read at the multiple (here the generator-off floor shows 60 Hz), the harmonic on it is left
    out of the normalised THD and hNorm, and the check names every such step with its harmonics, not only the first."""
    from app import readings as RD
    r = _flat_sweep([(60.0, 3e-3)], "On")
    on = {round(st["f"], 1): st["L"]["hMains"] for st in r["steps"] if st["L"].get("hMains")}
    assert on.get(20.5) == [3] and on.get(32.2) == [2], on
    first = r["steps"][0]["L"]
    assert first["hNorm"][1] is None and abs(first["thdNorm"] - first["hNorm"][0]) < 0.05, first
    hit = [c["text"] for c in r["checks"] if c["text"].startswith("Hum was read")]
    assert len(hit) == 1 and "H3 at 20.5 Hz" in hit[0] and "H2 at 32.2 Hz" in hit[0], hit
    # what it leaves out named as the page shows it: the graph's view and THD in the THD+N and THD view (the steps table
    # has no THD column and the page no "normalised THD")
    assert "so THD corrected for the response (each step's and the worst), and THD at the first step, leave those harmonics out; " \
           "THD (the THD+N and THD view) counts them at the other steps." in hit[0], hit
    rows = {row[0]: row[1:] for row in RD.readings_rows("tvf", r)}
    assert "H3 at 20.5 Hz" in rows["  left out: hum on the mains"][0] and "H2 at 32.2 Hz" in rows["  left out: hum on the mains"][0], rows
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from app import plots
    for view in ("thdnorm", "hnorm"):                     # the report's plot rings those steps, and its legend says why
        fig, ax = plt.subplots()
        plots.draw(ax, "tvf", r, ST.defaults(), view=view)
        assert any(ln.get_label().startswith("ringed: a harmonic on the mains left out") for ln in ax.lines), view
        plt.close(fig)


def test_hum_seen_only_beside_a_harmonic_s_multiple_is_said_to_be_seen_beside_it():
    """sweeps-f06-b18-1: floor Off, hum only at 150 Hz on 50 Hz mains. The 32.2 and 80.6 Hz steps' H3 (96.7 and 242 Hz,
    on the hum-free 100 and 250 Hz) were left out on the hum seen at 150 Hz, and the check said 'Hum was read where the
    tone's harmonics fall on the mains' multiples', when none was read there. They are still left out (saying less), and
    the check says the hum was seen on the multiples beside them."""
    r = _flat_sweep([(150.0, 2e-4)], "Off", mains=50)
    beside = {round(st["f"], 1): st["L"].get("hMainsBeside") for st in r["steps"] if st["L"].get("hMains")}
    assert beside.get(32.2) == [3] and beside.get(80.6) == [3], beside
    assert all(v for v in beside.values()), beside             # with no floor block every one left out is seen beside
    assert not any(c["text"].startswith("Hum was read") for c in r["checks"]), r["checks"]
    seen = [c["text"] for c in r["checks"] if c["text"].startswith("Hum was seen on the mains' multiples beside")]
    assert len(seen) == 1 and "H3 at 32.2 Hz and 80.6 Hz" in seen[0] and "Noise-floor trace On" in seen[0], seen
    on = _flat_sweep([(150.0, 2e-4)], "On", mains=50)            # with the floor, hum read on the multiple itself
    assert not any(st["L"].get("hMainsBeside") for st in on["steps"])
    assert any(c["text"].startswith("Hum was read where") for c in on["checks"]), on["checks"]


def test_hum_the_floor_reads_under_a_counted_harmonic_says_how_much_it_can_move_it():
    """sweeps-f06-b18-2: hum 100 uV at 100 Hz, 50 Hz mains, floor On. The 49.8 Hz step's H2 (99.6 Hz) read -54.3 dBc
    for the device's -53.0: hum in the harmonic's own bins adds by phase, so hum 17 dB under moves it by up to 1.3 dB,
    not the 0.4 dB a power sum gives. It is counted with nothing said. It stays counted, and the step names it with
    the most the hum can have moved it, no less than it did move it."""
    r = _flat_sweep([(100.0, 1e-4)], "On", mains=50)
    st = next(st for st in r["steps"] if abs(st["f"] - 49.8) < 0.1)
    x = st["L"]
    assert not x.get("hMains") and x.get("hMainsMoved") == [2], x
    h2 = dict(x["hAll"])[2]
    assert abs(h2 + 53.02) > 1.0 and x["hMainsMovedDb"] >= abs(h2 + 53.02), (h2, x["hMainsMovedDb"])
    moved = [c["text"] for c in r["checks"] if c["text"].startswith("The noise-floor trace read hum under")]
    assert len(moved) == 1 and "H2 at 49.8 Hz" in moved[0] and f"by up to {x['hMainsMovedDb']:.3g} dB" in moved[0], moved
    assert E.hum_moves_db(10.0) == pytest.approx(3.30, abs=0.01) and E.hum_moves_db(25.0) < 0.52


def test_a_clean_tone_through_flat_top_reads_no_hum_at_its_side():
    """tones2-11: Flat top at 16384 or 32768 points, 60 Hz mains, a clean bin-centred 1 kHz tone: 'mains x 17' (1020 Hz)
    or 'x 16' (960 Hz) was found in one run in four or five, the tone's own lobe edge, and THD+N was 'nearly all hum (a
    buzz)'. A multiple beside the tone is searched only where its lobe stays clear of the tone's, and read only where it
    peaks there: no line beside the tone, no hum share worth a word, in any seed."""
    import math
    import numpy as np
    from qa403 import signals
    fs = 48000
    for fft in (16384, 32768):
        f0 = signals.bin_centred(1000.0, fs, fft)
        s = ST.validate_patch(ST.validate_patch(ST.defaults(), {"thd": {"fft": fft, "win": "Flat top", "xtalk": "Off"}}), {"noise": {"mains": 60}})
        t = np.arange(fft) / fs
        for seed in range(60):
            rng = np.random.default_rng(300 + seed)
            arr = {}
            for c in "LR":
                x = 0.5 * math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3) + rng.normal(0.0, 10 ** (-116.7 / 20) * math.sqrt(24000 / 19980.0), fft)
                arr[c] = x.reshape(1, fft).astype(np.float32)
            meta = {"tone": True, "f": f0, "dbv": 20 * math.log10(0.5), "channels": "LR", "fft": fft, "avg": 1, "out_wiring": "balanced",
                    "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
                    "output_range": 8, "overloaded": False, "block_starts": [0]}
            r = E.analyse_thd(E.Raw("thd", fs, arr, meta), s)
            for c in "LR":
                md = r["channels"][c]["made"]
                # the gate lets noise alone through about once in 2000 spectra (HUM_FALSE), far from the tone and
                # tiny; nothing beside the tone, and never a share worth a word
                assert (md["share"]["hum"] or 0) <= 0.005, (fft, seed, c, md["humLines"])
                assert not [l for l in md["humLines"] if abs(l["hz"] - f0 * round(l["hz"] / f0)) < 100.0], (fft, seed, c, md["humLines"])


def test_hum_lines_clear_of_a_low_tone_are_read_as_hum():
    """tones-03-b14-1: a 50 Hz tone through Hann at 32768 points, hum at 60, 120 and 180 Hz at -60, -66 and -70 dBV, the
    noise 58 dB under it. The 60 Hz line stands 6.8 bins from the tone, clear of Hann's 2-bin lobe, but every multiple
    within the search and two lobes of the tone was left out and its power read as noise ('70 % noise', 'twice the
    mains'). Likewise 120 and 180 Hz beside a 100 or 200 Hz tone at 16384 points, and 120 Hz beside 100 and 150 Hz
    through Blackman-Harris (the tone's mask left too few bins to read it). A line on the tone's own lobe is still left
    out, and an off-bin tone's skirt is never read as hum."""
    import math
    import numpy as np
    from qa403 import signals
    fs = 48000

    def made(f0, fft, win, hum, seed=3):
        t = np.arange(fft) / fs
        rng = np.random.default_rng(seed)
        arr = {}
        for c in "LR":
            x = 0.5 * math.sqrt(2) * np.sin(2 * np.pi * f0 * t + 0.3) + rng.normal(0.0, 10 ** (-116.7 / 20) * math.sqrt(24000 / 19980.0), fft)
            for f, dbv in hum:
                x = x + 10 ** (dbv / 20) * math.sqrt(2) * np.sin(2 * np.pi * f * t + 0.9)
            arr[c] = x.reshape(1, fft).astype(np.float32)
        meta = {"tone": True, "f": f0, "dbv": 20 * math.log10(0.5), "channels": "LR", "fft": fft, "avg": 1, "out_wiring": "balanced",
                "in_wiring": "balanced", "exact": False, "drive": None, "load_ohms": 0.0, "ext_db": [0.0, 0.0], "input_range": 6,
                "output_range": 8, "overloaded": False, "block_starts": [0]}
        s = ST.validate_patch(ST.validate_patch(ST.defaults(), {"thd": {"fft": fft, "win": win, "xtalk": "Off", "freq": f0}}), {"noise": {"mains": 60}})
        return E.analyse_thd(E.Raw("thd", fs, arr, meta), s)["channels"]["L"]["made"]

    hum = [(59.97, -60.0), (119.94, -66.0), (179.91, -70.0)]
    for f0, fft, win in ((50.0, 32768, "Hann"), (100.0, 16384, "Hann"), (200.0, 16384, "Hann"), (100.0, 32768, "Flat top"),
                         (100.0, 32768, "Blackman-Harris"), (200.0, 32768, "Flat top")):
        md = made(signals.bin_centred(f0, fs, fft), fft, win, hum)
        assert md["share"]["hum"] >= 0.99, (f0, fft, win, md["share"], md["humLines"])
        assert [(l["n"], round(l["dbv"], 1)) for l in md["humLines"]] == [(1, -60.0), (2, -66.0), (3, -70.0)], (f0, fft, win, md["humLines"])
        assert md["humKind"]["name"] == "the mains frequency itself"
    # 60 Hz on a 50 Hz tone's lobe through Blackman-Harris (4-bin lobe, 6.8 bins apart) can't be read, and it is most
    # of the residual: hum and noise are given together, not the other two lines as 'hum' and the 60 Hz line as noise
    md = made(signals.bin_centred(50.0, fs, 32768), 32768, "Blackman-Harris", hum)
    assert md["humCoarse"] and md["share"]["hum"] is None and md["share"]["humNoise"] > 0.99 and not md["humLines"], md
    # ... and with no hum there, the lines that can be read still are (the unread multiple holds none of the residual)
    md = made(signals.bin_centred(50.0, fs, 32768), 32768, "Blackman-Harris", hum[1:])
    assert not md["humCoarse"] and [l["n"] for l in md["humLines"]] == [2, 3] and md["share"]["hum"] >= 0.99, md
    # a tone between the bins beside the mains (47.9 Hz, Hann, 16384 points): the 60 Hz line is on its lobe, and the ring
    # beside the 120 Hz line is its skirt: 'hum <1 %, 95 % noise' was said of a residual nearly all hum
    md = made(47.9, 16384, "Hann", [(59.97, -50.0), (119.94, -56.0), (179.91, -60.0)])
    assert md["humCoarse"] and md["share"]["humNoise"] > 0.9, md
    # a tone between the bins, 8.5 bins from two multiples (250 Hz, Hann, 8192 points): its skirt there is no hum line
    # ('mains x 5' at 300 Hz was listed 9 dB over the true 60 Hz line)
    md = made(250.0, 8192, "Hann", hum)
    assert not md["humCoarse"] and not {4, 5} & {l["n"] for l in md["humLines"]} and md["share"]["hum"] > 0.9, md
    # tones between the bins, no hum: their skirts are not read as hum lines beside them
    for f0 in (49.3, 50.7, 101.1, 203.7):
        for win in ("Hann", "Flat top", "Blackman-Harris"):
            for fft in (16384, 32768):
                md = made(f0, fft, win, [], seed=5)
                assert md is None or not md["humLines"], (f0, win, fft, md["humLines"])
