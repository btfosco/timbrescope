# What Timbrescope measures

This document describes each measurement in full, the tools for making sense of the results, the window, and how
Timbrescope names standards. The README has the summary. It is written for the app's user and kept up to date by hand.

## Analogue measurements

- **Level & distortion**: level, THD, THD+N, SNR, SINAD and ENOB; harmonics up to H20 with their phase; crosstalk;
  1/N-octave bands; the waveform with a trigger; the residual; and X–Y. It can also run live, with peak hold and a
  recorder.
- **Frequency response**: measured with stepped tones, noise, or one or more log sweeps (averaged, with coherence).
  - Views: gain, phase, Bode, group and phase delay, impulse and step responses, a spectrogram of the sweep,
    harmonics against frequency, and Nyquist and Nichols plots.
  - A stored calibration, a correction curve, and readings at frequencies you choose.
  - For a phono stage, a generator signal shaped by the inverse RIAA curve, and the response compared with the RIAA
    curve.
- **Noise & hum**: noise in a band, unweighted or weighted (A, C, ITU-R 468, CCIR-ARM, CCIR-RMS, RIAA or a curve of
  your own); hum lines; noise density; and a spectrogram. It can run live, and it offers cross-correlation averaging
  through a splitter.
- **Stepped frequency sweep** and **Stepped level sweep**: THD+N, harmonics, gain and phase.
  - Each has a noise-floor trace, adaptive FFT sizes and lists of your own, and can step a parameter across several
    runs.
  - You can set levels at the device's output in volts or watts. A quiet probe tone measures the gain first, so you
    can ask for, say, an amplifier's THD at 1 W into 8 Ω.
  - The curve is drawn point by point while the sweep runs.
  - A frequency sweep can also record tones from an external source as they arrive: a test record, a CD, a tape, or
    a DAC playing a file that Timbrescope writes.
- **Crosstalk sweep**: crosstalk against frequency, stepped or swept.
- **Output & input impedance**: output impedance and damping factor from two loads, or a device's input impedance
  through a known series resistor.
- **CMRR**: common-mode rejection.
- **Square & triangle response**: rise time, overshoot, ringing and tilt.
- **IMD**: SMPTE, DIN, CCIF, DIM, tones of your own, multitone, noise power ratio and three tones, against level or
  frequency. A DAC's Intermodulation run plays AES17's pairs, three other pairs, the AES17 multitone and, from PCM, three tones.
- **Maximum output**: the level at a given distortion, at one frequency, across the band, or with bursts based on
  CEA-2006.
- **Data logging**: readings over time, logged at set intervals or by hand.
- **Switching transients**: the largest excursion at switch-on or switch-off, or when a relay or mute operates.
- **Wow & flutter**: from a test tone on a record or tape. Results include weighted and unweighted peak and RMS
  values, the speed error and the speed's spectrum.
- **Signal generator**: sines, two tones, bursts, AM, FM, noise or a WAV file.
- **Impedance**: a part's impedance against frequency, through a series-resistor jig.

## DACs

- **DACs** (digital-to-analogue converters), PCM and DSD. Timbrescope sends digital test signals to the DAC, and the
  analyzer only listens. Six pages serve DACs only (DAC: device and path, Noise modulation, Out-of-band tests,
  Low-level signals, J-test & jitter, and Impulse & step response). Level & distortion, Noise & hum, the stepped sweeps, Crosstalk sweep, IMD
  and Data logging can also measure a DAC. How the signals reach the DAC is in [dac-playback.md](dac-playback.md).
  - **Path check**: every run checks the signal path by measurement. Through an audio device, the check covers rate,
    word length, level and continuity. A run from test files is checked for rate and word length only, because no
    check can detect a player's volume or equaliser.
  - **Outcomes**: each check says what it found: confirmed, failed, not checked, inconclusive, limited by the analyzer, or
    limited by the test signal, with the reason where it is not confirmed. (The API's words are in [api.md](api.md).)
  - **Levels and clock**: the DAC's maximum input and output levels, and its clock against the analyzer's.
  - **Standard measurements and more**: AES17-2020's measurements for converters, plus out-of-band content, the
    filter, low-level signals, noise modulation and the J-test.
  - **Impulse and step response**: how long the filter rings before and after the peak, and how far a step overshoots.
    The test file can be played on this computer or on any player.
  - **Against the analyzer**: every headline figure is compared with the analyzer's own and reported as verified, or
    as an interval or a bound. Where a figure needed for the comparison is missing, it is not judged.
  - **The analyzer's own figures**: with no project open, click Characterise on the Analyzer page to measure the analyzer's own noise, harmonics,
    clip points, range steps, channel difference and polarity at 48, 96 and 192 kHz. Each input wiring has its own set.
    With balanced inputs the procedure measures every figure the unbalanced one does, by the same method, on the
    balanced loopback (OUT L+ to IN L+ and OUT L− to IN L−, the same for R), and it swaps both legs of each input for
    the swap. Each tone reaches the inputs at the same level as in the unbalanced procedure, with each output leg at
    half the voltage. A DAC result is judged only against the figures saved for the wiring it was measured with.
  - **Correlated input noise**: the characterisation also measures the noise common to both inputs, on each input
    range at each sample rate, with both inputs shorted. Because it is on both inputs, cross-correlation averaging
    cannot remove it. The figure is a correlation coefficient in percent, without the mains and other lines that stand
    above the noise. It is shown with its uncertainty or, if it is too small to measure, as a bound. It has no limit,
    and no result is judged against it.

### The 384 kHz sample rate

Capture at 384 kHz is for a DAC's output above the audio band. Its measurements read up to 172.8 kHz. It is capture only: the analyzer never
plays at that rate. It is the fourth choice in the Analyzer page's sample-rate bar, "384 kHz · capture only". The
choice is shown whenever a project is open, and it is greyed out until both parts of that analyzer's own 384 kHz check pass on its current
firmware.

- The check is on the Analyzer page. Its first part runs with nothing playing and the inputs shorted. In its second
  part, this Mac plays tones through a DAC.
- The check is built and tested on the simulated analyzer. Until it has run on a real unit, the rate stays greyed out
  there.
- The check does not measure the response from 86 to 173 kHz, the level calibration beyond its two tones, the
  rejection above 192 kHz, or the inputs' absolute polarity at 384 kHz.

## Test sequences

- **Test sequences**: a test sequence measures one kind of device as a single job. Each step sets itself up, asks you
  for anything it needs, and is checked against a limit where it has one.
  - **Built in**: the analyzer itself (Analyzer baseline), a quick check, line stages, power amplifiers and headphone
    amplifiers (each in valve and solid-state versions, and one headphone sequence that measures into 330 Ω and 33 Ω), phono stages (valve and solid-state, each at a moving-magnet
    and a moving-coil level), and four sequences for DACs.
  - **Your own**: copy and change a built-in sequence, or write one from scratch.
  - **Running**: a sequence runs several measurements in a row. To make just one measurement, click Run on its page.
  - **Pauses**: anything that must be known or set first, such as a warm-up or the volume, appears on the sheet that
    Run opens, and you confirm it once. After that, a sequence pauses only when the bench must change (swapping a
    cable or a load), or when a step gives an instruction or asks for a reading. After a run, every page has the
    settings it had before. The pages that the steps used show the results.

## Making sense of the results

- **A plain sentence** above every result says what was measured and what counts as good.
- **The analyzer's baseline**: each result shows how far it lies above the analyzer's own noise and distortion, once a
  baseline is saved for that sample rate and wiring.
- **Noise broken down**: hum separated from hiss, and the parts that make up a THD+N figure.
- **Polarity and shape**: absolute polarity, the symmetry of the positive and negative peaks, and the bend in the
  transfer curve.
- **Beyond the audio band**: what lies above it, and recovery from overload after a burst.
- **A loudspeaker as the load**: an amplifier's response into a loudspeaker, calculated from the amplifier's output
  impedance.
- **Comparisons**: runs side by side, with their differences.
- **Limits**: a limit on any reading, and limit curves.
- **Readings by hand**: for example a volume control's tracking, or each valve of a set tried in turn.
- **Your bench's parts**, with their ratings, which cap the levels a run may reach.

## Around the device

- **Probes and attenuators**: on Signal path, you can enter the gain, in dB, of a probe, divider or preamp ahead of
  each input, and the attenuation of an attenuator after the outputs. Every level and reading then refers to the
  device itself.
- **Low-level inputs**: use the attenuator for inputs that need millivolts, such as a phono stage's. The analyzer
  raises its output by the attenuation, and the attenuator lowers the signal and the analyzer's own hum and noise
  together.

## The window

- **Progress**: while a measurement runs, its page shows the progress where the graph was. The previous run is
  hidden until the measurement ends.
- **Layout**: the app's own title bar has close, minimise and zoom buttons. All four page layouts, one of which puts
  the graph first, come in dark and light.
- **Hookup drawing**: Check hookup draws the hookup before you run. The drawing runs across the window or down it,
  depending on the width.
  - For a DAC, it shows the whole chain, from the source of the digital signal to the analyzer's input pins.
  - The Guide, and any prompt to rewire the bench, show the same drawing.
- **Finding and typing**: a search box finds a measurement by any of its settings. Fields accept values as you would
  write them, such as 1k or 100 mV.
- **Undo**: undo and redo for settings, and Reset card on every card of the measurement pages.
- **Guide**: a searchable Guide holds a first measurement step by step, the words used, and a handbook for testing
  line stages, power amplifiers and other devices.
- **Menus and keys**: the menu bar greys out items that would do nothing, and keyboard shortcuts cover the main
  actions.
- **Reconnection**: if the analyzer is unplugged, Timbrescope looks for it for a quarter of an hour and reconnects by
  itself. Automatic reconnection, on the Analyzer page, turns this off.

## How standards are named

For DACs, Timbrescope works to the texts themselves: AES17-2020, ITU-R BS.468-4, the level annexes of the Super Audio
CD specification, DoP, DSF and DSDIFF. It cites them by clause and copies none of them. As a rule, a figure carries a
standard's name only where every clause it rests on was met as written. Otherwise, the figure names each clause that
was not met. A DSD figure made by an AES17-2020 method is named "by the method of AES17-2020", with 0 dB SA-CD as the
reference.

Elsewhere, where the app names a standard (the earlier editions of AES17, IEC 60268-3, CEA-2006, SMPTE RP 120 and
DIN 45403), it follows the method as generally described. Its figures are made "after" the standard, which means they
are comparable with other analyzers' figures made the same way. They are not a claim of compliance. Timbrescope's
ITU-R 468 weighting curve is checked against ITU-R BS.468-4 itself, and its quasi-peak meter against the
recommendation's tone-burst tables. The Guide's topic "Standards this app names" lists where Timbrescope does not
fully meet a standard, or knowingly departs from it.
