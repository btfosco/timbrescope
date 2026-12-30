"""The truth about a feedback loop, worked out from its poles and zeros and never from the program: whether it oscillates,
from the roots of 1 + T (a loop with a delay: from how often T goes round -1 between 1 mHz and 10 MHz), and its margins,
from the formula of its phase, followed from 0 Hz term by term (no unwrapping). test_loop_oracle.py holds
engine.loop_margins to it.

What a sweep can't show is sorted out here, not by the program: a side of the band is `seen` where every crossover and
every pass of an odd half turn over 0 dB on that side lies in the sweep, and the loop is `whole` where both are and its
true phase at the sweep's largest gain is within half a turn of 0, or is further round by a delay whose own slope the
sweep shows (`shown`: the delay alone turns the phase there by more than half a turn)."""
import math

import numpy as np

DEG = 180.0 / math.pi


class Loop:
    """T(jf) = gain x (jf)^dc x prod(1 + jf/z) x (1 - jf/rhp) x exp(-2 pi j f delay) / ((jf)^integ x prod(1 + jf/p) x pair)."""

    def __init__(self, gain, poles=(), zeros=(), pair=None, rhp=None, integ=0, dc=0, delay=0.0):
        self.gain, self.poles, self.zeros, self.pair, self.rhp = float(gain), list(poles), list(zeros), pair, rhp
        self.integ, self.dc, self.delay = int(integ), int(dc), float(delay)

    def __repr__(self):
        return "Loop(" + ", ".join(f"{k}={v!r}" for k, v in vars(self).items()) + ")"

    def db(self, f):
        f = np.asarray(f, dtype=float)
        a = np.log10(abs(self.gain)) + (self.dc - self.integ) * np.log10(f)
        for z in self.zeros + ([self.rhp] if self.rhp else []):
            a = a + 0.5 * np.log10(1 + (f / z) ** 2)
        for p in self.poles:
            a = a - 0.5 * np.log10(1 + (f / p) ** 2)
        if self.pair:
            f0, zeta = self.pair
            x = f / f0
            a = a - 0.5 * np.log10((1 - x ** 2) ** 2 + (2 * zeta * x) ** 2)
        return 20 * a

    def phase(self, f):
        """Degrees, followed from 0 Hz: each term's own."""
        f = np.asarray(f, dtype=float)
        a = 90.0 * (self.dc - self.integ) - 360.0 * f * self.delay
        for z in self.zeros:
            a = a + DEG * np.arctan(f / z)
        if self.rhp:
            a = a - DEG * np.arctan(f / self.rhp)
        for p in self.poles:
            a = a - DEG * np.arctan(f / p)
        if self.pair:
            f0, zeta = self.pair
            a = a - DEG * np.arctan2(2 * zeta * f / f0, 1 - (f / f0) ** 2)
        return a + (180.0 if self.gain < 0 else 0.0)

    def polynomials(self, unit):
        """T's numerator and denominator in s / (2 pi unit), highest power first."""
        num, den = np.array([self.gain * unit ** (self.dc - self.integ)]), np.array([1.0])
        for z in self.zeros:
            num = np.polymul(num, [unit / z, 1.0])
        if self.rhp:
            num = np.polymul(num, [-unit / self.rhp, 1.0])
        num = np.concatenate([num, np.zeros(self.dc)])
        for p in self.poles:
            den = np.polymul(den, [unit / p, 1.0])
        if self.pair:
            f0, zeta = self.pair
            den = np.polymul(den, [(unit / f0) ** 2, 2 * zeta * unit / f0, 1.0])
        return num, np.concatenate([den, np.zeros(self.integ)])

    def stable_by_roots(self, scale=1.0):
        """Whether the closed loop's poles, the roots of 1 + scale x T, all lie in the left half plane."""
        corners = self.poles + self.zeros + ([self.pair[0]] * 2 if self.pair else []) + ([self.rhp] if self.rhp else [])
        num, den = self.polynomials(math.exp(float(np.mean(np.log(corners)))) if corners else 1.0)
        r = np.roots(np.polyadd(den, scale * num))
        return bool(np.all(r.real < 0))


def _between(fn, a, b, goal):
    """Where fn passes `goal` between a and b (Hz), by halving in log frequency."""
    a, b = math.log(a), math.log(b)
    up = fn(math.exp(b)) >= goal
    for _ in range(50):
        m = (a + b) / 2
        if (fn(math.exp(m)) >= goal) == up:
            b = m
        else:
            a = m
    return math.exp((a + b) / 2)


def events(loop, inner=None, deepest=-60.0):
    """(From 1 mHz to 10 MHz with a delay, which turns the phase without end, and from 1 uHz to 1 THz without.) Every 0 dB crossing ("cross", Hz, degrees) and every pass of an odd half turn ("pass", Hz, dB, which, +1 upward in
    frequency) with the gain over `deepest`, or at any gain within `inner`, in order of frequency."""
    f = np.geomspace(1e-3, 1e7, 6001) if loop.delay else np.geomspace(1e-6, 1e12, 9001)
    if loop.delay and loop.db(1e7) >= 0:
        raise ValueError(f"over 0 dB at 10 MHz with a delay: no count of its turns ends ({loop})")
    if inner:
        f = np.unique(np.concatenate([f, np.geomspace(inner[0], inner[1], 6001)]))
    if loop.pair:
        f = np.unique(np.concatenate([f, loop.pair[0] * np.geomspace(0.5, 2, 1501)]))
    g, p = loop.db(f), loop.phase(f)
    out = [("cross", x, float(loop.phase(x))) for i in np.flatnonzero((g[:-1] >= 0) != (g[1:] >= 0))
           for x in [_between(lambda v: float(loop.db(v)), f[i], f[i + 1], 0.0)]]
    t = np.floor((p + 180.0) / 360.0)
    here = (f[1:] >= inner[0]) & (f[:-1] <= inner[1]) if inner else np.zeros(len(f) - 1, dtype=bool)
    for i in np.flatnonzero((t[:-1] != t[1:]) & (here | (np.maximum(g[:-1], g[1:]) > deepest))):
        a, b = int(t[i]), int(t[i + 1])
        for n in range(min(a, b) + 1, max(a, b) + 1):
            x = _between(lambda v: float(loop.phase(v)), f[i], f[i + 1], 360.0 * n - 180.0)
            out.append(("pass", x, float(loop.db(x)), 360.0 * n - 180.0, 1 if b > a else -1))
    return sorted(out, key=lambda e: e[1])


def round_minus_one(ev, scale_db=0.0):
    """How often T, its gain scale_db up, goes round -1: the passes over 0 dB, upward less downward. 0: stable."""
    return sum(e[4] for e in ev if e[0] == "pass" and e[2] + scale_db >= 0)


def near(p):
    """The distance from phase p to the nearest odd half turn."""
    return abs(p % 360.0 - 180.0)


def _own_turn(loop, ev, fa):
    """The frequency at or under fa, in the stretch over 0 dB that holds it, where the phase was last in the turn nearest to
    its own: within half a turn of 0, or as near as that stretch comes to it (turns made under 0 dB before it do no harm)."""
    under = [e[1] for e in ev if e[0] == "cross" and e[1] < fa]
    x = np.geomspace(max(under) if under else 1e-3, fa, 8001)
    t = np.abs(np.floor((loop.phase(x) + 180.0) / 360.0))
    return float(x[np.flatnonzero(t == t.min())[-1]])


def truth(loop, f):
    """What engine.loop_margins should find in a sweep of the points f: {stable, whole, turned, shown, anchorHz, hf, lf}, a
    side {seen, crossings, pm, pmHz, least, gm, gmHz, fall, fallHz, oscillates}. `least`: the smallest phase margin that
    any point of the sweep gives which the gain passes within CHATTER_DB of 0 dB without a clean crossover (it touches 0 dB,
    goes back and forth over it, or the sweep ends there); pm where there is none."""
    lo, hi = float(f[0]), float(f[-1])
    ev = events(loop, inner=(lo, hi))
    n = round_minus_one(ev)
    stable = n == 0
    if not loop.delay:
        by_roots = loop.stable_by_roots()
        least = min([abs(e[2]) for e in ev if e[0] == "pass"] + [99.0])
        if by_roots != stable and least > 1e-3:
            raise AssertionError(f"the roots of 1 + T and its turns round -1 disagree: {loop} {by_roots} {n}")
        stable = by_roots
    top = int(np.argmax(loop.db(f)))
    fa, pa, over = float(f[top]), float(loop.phase(f[top])), float(loop.db(f[top])) >= 0
    turned, shown = abs(pa) >= 180.0, 360.0 * loop.delay * fa > 180.0
    out = {"stable": stable, "round": n, "over": over, "anchorHz": fa, "anchorDeg": pa, "turned": turned, "shown": shown}
    # counted from where the loop is in its own turn: a pass the delay made on the way to the largest gain counts too
    start = _own_turn(loop, ev, fa) if over and turned and shown else fa
    ps = float(loop.phase(start))
    turn = lambda p: math.floor((p + 180.0) / 360.0)      # noqa: E731
    fine = np.unique(np.concatenate([np.geomspace(lo, hi, 20001), f]))
    g = loop.db(fine)
    for k, step in (("hf", 1), ("lf", -1)):
        mine = [e for e in ev if (e[1] - start) * step > 0][::step]
        inside = [e for e in mine if lo <= e[1] <= hi]
        beyond = [e for e in mine if e not in inside and not (shown and start < e[1] < lo)]
        s = {"seen": not any(e[0] == "cross" or e[2] >= 0 for e in beyond)}

        def passed_by(hz):
            """The half turns passed outward from the start to hz: (under 0 dB, over it)."""
            got = [e for e in mine if e[0] == "pass" and (hz - e[1]) * step > 0]
            return tuple(sum(e[4] * step for e in got if (e[2] >= 0) == up) for up in (False, True))
        passed = sum(e[4] * step for e in inside if e[0] == "pass" and e[2] >= 0) if not shown else \
            sum(e[4] * step for e in mine if e[0] == "pass" and e[2] >= 0)
        # unstable by this side: its passes over 0 dB don't cancel, and they are what the count is made of
        s["oscillates"] = not stable and passed * step < 0

        def margin(hz):
            p, (u, w) = float(loop.phase(hz)), passed_by(hz)
            return 180.0 - abs(p - 360.0 * (u + turn(ps))) if s["oscillates"] and w else near(p)
        pms = [(margin(e[1]), e[1]) for e in inside if e[0] == "cross"]
        s["crossings"] = len(pms)
        s["pm"], s["pmHz"] = min(pms) if pms else (None, None)
        s["least"] = s["pm"]
        on = (np.abs(g) <= CHATTER_DB) & ((fine - start) * step >= 0)
        edges = np.flatnonzero(np.diff(np.concatenate([[0], on.astype(int), [0]])))
        for a, b in zip(edges[::2], edges[1::2] - 1):
            clean = sum(1 for _, hz in pms if fine[a] <= hz <= fine[b]) == 1 and a > 0 and b < len(fine) - 1
            if pms and not clean:
                s["least"] = min([s["least"]] + [margin(x) for x in fine[a:b + 1:max(1, (b - a) // 200)]] + [margin(fine[b])])
        rise = [(-e[2], e[1]) for e in inside if e[0] == "pass" and e[2] < 0]
        s["gm"], s["gmHz"] = min(rise) if rise and not s["oscillates"] else (None, None)
        s["fall"] = s["fallHz"] = None
        overs = sorted((e[2], e[1], e[4] * step) for e in mine if e[0] == "pass" and e[2] >= 0)
        left = passed
        for db, hz, way in overs:
            left -= way
            if not s["oscillates"] or left == 0:           # the least fall that stops it, or that starts it
                s["fall"], s["fallHz"] = db, hz
                break
        out[k] = s
    out["whole"] = over and (not turned or shown) and out["hf"]["seen"] and out["lf"]["seen"]
    return out


KINDS = ("plain", "rhp below", "rhp inside", "rhp above", "delay")


def random_loop(rng, kind="plain", delay=None):
    """(loop, first Hz, last Hz) with corners from 1 Hz to 300 kHz, and a sweep whose ends lie anywhere among them."""
    log = lambda a, b: float(np.exp(rng.uniform(math.log(a), math.log(b))))      # noqa: E731
    if kind == "delay":                                    # a band-pass whose delay turns the phase round at its peak
        f0 = log(200, 10000)
        dc = int(rng.integers(1, 3))
        loop = Loop(1.0, [f0 * log(0.3, 3) for _ in range(2 * dc)], dc=dc, delay=float(rng.uniform(0.2, 3.0)) / f0)
        lo, hi = f0 / log(1.5, 50), f0 * log(1.5, 50)
        loop.gain = 10 ** ((rng.uniform(0.3, 30) - float(np.max(loop.db(np.geomspace(lo, hi, 400))))) / 20)
        return loop, lo, hi
    lo, hi = log(5, 200), log(5000, 90000)
    poles = [log(1, 3e5) for _ in range(int(rng.integers(1, 5)))]
    pair = (log(20, 1e5), log(0.05, 1.0)) if rng.random() < 0.35 else None
    integ = int(rng.random() < 0.25)
    dc = int(rng.integers(1, 3)) if not integ and rng.random() < 0.3 else 0      # (coupling capacitors)
    order = len(poles) + integ + (2 if pair else 0)
    room = order - 1 - dc - (kind != "plain")
    while room < 0:
        poles.append(log(1, 3e5))
        room += 1
    zeros = [log(1, 3e5) for _ in range(min(int(rng.integers(0, 3)), room))]
    rhp = {"plain": None, "rhp below": log(lo / 50, lo), "rhp inside": log(lo, hi), "rhp above": log(hi, hi * 30)}[kind]
    tau = log(1e-6, 5e-4) if (rng.random() < 0.3 if delay is None else delay) else 0.0
    loop = Loop(1.0, poles, zeros, pair, rhp, integ, dc, tau)
    loop.gain = 10 ** ((rng.uniform(-5, 70) - float(np.max(loop.db(np.geomspace(lo, hi, 400))))) / 20)
    if loop.delay and loop.db(1e7) >= 0:
        loop.delay = 0.0
    return loop, lo, hi


def sweep(lo, hi, per_octave):
    return np.geomspace(lo, hi, max(12, int(round(per_octave * math.log2(hi / lo))) + 1))


PM_TOL, GM_TOL, GM_FAR_DB, GM_FAR_TOL = 0.5, 0.15, 55.0, 1.0       # (a gain margin over 55 dB: held to 1 dB)
CHATTER_DB = 0.1             # the gain this near 0 dB without a clean crossover: any phase margin there may set the smallest
CAUSES = ("unresolved", "pmUnresolved", "wrongWay", "positiveFeedback", "turnUnclear", "delayTurnsMs")    # a side that gives no margins and says why


def _close(t):
    """Whether this side's own margin is nearer to -1 than any figure is good to, so that its sign may read either way."""
    return any(v is not None and abs(v) < tol for v, tol in ((t["pm"], PM_TOL), (t["least"], PM_TOL), (t["fall"], GM_TOL), (t["gm"], GM_TOL)))


def hold(tr, lm):
    """What engine.loop_margins gives (`lm`) against the truth: (contradictions, dashes, checked figures). A dash on a side
    whose crossover lies in the sweep is counted, never a contradiction. A side is let go only where its own margin is about 0."""
    bad, dashes, checked = [], 0, 0
    sides = [(k, tr[k], lm[k]) for k in ("hf", "lf")]
    negative = [k for k, _, s in sides if (s.get("pm") is not None and s["pm"] < 0) or (s.get("gm") is not None and s["gm"] < 0)]
    why = lambda s: any(s.get(c) for c in CAUSES)          # noqa: E731
    dash = [k for k, t, s in sides if t["crossings"] and s.get("pm") is None]
    if tr["whole"]:
        dashes = len(dash)
        bad += [f"(iv) the crossover on {k} is missing with no cause" for k, _, s in sides if k in dash and not why(s)
                and s.get("pmAtMost") is None]
        if not tr["stable"] and not negative and not any(t["oscillates"] and (_close(t) or why(s)) for _, t, s in sides):
            bad.append("(i) oscillates, and nothing says so")
        if tr["stable"] and any(not _close(tr[k]) for k in negative):
            bad.append(f"(ii) stable, and a margin is negative on {negative}")
    if tr["over"] and (not tr["turned"] or tr["shown"]):
        for k, t, s in sides:
            if not t["seen"] or _close(t):
                continue
            if s.get("pmAtMost") is not None and t["pm"] is not None and t["least"] > s["pmAtMost"] + PM_TOL:
                bad.append(f"(iii) {k} pm {t['least']} is not {s['pmAtMost']} or less")
            for name, least, was, got, tol in (
                    ("pm", t["least"], t["pm"], s.get("pm"), PM_TOL),
                    *((n, w, w, s.get(n), GM_FAR_TOL if s.get(n) is not None and s[n] > GM_FAR_DB else GM_TOL) for n, w in
                      (("gm", -t["fall"] if t["oscillates"] and t["fall"] is not None else t["gm"]),
                       ("gmFall", None if t["oscillates"] else t["fall"])))):
                if got is None:
                    continue
                checked += 1
                if tr["shown"] and not tr["lf"]["seen"] and got < 0 and was is not None and was < 0 and name == "pm":
                    got += 360.0 * round((was - got) / 360.0)      # (negative, by whole turns made where nothing was swept)
                if was is None or not least - tol <= got <= was + tol:
                    bad.append(f"(iii) {k} {name} {got} for {was}")
    return bad, dashes, checked
