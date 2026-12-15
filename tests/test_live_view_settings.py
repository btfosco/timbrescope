"""A change of only what is shown (a view setting: a spectrogram's colour map, range, top or orientation) while live
runs analyses nothing: live's buffered blocks are not read again, so nothing that a second reading of the same samples
moves (the other-mains memory, the hum readings) moves. A change the analysis reads still analyses them again."""
import threading
import time

from app.controller import Controller
from app.store import Store


def test_a_change_of_the_spectrogram_s_look_while_live_runs_analyses_nothing(tmp_path):
    c = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    try:
        c.new_project("Live")
        c.patch_settings({"analyzer": {"settle": 0.1}, "noise": {"fft": 8192, "avg": 4}})
        c.connect()
        c.confirm_hookup([True] * len(c.hookup_info()["checks"]), by="test")
        c.live_start("noise")
        end = time.monotonic() + 60
        while time.monotonic() < end and not (c.live is not None and c.live.blocks and c.live_latest(0)):
            time.sleep(0.02)
        assert c.live is not None and c.live.blocks
        me, calls = threading.current_thread(), []
        real = c.live.analyse

        def counted(settings):
            if threading.current_thread() is me:      # (the reader's own analyses of new blocks are its own)
                calls.append(1)
            return real(settings)
        c.live.analyse = counted
        mains = getattr(c.live, "_other_mains", None)
        for patch in ({"noise": {"sgColours": "Violet to yellow"}}, {"noise": {"sgRange": 90}}, {"noise": {"sgAxes": "Frequency across"}},
                      {"noise": {"sgTop": "Typed", "sgTopLevel": -20.0}}, {"noise": {"view": "Spectrogram"}}):
            c.patch_settings(patch)
        assert calls == [] and getattr(c.live, "_other_mains", None) == mains
        c.patch_settings({"noise": {"sgColours": c.settings["noise"]["sgColours"], "weight": c.settings["noise"]["weight"]}})
        assert calls == []                            # a change that changes nothing analyses nothing
        c.patch_settings({"noise": {"weight": "A"}})  # one the analysis reads: analysed again, as before
        assert calls == [1]
        c.live_stop()
    finally:
        c.shutdown()
