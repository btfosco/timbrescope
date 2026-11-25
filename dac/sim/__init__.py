"""The simulated DAC [design 13.1, 12.9]: its own clock, its output stage, and its own interpolator. A model of the
program's own, from no publication; the behaviours it imitates cite their sources where they are built.

It shares no machinery with the analysis in dac.clock, so it can check it [design 13.1].
"""
from dac.sim.dac import FILTERS, SimulatedDac, capture, filter_response, lines_of

__all__ = ["FILTERS", "SimulatedDac", "capture", "filter_response", "lines_of"]
