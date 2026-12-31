"""Measuring digital-to-analogue converters: the signal library, the sinks that carry a signal to a DAC, the simulated
DAC, the two-clock analysis and the measurements, for PCM and DSD.

The package imports numpy, the standard library and the analyzer's driver (qa403). It imports the app in two places
only, inside functions: dac.meas.spectra (app.engine and app.imd) and dac.names (app.terms). Nothing is imported here
eagerly: each part is imported by name (dac.model, dac.signals, dac.clock.fit, ...).

Comments cite their sources in square brackets: a short name for the publication and the place in it, as
[AES17 6.4.1] (AES17-2020, clause 6.4.1), [Dunn AN-5 p.141] (a printed page) or [DoP 1.1 §2]. [design 7.3] is the
program's own design specification, section 7.3: it is cited where a method is the program's own, and beside a
publication where the design adds a rule to it."""

__version__ = "0.77.0"          # follows app.APP_VERSION (set here by hand; tests/test_version.py)
