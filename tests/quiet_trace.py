"""What the analyzer is given to play, acquisition by acquisition (a hash of each played buffer, its length, and the
sample rate, input range and output range it played on; a stream's first eight chunks), for the proof that with the
quiet first reading off the four pages play exactly what 0.44.0 played. tests/fixtures/quiet_first_main.json holds what
0.44.0's own code played (tests/fixtures/make_quiet_first_main.py, run on that version's tree)."""
import hashlib

from qa403 import QA403
from qa403 import protocol as P
from qa403.dut import Jig
from qa403.fake import FakeAnalyzer

from app import engine as E
from app import settings as ST

JIG = {"session": {"dut": "jig", "device": "R", "rs": 1000}}
SCENES = {
    "gen sine auto": ("gen", {"duration": 1.0, "fft": 8192, "level": -10.0}, {}),
    "gen noise 12": ("gen", {"duration": 1.0, "fft": 16384, "level": -6.0, "signal": "Pink noise", "range": 12}, {}),
    "gen square left": ("gen", {"duration": 1.0, "fft": 8192, "level": -3.0, "signal": "Square"}, {"chan": "Left"}),
    "gen am right": ("gen", {"duration": 1.0, "fft": 32768, "level": -12.0, "signal": "AM", "modHz": 7.0}, {"chan": "Right"}),
    "trend time auto": ("trend", {"duration": 2.0, "every": 0, "fft": 8192, "level": -10.0}, {}),
    "trend time 18": ("trend", {"duration": 2.0, "every": 1, "fft": 8192, "level": -20.0, "range": 18}, {}),
    "trend listen": ("trend", {"duration": 2.0, "every": 0, "fft": 8192, "signal": "Listen"}, {}),
    "trend by hand": ("trend", {"by": "By hand", "what": "Volume", "fft": 32768, "level": -10.0}, {}),
    "wf own auto": ("wf", {"source": "The analyzer", "duration": 7.0, "level": -10.0}, {}),
    "wf own swing 24": ("wf", {"source": "The analyzer", "duration": 7.0, "level": -5.0, "depth": 0.5, "range": 24}, {}),
    "wf outside": ("wf", {"source": "Outside source", "duration": 7.0}, {}),
    "imp auto": ("imp", {"len": 65536, "level": -6.0}, {"patch": JIG, "chan": "Left"}),
    "imp 6": ("imp", {"len": 65536, "level": -20.0, "range": 6}, {"patch": JIG, "chan": "Left"}),
}


def traced(fake) -> list:
    """Every acquisition `fake` is given from here on, as it is given."""
    events = []
    regs = lambda: [fake.registers.get(P.REG_SAMPLE_RATE), fake.registers.get(P.REG_INPUT_RANGE),     # noqa: E731
                    fake.registers.get(P.REG_OUTPUT_RANGE)]
    block, opened = fake._stream, fake.open_stream

    def _stream(out):
        events.append(["block", hashlib.sha1(out).hexdigest()[:16], len(out)] + regs())
        return block(out)

    def open_stream(depth):
        st = opened(depth)
        ev = ["stream", None, 0] + regs()
        events.append(ev)
        h, put = hashlib.sha1(), st.put

        def first(chunk):
            if ev[2] < 8:
                h.update(chunk)
                ev[1], ev[2] = h.hexdigest()[:16], ev[2] + 1
            return put(chunk)
        st.put = first
        return st
    fake._stream, fake.open_stream = _stream, open_stream
    return events


def play_scene(name: str) -> dict:
    meas, g, kw = SCENES[name]
    kw = dict(kw)
    patch, chan = kw.pop("patch", {}), kw.pop("chan", "Both")
    fake = FakeAnalyzer(wiring={"IN L": "OUT L", "IN R": "OUT R"}, jig=Jig(1000.0, r=1000.0) if meas == "imp" else None)
    qa = QA403(fake, relock_s=0)
    qa.connect()
    p = {"path": {"chan": chan, "mode": "Unbalanced"}, meas: g}
    for k, v in patch.items():
        p[k] = dict(p.get(k) or {}, **v)
    s = ST.validate_patch(ST.defaults(), p)
    E.set_bench(qa, s)
    qa.arm(E.arm_dbv(meas, s), output="unbalanced", channels={"Left": "L", "Right": "R"}.get(chan, "LR"))
    events = traced(fake)
    ans = iter(["1", "2", "3", ""])
    try:
        E.ACQUIRE[meas](E.Ctx(qa, s, pause=lambda text, info: next(ans)))
        result = "done"
    except Exception as e:                               # noqa: BLE001  (what ended it is part of the trace)
        result = type(e).__name__ + ": " + str(e)
    return {"result": result, "played": events}
