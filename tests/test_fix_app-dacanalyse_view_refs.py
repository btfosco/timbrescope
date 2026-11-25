"""One view holds one quantity against one other, each against its own reference [AES17 6.3.4; design errata E1; design
10.2 X15, X25].

- X25's compression (the full-scale tone against the -20 dBFS one, less their difference as sent) and its THD+N in the
  wide band (the residual against the total through that band) are both in dB but not against the same thing: they
  are views of their own, and so are the images X25 marks (the residual against the total) beside the images of
  AES17 6.6.7 (against the 997 Hz reference).
- A series moved to a view of its own names that view, as the view it lies in does.
"""
import tests.test_dac_beyond_spectra as TS
from app import dacanalyse as DA
from dac import meas
from dac import model as M
from dac.sim.dac import SimulatedDac


def _x25():
    parts = {}
    for hz in (1000.0, 19000.0):
        for fam, lv in (("sweep0", 0.0), ("sweep20", -20.0)):
            sig = TS._sig("sine", freq=hz, level=lv)
            parts[f"{fam}:{int(hz)}"] = TS._part(f"{fam}:{int(hz)}", sig, SimulatedDac(filter="slow"))
    return meas.run("spectra.x25_compression", TS._inp(parts))


def _images_6_6_7():
    # aes17more.images' series as that procedure makes it: image products re the 997 Hz reference
    return M.Result("aes17more.images", series=[
        M.Series("images:L", "Image products re the reference (L)", "images", [19000.0], [-80.0], "Hz", "dB", "L",
                 kind="points", log_x=True)])


def test_compression_and_the_wide_residual_are_views_of_their_own():
    res = _x25()
    assert any(s.key == "thdnWide0:L:images" for s in res.series), [s.key for s in res.series]
    views = DA._views([res, _images_6_6_7()], [])
    by = {s["key"]: v for v, meta in views.items() for s in meta["series"]}
    assert by["compression:L"] != by["thdnWide0:L"], views.keys()
    assert by["thdnWide0:L:images"] != by["images:L"], views.keys()
    for v, meta in views.items():
        for s in meta["series"]:
            assert (s["xUnit"], s["yUnit"]) == (meta["x"]["unit"], meta["y"]["unit"]), (v, s["key"], meta)


def test_a_series_moved_to_a_view_of_its_own_names_that_view():
    res = M.Result("x", series=[
        M.Series("thdnVsLevel:L", "THD+N against level", "thdn-level", [-10.0], [-90.0], "dB re L1", "dB", "L"),
        M.Series("thdnLevelDbv:L", "THD+N residual's own level", "thdn-level", [-10.0], [-110.0], "dB re L1", "dBV",
                 "L")])
    views = DA._views([res], [])
    assert len(views) == 2
    for v, meta in views.items():
        for s in meta["series"]:
            assert s["view"] == v, (v, s["key"], s["view"])
