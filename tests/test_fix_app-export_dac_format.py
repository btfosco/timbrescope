"""GET /dac names the format selected [design 12.6: "the DAC as set up: device, format, ..."]: its family, rate and,
for PCM, word length, from the settings, the same before a device check, while the stream is held and after it is let
go; a DSD format has a rate and no word length.

Demo mode only: a Controller over the simulated analyzer and simulated DACs, nothing played to the computer's audio
devices."""
from test_dac_controller import SLOW, _native_dir, ctl, digital  # noqa: F401


def _format(c):
    return c.dac_info().get("format")


def test_the_format_selected_is_said_before_a_check_while_held_and_after_release(ctl):
    digital(ctl, device=SLOW, format="PCM", rate=96000, bits=24)
    want = {"family": "PCM", "rate": 96000, "bits": 24, "words": "PCM 96 kHz 24-bit"}
    assert _format(ctl) == want                                     # before any check, nothing held
    with ctl.lock:
        ctl._dac_hold(ctl.settings)                                 # the stream held, as a run holds it
    assert ctl.dac_info()["open"] and _format(ctl) == want
    ctl.dac_release()
    assert _format(ctl) == want and ctl.dac_info()["open"] is False
    ctl.patch_settings({"dac": {"rate": 44100, "bits": 16}})
    assert _format(ctl) == {"family": "PCM", "rate": 44100, "bits": 16, "words": "PCM 44.1 kHz 16-bit"}
    ctl.patch_settings({"dac": {"format": "DSD"}})
    f = _format(ctl)
    assert f["family"] == "DSD" and f["rate"] == ctl.settings["dac"]["dsdRate"] and f["bits"] is None
    assert f["words"].startswith("DSD")
