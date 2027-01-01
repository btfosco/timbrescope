"""The demo's simulated DACs [design 12.9, 13.1]: four generic devices, each a Device as a sink lists it and a
maker of its SimulatedDac, and `demo_sink` putting them behind a SimulatedSink.

They stand for kinds of DAC, not for any product [design 0, rule 1]: a sharp linear-phase filter with no volume control;
a slow filter with a volume control of its own (and a mute); two that accept DSD by DoP, one to DSD128 and one to DSD512,
at the -6 dB DSD level many DACs use [design 5.4, 9.2], with a minimum-phase filter. Each is on USB, with a modest clock
offset of its own, a little drift and wander, and a little noise, so the analysis always has two clocks to bring
together [design 8]. Every figure here is the program's own choice for a demo, not taken from any device."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Tuple

from dac.sim.dac import SimulatedDac
from dac.sink.base import Device
from dac.sink.simulated import SimulatedSink

# Rates each kind offers, stopping at ordinary values (DoP carriers as [design 4.4] lists them): PCM to 384 kHz on the
# sharp-filter DAC; to 192 kHz on the slow one; and to 384 kHz on the first DSD-capable one, which over DoP reaches
# DSD64 and DSD128 (carriers 176.4 and 352.8 kHz, 192 and 384 kHz in the 48 kHz family) and not DSD256, so that the demo
# also shows a DSD rate out of the device's reach.
_RATES_384 = (44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000)
_RATES_192 = (44100, 48000, 88200, 96000, 176400, 192000)
_RATES_DOP = _RATES_384
# The second DSD-capable DAC takes DoP to DSD512: DSD256 needs carriers of 705.6 and 768 kHz, DSD512 of 1411.2 and
# 1536 kHz. (The device layer's own list of standard rates stops at 768 kHz and stays so: a simulated device states its
# rates itself, and nothing more is offered on a real one.)
_RATES_DOP_1536 = _RATES_384 + (705600, 768000, 1411200, 1536000)
# Full scale in volts: 2 V RMS on two of them, 3 V RMS on the first DSD-capable one and 2.5 V RMS on the second, so that
# a figure that took the full scale for granted instead of reading it would show
_FS_V_DSD = 3.0


def _sharp() -> SimulatedDac:
    return SimulatedDac(name="Sharp-filter DAC", full_scale_v=2.0, ppm=12.3, drift_ppm_per_s=0.002, wander_ppm=0.001,
                        wander_hz=0.05, seed=11, filter="sharp", noise_v=2.0e-6)


def _slow() -> SimulatedDac:
    return SimulatedDac(name="Slow-filter DAC with volume control", full_scale_v=2.0, ppm=-47.1,
                        drift_ppm_per_s=-0.003, wander_ppm=0.002, wander_hz=0.05, seed=12, filter="slow",
                        noise_v=3.0e-6)


def _dsd() -> SimulatedDac:
    return SimulatedDac(name="DSD-capable DAC", full_scale_v=_FS_V_DSD, ppm=3.8, drift_ppm_per_s=0.001, wander_ppm=0.001,
                        wander_hz=0.05, seed=13, filter="minimum", noise_v=2.5e-6,
                        dsd={"accepts": True, "level_db": -6.0})


def _dsd512() -> SimulatedDac:
    return SimulatedDac(name="DSD512-capable DAC", full_scale_v=2.5, ppm=-21.6, drift_ppm_per_s=-0.001,
                        wander_ppm=0.001, wander_hz=0.05, seed=14, filter="minimum", noise_v=2.0e-6,
                        dsd={"accepts": True, "level_db": -6.0})


# The second DSD-capable DAC, by a name of its own beside its place in DEMO_DACS
DSD512_DAC: Tuple[Device, Callable[[], SimulatedDac]] = (
    Device(id="sim-dsd512", name="DSD512-capable DAC", transport="usb", channels=2, rates=_RATES_DOP_1536,
           formats=("int24", "int32"), volume=False, mute=False, dop=True,
           about="Simulated: accepts DSD by DoP to DSD512 (DSD at −6 dB), a minimum-phase filter, 2.5 V RMS at "
                 "full scale, PCM to 1.536 MHz."), _dsd512)


DEMO_DACS: Tuple[Tuple[Device, Callable[[], SimulatedDac]], ...] = (
    (Device(id="sim-sharp-filter", name="Sharp-filter DAC", transport="usb", channels=2, rates=_RATES_384,
            formats=("int24", "int32"), volume=False, mute=False, dop=False,
            about="Simulated: a sharp linear-phase filter, 2 V RMS at full scale, no volume control, PCM to "
                  "384 kHz."), _sharp),
    (Device(id="sim-slow-filter", name="Slow-filter DAC with volume control", transport="usb", channels=2,
            rates=_RATES_192, formats=("int16", "int24", "int32"), volume=True, mute=True, dop=False,
            about="Simulated: a slow filter, 2 V RMS at full scale, its own volume control and mute, PCM to "
                  "192 kHz."), _slow),
    (Device(id="sim-dsd", name="DSD-capable DAC", transport="usb", channels=2, rates=_RATES_DOP,
            formats=("int24", "int32"), volume=False, mute=False, dop=True,
            about="Simulated: accepts DSD by DoP to DSD128 (DSD at −6 dB), a minimum-phase filter, 3 V RMS at "
                  "full scale, PCM to 384 kHz."), _dsd),
    DSD512_DAC,
)


def files_dac(device: Any = "", dsd: bool = False) -> Tuple[Device, Callable[[], SimulatedDac]]:
    """The simulated DAC that plays the demo's test files, and its maker: the one chosen (its id), or the first where none
    is; for DSD files the chosen one only where it takes DSD, else the first that does. The player, the run's record and
    the key of a saved check all ask here."""
    want = str(device or "")
    chosen = next((x for x in DEMO_DACS if x[0].id == want), DEMO_DACS[0])
    return chosen if not dsd or chosen[0].dop else next((x for x in DEMO_DACS if x[0].dop), chosen)


def demo_sink(state_dir: Path, qa: Any = None, **kw: Any) -> SimulatedSink:
    """A SimulatedSink over fresh DEMO_DACS. With `qa` (a qa403.analyzer.QA403, or the transport itself) whose
    transport is a FakeAnalyzer, opening a device attaches its DAC as that analyzer's source (its outputs then reach
    nothing, as in DAC work), closing the stream detaches it again (the inputs read the outputs once more), and the
    sink keeps time on the analyzer's source time base. Other keywords go to
    SimulatedSink (faults, guard)."""
    from qa403.fake import FakeAnalyzer
    fake = None
    if qa is not None:
        t = getattr(qa, "transport", qa)
        fake = t if isinstance(t, FakeAnalyzer) else None
    if fake is not None and "now" not in kw:
        kw["now"] = lambda: float(fake.source_time_s)
    sink = SimulatedSink([(dev, make()) for dev, make in DEMO_DACS], state_dir, **kw)
    if fake is not None:
        def attach(dev: Device, dac: SimulatedDac) -> None:
            fake.source = dac

        def detach(dev: Device, dac: SimulatedDac) -> None:
            # [design 2.1]: the outputs reach nothing only while a DAC is measured; once its stream closes the inputs
            # read the outputs again. Its time base stays where it is, for the next DAC opened.
            if fake.source is dac:
                fake.source = None
        sink.on_open = attach
        sink.on_close = detach
    return sink
