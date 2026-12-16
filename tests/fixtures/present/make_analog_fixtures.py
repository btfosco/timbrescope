"""Makes the fixtures of the four pages only the analyzer's generator plays (Frequency response, Output & input impedance,
Impedance, CMRR) beside this file, in analog/, on the simulated analyzer, from the program as it stands (run from the
repository's root: `python tests/fixtures/present/make_analog_fixtures.py <tmp>`). Each is a run record as a project
keeps it (its settings, results and verdict), compressed (analog/<label>.json.gz), the response's impulse, waterfall,
burst, harmonics and loop graphs left out (the page's figures, tables and words are what these fixtures test). Nothing
plays a sound: the analyzer is simulated.

The runs, on the demo's simulated devices: a push-pull amplifier into 8 ohms (Frequency response by log sweep at
-20 dBV, stepped, by noise, against the right input, with the input clipped at 0 dBV on the +6 dBV range, with a limit of
0.1 dB on, one channel; output impedance 8 then 4 ohms, one channel, into a simulated loudspeaker; CMRR from a balanced
source and by IEC's 10-ohm imbalance, one channel), a line stage (output impedance with no load named first, then 600
ohms; its input's impedance through 10 kohms), a loopback (CMRR at -10, -50 and -70 dBV: the lower two near the floor),
the feedback loop (loop gain, the right input as the reference) and the loudspeaker driver on the jig. And for each page a record of the clean run with an empty result ({}), as a record can
be kept (<page>_empty).

The fixtures beside this file were made by version 0.14.0, from its tag, before 0.15.0 drew these pages from their
run's presentation. analog/imp.json.gz and analog/imp_mass.json.gz (the second with 10 g on the cone and Sd typed) hold
a loudspeaker driver's parameters as that version kept them: since 0.33.0 they are kept runs that read without them."""
import gzip
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent / "analog"
sys.path.insert(0, str(ROOT))

from app.controller import Controller  # noqa: E402
from app.store import Store  # noqa: E402


def wait(c, jid, states):
    while True:
        j = c.job_info(jid)
        if j["state"] in states:
            return j
        time.sleep(0.05)


def through(c, job):
    while True:
        j = wait(c, job["id"], ("waiting", "done", "failed", "cancelled"))
        if j["state"] != "waiting":
            return j
        p = j.get("prompt") or {}
        kw = {"choice": "skip"} if p.get("needs") == "choice" else {}
        c.continue_job(job["id"], by="fixture maker", prompt=p.get("n"), **kw)
        wait(c, job["id"], ("running", "done", "failed", "cancelled"))


def confirm(c):
    c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="fixture maker")


def run(c, m, made, label, proj):
    t0 = time.time()
    confirm(c)
    try:
        j = through(c, c.run(m))
    except Exception as e:                            # noqa: BLE001
        print(f"  {label}: refused {e}", flush=True)
        made.setdefault("_notKept", []).append([label, m, str(e)])
        return
    r = c.results(m)
    res = r.get("results") or {}
    print(f"  {label}: {m} {j['state']} {c.current.get(m)} {time.time() - t0:.0f} s {j.get('error') or ''} | {res.get('summary')}", flush=True)
    if j["state"] == "done":
        made[label] = [m, c.current[m], proj]
    else:
        made.setdefault("_notKept", []).append([label, m, j["state"], j.get("error")])


def device(c, name, proj, extra=None):
    c.disconnect()
    c.new_project(proj, {"dut": "device"})
    c.patch_settings({"analyzer": {"demoDevice": name}})
    if extra:
        c.patch_settings(extra)
    c.connect()
    confirm(c)


def analogue(out: Path, name: str) -> dict:
    home = out / name
    made: dict = {}
    c = Controller(Store(home / "d", config_dir=home / "c"), demo=True, fake_realtime=False)
    try:
        c.patch_settings({"analyzer": {"settle": 0.1}})
        P = "Power amplifier"
        device(c, "Push-pull amp", P)
        c.patch_settings({"fr": {"level": -20.0, "range": "Auto"}})
        run(c, "fr", made, "fr", P)
        c.patch_settings({"fr": {"method": "Stepped", "ppo": "ISO3"}})
        run(c, "fr", made, "fr_stepped", P)
        c.patch_settings({"fr": {"method": "Noise"}})
        run(c, "fr", made, "fr_noise", P)
        c.patch_settings({"fr": {"method": "Chirp", "ref": "Right input"}})
        run(c, "fr", made, "fr_ref", P)
        c.patch_settings({"fr": {"ref": "Generator", "level": 0.0, "range": 6}})
        run(c, "fr", made, "fr_clipped", P)
        c.patch_settings({"fr": {"level": -20.0, "range": "Auto"}, "limits": {"on": True, "fr": 0.1}})
        run(c, "fr", made, "fr_limit", P)
        c.patch_settings({"limits": {"on": False}, "path": {"chan": "Left"}})
        run(c, "fr", made, "fr_one", P)
        run(c, "zout", made, "zout_one", P)
        run(c, "cmrr", made, "cmrr_one", P)
        c.patch_settings({"path": {"chan": "Both"}})
        run(c, "zout", made, "zout", P)
        c.patch_settings({"zout": {"spk": "Simulated 8 Ω", "show": "Into a loudspeaker"}})
        run(c, "zout", made, "zout_spk", P)
        c.patch_settings({"zout": {"spk": "Off", "show": "Impedance"}})
        run(c, "cmrr", made, "cmrr", P)
        c.patch_settings({"cmrr": {"method": "IEC 60268-3, 10 Ω imbalance"}})
        run(c, "cmrr", made, "cmrr_iec", P)
        c.patch_settings({"cmrr": {"method": "Balanced source"}})
        L = "Line stage"
        device(c, "Line stage", L)
        c.patch_settings({"zout": {"load2": 600.0, "openOk": True}})
        run(c, "zout", made, "zout_noload", L)
        c.patch_settings({"zout": {"side": "Input", "rs": 10000.0}})
        run(c, "zout", made, "zout_input", L)
        c.patch_settings({"zout": {"side": "Output", "load2": 4.0, "openOk": False}})
        B = "Loopback"
        c.disconnect()
        c.new_project(B, {"dut": "none"})
        c.patch_settings({"analyzer": {"demoDevice": "Loopback"}})
        c.connect()
        run(c, "cmrr", made, "cmrr_loop", B)
        c.patch_settings({"cmrr": {"level": -50.0}})
        run(c, "cmrr", made, "cmrr_low", B)
        c.patch_settings({"cmrr": {"level": -70.0}})
        run(c, "cmrr", made, "cmrr_lower", B)
        c.patch_settings({"cmrr": {"level": -10.0}})
        F = "Feedback loop"
        device(c, "Feedback loop", F)
        c.patch_settings({"fr": {"loop": "On", "ref": "Right input", "level": -20.0}})
        run(c, "fr", made, "fr_loop", F)
        c.patch_settings({"fr": {"loop": "Off", "ref": "Generator"}})
        D = "Woofer"
        device(c, "Loudspeaker driver", D)
        run(c, "imp", made, "imp", D)
        return made
    finally:
        c.shutdown()


def main():
    out = Path(sys.argv[1])
    made = analogue(out, "an")
    HERE.mkdir(exist_ok=True)
    for label, (m, rid, proj) in made.items():
        if label.startswith("_"):
            continue
        p = next(x for x in (out / "an" / "d").iterdir() if proj in x.name)
        r = json.loads((p / "runs" / f"{rid}.json").read_text(encoding="utf-8"))
        g = (r.get("results") or {}).get("graph")
        if isinstance(g, dict):
            for k in ("ir", "csd", "burst", "harm", "plane", "loop"):
                g.pop(k, None)
        keep = {k: r.get(k) for k in ("id", "meas", "created", "appVersion", "results", "verdict", "settings")}
        with gzip.open(HERE / f"{label}.json.gz", "wt", encoding="utf-8") as fh:
            json.dump(keep, fh)
        if label in ("fr", "zout", "cmrr", "imp"):
            with gzip.open(HERE / f"{label}_empty.json.gz", "wt", encoding="utf-8") as fh:
                json.dump(dict(keep, results={}), fh)
    print(len(made), "runs")


if __name__ == "__main__":
    main()
