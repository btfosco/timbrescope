# Terminology: the plan of record

This page is a rule and a record: which name the window uses for each thing, and why. The list that the program reads is
`app/ui/terms.json`. Look a name up there first, and read here for the reason. It is kept by hand, and
`tests/test_terms.py` holds the program's names to that list. [How the terminology is
kept](#how-the-terminology-is-kept) says what to do for a new name.

Decided by the owner on 12 December 2026; this file is the record of why each name was chosen. **Built in 0.23.0
(part 1):** the settings, their choices and hints, the pages (Data logging, IMD, CMRR, Test sequences), Presets, the
states (Continuous, Limit checking enabled and disabled, Generator off and on) and the button Recalculate. **Built in
0.24.0 (part 2):** the readings and cards, checks, graphs and views, and what part 1 left (Below noise floor, the
column heads, the views All results and Sweep data, the two crosstalk results). `app/ui/terms.json` marks each
(`built`); a name the program shows that the owner has not decided is on it as "not yet decided". **Part 3**
(decided on 13 December 2026, below under its own heading): the settings, choices, panels, read-only rows and column
heads the first audit missed, and the results and words found while part 2 was built. **Built in 0.26.0 (part
4):** those results and words, and four names left from part 1 (Not judged, Batch, Sequence formats, Sequence editor).

## Why

The program was written with plain English in place of jargon, and in places that went too far: settings and
readings were given invented names that an engineer does not recognise. The setting "Each reading lasts" was taken
for how long the tone plays; it is the stretch of recording analysed for one result, which Audio Precision calls
the acquisition length. The owner's instruction: where the industry has a word for a thing, the thing is named by
it, and the plain explanation stays beside it as the hint.

## The rules

1. **The name is the industry's term** where one exists (Audio Precision's APx500 first, then the standards and the
   other analyzers). The plain explanation is the hint under the field (60 characters at most, shown
   while Show descriptions is on) and the (i).
2. **Specific beats generic where the industry's word is ambiguous here.** The gain of a probe or preamplifier ahead
   of the analyzer's inputs is "Probe / preamp gain", not "External gain": external to what?
3. **Whose side a thing is on is said**: "Generator …" for the analyzer's outputs, "Analyzer input …" for its
   inputs, "DUT …" for the device under test. "Its" is not used in a label.
4. **Result, acquisition, sample.** A computed figure is a *result* ("All results", "90 results not judged"); one
   capture is an *acquisition*; one point of a log is a *sample* of the log, and the time between points the
   "Logging interval". **Run** stays for the button and the saved history; **sweep** for a sweep's settings.
5. **Sequences and presets.** Recipes become sequences: the page's title is "Test sequences", the word elsewhere is
   "sequence". Saved setups become "Presets". Where prose says "page" for a measurement it says "measurement".
6. **Signal source** is one label, with Generator, Audio device, File playback and External source; who plays the
   files is "Playback mode" (automatic or manual).
7. **Checks keep their own words** (confirmed, inconclusive, not checked, failed): they judge the measurement, not
   the device. Pass and fail belong to "Limit check", which replaces "Graded". A check's name must read right
   beside its verdict. (13 December 2026, the owner: a check is named for the thing tested, never with a leading
   "No"; where the name is the fault or the thing looked for, what was found stands between the name and the
   verdict: "Gain compression: none found · confirmed".)
8. **The standings stay plain**: verified, measured, not judged, limited by the analyzer, withheld. No other
   analyzer has them, and the nearest borrowed word would mislead ("verified" is not a pass).
9. **Sentence case** for every name; **"vs"**, not "against", in a graph's name; a run analysed again is
   **"recalculated"** (the button is "Recalculate"); "as measured" stays.
10. **The names programs use do not change**, with one exception already decided: the key `dac.readS` becomes
    `dac.acquisitionS` (the old key is still read from saved files and accepted from a script).
11. Nothing a run stores is rewritten: a run saved earlier is shown under the new names. The Guide, the report, the
    CSV's text cells and these documents follow the window.
12. A coined phrase found during the build that is not in the table below is brought to the owner as a list. It is
    not renamed silently.

## The names that change (187)

"Basis" says what the name rests on. *Confirmed* and *close* cite where the wording was read: APX is the APx500
User's Manual (version 9.3.0), UPV the R&S UPV user manual, QA the QA40x users manual, REW the Room EQ Wizard help;
AES17 is cited by clause title from AES17-2020. *Plain engineering wording* is a phrase no product owns that any
engineer reads correctly.
### Settings

| Now | Becomes | Basis |
|---|---|---|
| Each reading lasts | Acquisition length | confirmed: APx "Acq Length": "Set the acquisition length here" (APX p. 660) |
| Wait for the input to settle | Settling time | confirmed: APx "Settling Time {default: 60.00 ms}" (APX, Ranging and Settling) |
| Settling | Settling tolerance | confirmed: APx "Settling Tolerance represents the amount of variability" (APX p. 842) |
| Wait after a range change | Range settling time | not a product's label; plain enough |
| Wait after a rate change | Sample-rate settling time | not a product's label; plain enough |
| Level at its input | Generator level | confirmed: "the Generator Level control in AP audio analyzers" (APGEN) |
| Set the level by | Level control | plain engineering wording |
| Hold the output at every step | Output regulation | close to the industry's wording: APx "Regulate" control, "Regulated Frequency Sweep" (APX ch. 83) |
| Ceiling: the most the outputs may play | Generator level limit | close to the industry's wording: UPV "Max Voltage": "Maximum value for the output voltage" (UPV) |
| Level at its input, peak as a sine | Generator level (equivalent sine) | not a product's label; plain enough |
| Output level, peak as a sine | DUT output voltage (equivalent sine) | not a product's label; plain enough |
| Output power, peak as a sine | DUT output power (equivalent sine) | not a product's label; plain enough |
| Round to the FFT | Round to FFT bin | close to the industry's wording: QA40x log line: "Rounding: True" (QAAPI). APx Flat Top: "move to bin center" (APX) |
| Block | FFT size | confirmed: UPV "FFT size"; QA40x "set FFT sizes and averaging" (QA) |
| Band | Measurement bandwidth | confirmed: UPV "The fields for the measurement bandwidth are already preset" |
| Band from | High-pass | confirmed: APx Signal Path Filters "High-pass" (APX p. 825) |
| Band to | Low-pass | confirmed: APx Signal Path Filters "Low-pass" (APX p. 826) |
| Spectrum per root hertz | Spectral density | close to the industry's wording: APx "Amplitude Spectral Density"; UPV "V/√Hz or dBV/√Hz" |
| Capture rate | Analyzer sample rate | close to the industry's wording: APx "ADC sample rate", "Input Sample Rate" (APX) |
| Signal from / Where the signal comes from / The tones come from | Signal source | plain engineering wording |
| Who plays the files | Playback mode | plain engineering wording |
| DSD carried as | DSD transport | plain engineering wording |
| DSD test files as | DSD file format | plain engineering wording |
| Triangular | TPDF dither | confirmed: APx "using TPDF (triangular" (APX, generator dither) |
| The maker’s full-scale output | Rated full-scale output |  |
| Each tone lasts | Tone duration | plain engineering wording |
| Silence between tones | Inter-tone interval | plain engineering wording |
| Listen for | Acquisition length | confirmed: APx "Acq Length" (APX p. 660) |
| Listen for at most | Acquisition timeout | close to the industry's wording: APx "Trigger Timeout": "maximum time to wait for the trigger" |
| Quieter than this is silence | Silence threshold | plain engineering wording |
| Stop after a silence of | Silence timeout | plain engineering wording |
| A reading every | Logging interval | close to the industry's wording: APx Measurement Recorder "Reading Rate" (APX ch. 69) |
| Run for | Measurement duration | plain engineering wording |
| A reading | Trigger mode (Timed / Manual) | plain engineering wording |
| What you step | Sweep variable | plain engineering wording |
| Live updates | FFT overlap | confirmed: APx "Overlap"; REW "Max Overlap" |
| Generator between runs | Idle output | plain engineering wording |
| From | Start frequency | plain engineering wording |
| To | Stop frequency | plain engineering wording |
| Length | Sweep length | plain engineering wording |
| Steps | Sweep points | confirmed: APx "sweep points table", field "Points" (APX ch. 83) |
| Steps per octave | Points per octave | plain engineering wording |
| Dwell at each tone | Dwell time | confirmed: UPV "Dwell times for automatic generator sweeps" |
| From, at the device | Start generator level | close to the industry's wording: APx "Start Level" (APX ch. 83) |
| To, at the device | Stop generator level | close to the industry's wording: APx "Stop Level" |
| From, at its output | Start DUT output level | plain engineering wording |
| To, at its output | Stop DUT output level | plain engineering wording |
| Step | Step size | plain engineering wording |
| Also at these levels | Nested sweep levels | close to the industry's wording: APx "Nested Sweep" (APX p. 291) |
| Also at these frequencies | Nested sweep frequencies | close to the industry's wording: as row 48 |
| Relative to | Reference frequency | confirmed: APx "Enter a global reference frequency here" (APX, References) |
| Levels against the tone nearest | Reference frequency | confirmed: as row 50 |
| Read against | Target curve | confirmed: REW "The target curve will rise below the LF Rise" (REWEQ) |
| Generator shaped by | Generator EQ | confirmed: APx "Generator EQ" (APX p. 305). Also "Output EQ" |
| 0 dBr is | dBr reference | close to the industry's wording: APx keeps two references, "dBrA" and "dBrB"; QA40x "dBr" |
| 0 dBrG is | dBrG reference | confirmed: APx "You can enter a known value as dBrG here" |
| SNR against | SNR reference level | plain engineering wording |
| Signal to noise | SNR method | plain engineering wording |
| Fundamental at | Fundamental frequency | plain engineering wording |
| Harmonics counted | Maximum harmonic order | plain engineering wording |
| THD and THD+N against | THD reference | plain engineering wording |
| Read up to order | Maximum IMD order | plain engineering wording |
| Difference products against | IMD reference | plain engineering wording |
| Lower tone to upper | Amplitude ratio | close to the industry's wording: APx "FB:FA Level Ratio" (APX, IMD) |
| Tones to an octave | Tones per octave | plain engineering wording |
| Maximum is where | Target metric | close to the industry's wording: APx "Regulate" = "RMS Level" or "THD+N Ratio" |
| reaches | Target distortion | close to the industry's wording: APx "Target Value" |
| Start at, at the device | Start generator level | close to the industry's wording: APx "Start Level" |
| At most, at the device | Stop generator level | close to the industry's wording: APx "Stop Level" |
| Load on its output | Load impedance | plain engineering wording |
| The load is rated for | Load power rating | plain engineering wording |
| The load's tolerance | Load impedance tolerance | plain engineering wording |
| Channels that play | Generator channels | confirmed: APx "on the selected generator channels" (APX) |
| The device’s input | Input termination |  |
| Terminated by | Source impedance | confirmed: APx "Source Impedance. Select the output Source Impedance" (APX p. 121) |
| Mains | Mains frequency | plain engineering wording |
| Damping factor against | Nominal load impedance | close to the industry's wording: IEC 60268-3 "Rated load impedance" (I3 15.6.1) |
| Scope shows | Time span | plain engineering wording |
| Trigger on | Trigger source | plain engineering wording |
| In every | Burst period | confirmed: UPV "Burst period (Interval)" (UPV §5.6.4) |
| Cycles on | Burst length | close to the industry's wording: UPV "Burst duration ("On Time")"; APx "High Time" |
| Between bursts | Interburst attenuation | close to the industry's wording: UPV "Low Level … as a ratio relative to the burst level"; APx "Low/High Ratio" |
| Modulated at | Modulation frequency | plain engineering wording |
| Right against left | Interchannel phase | confirmed: APx "Interchannel Phase" result (APX p. 483) |
| Quote it as | Weighting standard | plain engineering wording |
| Peak read as | Peak detector | plain engineering wording |
| External gain | DUT gain (input-referred) | confirmed: APx500 manual: “DUT gain” is the device's own gain |
| Gain before IN L | Probe / preamp gain (L) | plain engineering wording |
| Gain before IN R | Probe / preamp gain (R) | plain engineering wording |
| Blocks averaged | Averages | confirmed: APx "Averages" (APX p. 660) |
| Outside source | External source | confirmed: APx "External Source (open-loop, no generator output)" |
| Wiring, both ends | Signal path configuration | close to the industry's wording: APx "Signal Path Setup" |
| Outputs wired | Generator output configuration | close to the industry's wording: APx "Output Configuration" |
| Inputs wired | Analyzer input configuration | close to the industry's wording: APx "Input Configuration" |
| Attenuator after the outputs | External attenuation | close to the industry's wording: QA40x "Output Gain" (a gain block outside the analyzer, QAF). No general APx field |
| Bands per octave | Octave resolution | close to the industry's wording: REW: "RTA resolutions from 1 octave to 1/48 octave" (REWR) |
| Band grid | Octave base | not a product's label; plain enough |
| The noise (Periodic / Random) | Noise type | plain engineering wording |
| Corners against | Bandwidth reference | not a product's label; plain enough |
| Read at | Spot frequencies | not a product's label; plain enough |
| The load the rating is into | Rated load impedance | confirmed: IEC 60268-3 "15.6.1 Rated load impedance" (I3) |
| The analyzer's input across the part / across the load | Analyzer input impedance | confirmed: UPV "Analyzer input impedance" |
| Input and cable capacitance at the node / across the load | Shunt capacitance | plain engineering wording |
| Shape | Waveform | confirmed: APx "setting Waveform, Level and Frequency" (APX ch. 69) |
| Test tone | Carrier frequency | close to the industry's wording: APx calls a tone's frequency "Frequency" |
| Noise up to | Generator noise bandwidth | plain engineering wording |
| Level, outside the AES17 set | Generator level | confirmed: as row 6 |
| Offset | DC offset | confirmed: UPV "DC Offset"; APx "enter an optional DC offset" |
| Range, dBV: the largest sine before clipping | Analyzer input range (dBV) | confirmed: APx "Input Range" (APX p. 96); QA40x "Full Scale Input" |

### Readings and cards

| Now | Becomes | Basis |
|---|---|---|
| Maximum usable level | Maximum input level | confirmed: AES17-2020 clause 6.2.1 (title) |
| Output at the maximum usable level | Maximum output level | confirmed: AES17-2020 clause 6.2.6 (title) |
| Full-scale output | Extrapolated full-scale output | close to the industry's wording: dScope "Output amplitude at full-scale"; IEC 61606-3 "analogue full-scale … output amp… |
| Level | RMS level | confirmed: APx result "RMS Level" (APX ch. 69) |
| What came back | RMS level | confirmed: as row 110 |
| Residual's level | THD+N level | confirmed: APx result "THD+N Level" |
| Channel match | Gain matching | confirmed: AES17-2020 clause 6.2.4, “Gain matching between channels” |
| Input for it | DUT input sensitivity | close to the industry's wording: IEC 60268-3 "Minimum source e.m.f. for rated distortion-limited output voltage" |
| Largest departure from 1 kHz | Frequency response flatness | plain engineering wording |
| −3 dB, low end | Lower −3 dB cutoff | plain engineering wording |
| −3 dB, high end | Upper −3 dB cutoff | plain engineering wording |
| Difference frequency, 18 and 20 kHz | Difference-frequency distortion | confirmed: APx "Difference Frequency Distortion"; IEC 60268-3 15.12.8 |
| Noise through a weighting | Weighted noise | plain engineering wording |
| Spectrum floor as a density | Noise spectral density | close to the industry's wording: APx "Noise Density Spectrum"; UPV "Noise Density" |
| Other peaks | Spurs | plain engineering wording |
| Closest to −1 | Modulus margin | plain engineering wording |
| A driver's parameters | Thiele–Small parameters (taken out in 0.33.0) | confirmed: APx "Thiele-Small Parameters" (APX ch. 59) |
| Peaks between samples | Intersample peaks (ISP) | plain engineering wording |
| largest sample | Sample peak | plain engineering wording |
| Where harmonics fold / Harmonics that may fold | Aliased harmonics | plain engineering wording |
| THD+N, highest less lowest | THD+N range | plain engineering wording |
| Multitone, between the tones | Multitone TD+N | confirmed: APx "Multitone: TD+N Ratio" (APX) |
| Above the audio band | Out-of-band noise | close to the industry's wording: IEC 61606-3 "Out-of-band noise ratio method" (I6, Fig. 25) |
| Tone 1 kHz | Fundamental | plain engineering wording |
| Delay, outputs to inputs | Round-trip delay | plain engineering wording |
| DoP lock: the decoded tone's THD+N | DSD lock: the decoded tone's THD+N | plain engineering wording: one name on both routes; a limit saved under the earlier name still finds its reading |

### Checks

| Now | Becomes | Basis |
|---|---|---|
| Bits in use, by toggling | Active word length (bit toggle) | close to the industry's wording: IEC 61606-3 "input word length"/"output word length" (I6 3.14, 3.24); APx "Bit test", … |
| Tone smaller than one bit | Sub-LSB tone | plain engineering wording |
| How the path shortens words | Word-length reduction | plain engineering wording |
| Smallest steps rise in order | Monotonicity | plain engineering wording |
| Left and right not swapped | Channel identification | plain engineering wording |
| No dropouts | Stream continuity | plain engineering wording |
| DSD arrives whole (DoP), then DoP decoding | DSD decoding | plain engineering wording: one name, whether the DSD is sent over DoP or by the player of the test files |
| Codes pass unchanged | Bit-perfect | close to the industry's wording: APx "bit-accurate" ("passed through a bit-accurate system") |
| Harmonics by two kinds of average | Power vs synchronous averaging | confirmed: APx Averages "Power" / "Synchronous" (APX p. 660) |
| Tone’s frequency moves | Frequency instability |  |
| The stimulus's own edge | Stimulus rise time | plain engineering wording |
| Gain held up to the target | No gain compression | plain engineering wording |
| DAC mutes on silence? | Zero-data auto-mute | plain engineering wording |
| Window leakage near the noise | Spectral leakage | plain engineering wording |
| Energy above the band | Out-of-band energy | plain engineering wording |

13 December 2026, the owner: "Since we're sticking with "Word length reduction" for the check instead of using the
"No" wording, we need to be consistent with other checks as well. Example, "No gain compression" should change to
"Gain compression". Check for consistency across the entire tool." So "No gain compression" becomes **Gain
compression**, "Frequency instability" **Frequency stability**, "Spectral leakage" **Spectral leakage below noise**,
the check "No de-emphasis applied" **De-emphasis** and "No tone found" **Tone found**; Word-length reduction,
Zero-data auto-mute and Out-of-band energy stay. Gain compression, Word-length reduction, Zero-data auto-mute,
Out-of-band energy and De-emphasis are named for the fault they look for: each says what it found before its verdict
("Word-length reduction: no rounding to 16 bits shown · confirmed", "De-emphasis: de-emphasis applied · failed"),
"none found" where a pass has no words of its own.

### Graphs and views

| Now | Becomes | Basis |
|---|---|---|
| Transfer | Transfer characteristic | plain engineering wording |
| Phase less a straight line | Deviation from linear phase | plain engineering wording |
| Bands | RTA (octave spectrum) | confirmed: REW "RTA Window" (REWR) |
| Density | Spectral density | close to the industry's wording: APx "Amplitude Spectral Density" |
| Waterfall | Waterfall (CSD) (the view taken out in 0.32.0) | confirmed: REW help: the graph is “Waterfall”, CSD one of its modes |
| Impulse | Impulse response | confirmed: APx "Impulse Response" result |
| THD+N against level | THD+N vs input level | close to the industry's wording: dScope "THD+N vs level"; APx "THD+N Ratio vs. Measured Level" |
| THD+N against output | THD+N vs output level | close to the industry's wording: as row 154 |
| Residual in dBV | THD+N level | confirmed: APx "THD+N Level" |
| THD+N and THD against frequency | THD+N and THD vs frequency | confirmed: dScope "THD+N vs frequency" (DSC) |
| Drawn against | X-axis | plain engineering wording |
| Spectrum’s frequency axis | Frequency scale |  |
| Multitone, gap by gap | Multitone TD+N vs frequency | close to the industry's wording: APx "Multitone: TD+N Ratio" |
| ...against frequency | ...vs frequency | plain engineering wording |

### Pages

| Now | Becomes | Basis |
|---|---|---|
| Readings over time | Data logging | close to the industry's wording: APx "Measurement Recorder": "level … versus elapsed time" (APX ch. 69) |
| Intermodulation | IMD | confirmed: APx "IMD Ratio" |
| Common-mode rejection | CMRR | confirmed: APx "CMRR" measurement; IEC 61606-3 "Common-mode rejection ratio method" |
| Recipes | Test sequences | close to the industry's wording: APx "Sequence", "Sequence Mode", "Sequencer"; "Production Test sequence" |

### States and standings

| Now | Becomes | Basis |
|---|---|---|
| Until stopped | Continuous | confirmed: R&S UPV manual: continuous / single measurement |
| Graded | Limit checking enabled | close to the industry's wording: APx "Limits", "Pass/Fail", "Apply Limit checkbox" (APX) |
| Not graded | Limit checking disabled | close to the industry's wording: as row 167 |
| How it stands | Status | plain engineering wording |
| Output off | Generator off | confirmed: APx "Generator On/Off" |
| below the noise / below what this reading can show | Below noise floor | plain engineering wording |
| Analyse again now | Recalculate | plain engineering wording |

### Other

| Now | Becomes | Basis |
|---|---|---|
| In a third octave | ⅓-octave crosstalk | plain engineering wording |
| At the tone | Selective crosstalk | close to the industry's wording: APx: crosstalk measured "selectively … a narrow bandpass filter"; "Crosstalk (at Tone … |
| Every reading | All results | plain engineering wording |
| Every step | Sweep data | plain engineering wording |
| Reading | Result | confirmed: APx uses "result" throughout ("Measurement Results") |
| noise bandwidth | Equivalent noise bandwidth (ENBW) | plain engineering wording |
| highest side lobe | Peak sidelobe level | plain engineering wording |
| Saved setups | Presets | plain engineering wording |
| Card (the report's column head) | Measurement | plain engineering wording |
| 468 | ITU-R 468 | close to the industry's wording: APx "CCIR/ITU-R BS 468-4 weighting curve"; UPV "CCIR 1k wtd" |
| ARM | CCIR-ARM | close to the industry's wording: APx "CCIR-2k" ("Dolby" weighting filter curve) |
| RIAA inv | Inverse RIAA | plain engineering wording |
| What (a column head) | Type / parameter | plain engineering wording |

Beside these, by the rules above: the graph "Step" becomes "Step response"; every graph name says "vs"; "Output
off" and its counterpart become "Generator off" and "Generator on"; "analysed again" becomes "recalculated"
wherever a run's state is written.

## The names that stay (12)

“Wow and flutter split”, “Fundamental (Typed)”, “Right channel”, “Mains hum, every line”, “Averages in effect”, “Gain non-linearity”, “Noise under the tone”, “Level & distortion”, “Noise & hum”, “DAC: device and path”, “worst error between bins”, “of full scale”.

"Gain non-linearity" stays because it is AES17's own clause title (6.3.7); "Maximum input level" and "Maximum output
level" are written without the codes L1 and L2, which the window does not show.

## Part 3: the names decided on 13 December 2026

The first audit missed many names the window shows: the owner decided 176 more on 13 December 2026, with no name to
be reopened. Rows n-001 to n-160 are settings, their choices, panels, read-only rows and column heads; f-1 to f-12
results and words found while part 2 was built; p-161 to p-164 four names left from part 1. Each is on the list with
the basis "the owner, 13 December 2026" and its former names in `was` (an ordinary word, "Frequency", "Signal",
"Reference", marked label-only: matched where it stands as a label, never in prose). A name the owner kept is on the
list as `kept`.

A few names need the program to work a little differently, and it does:

- "Filter, mode and firmware" was one typed field (`dac.shows`); it is three, **DUT filter**, **DUT mode** and **DUT
  firmware** (`dac.shownFilter`, `dac.shownMode`, `dac.shownFirmware`), in the panel **DUT display**. A project or run
  that holds text in the old field and nothing in the three shows that text on a line under them, as it was typed.
- **Computer earthing** (`dac.computer`) has the choices Mains, earth pin · Mains, no earth pin · On battery · Not
  stated; the stored "Earthed" is shown as "Mains, earth pin", and "Mains, no earth pin" is a new stored choice.
- The two switches **Analyzer input settling measurement** and **Analyzer attenuator release measurement** are shown
  Off · On; they store Off and Measure as before.
- A measurement's own limit is named for what it judges: **THD+N limit**, **Noise limit** (**SNR limit** where the
  noise limit metric is SNR, a floor), **Level sweep THD+N limit** with its span in the line under the field.

#### Settings

| Now | Becomes | Where |
|---|---|---|
| Its volume control | DUT volume control | `dac.control` |
| Its de-emphasis | DUT de-emphasis | `dac.emphasis` |
| Its power supply | DUT power supply | `dac.supply` |
| Its volume setting | DUT volume setting | `dac.volume` |
| The rate its display shows / The rate it shows | DUT sample rate | `dac.shownRate` |
| PCM or DSD, as its display shows / PCM or DSD, as it shows | DUT audio format | `dac.shownFormat` |
| Level at its input, peak to peak | Generator level (Vpp) | `wave.vpp` |
| What are you testing? | Test sequence | `session.kind` |
| Input range | Analyzer input range (dBV) | `cmrr.range`, `fr.range`, `gen.range`, `imd.range` … |
| Output level / Output level, RMS | DUT output voltage (RMS) | `thd.outV`, `fr.outV`, `tvf.outV`, `xtalk.outV` … |
| Output power | DUT output power | `thd.outW`, `fr.outW`, `tvf.outW`, `xtalk.outW` … |
| Output, peak to peak | DUT output voltage (Vpp) | `wave.outVpp` |
| Frequency | Generator frequency | `thd.freq`, `tvl.freq`, `wave.freq`, `maxout.freq` … |
| Output range | Generator output range | `analyzer.outRange` |
| Rated output | DUT rated output | `session.rated` |
| Rated output in | DUT rated output unit | `session.ratedUnit` |
| Level at the jig | Generator level | `imp.level` |
| The outputs’ own noise | Generator noise floor | `noise.outputs` |
| Floors on other ranges | Analyzer noise floor by range | `noise.floors` |
| Time the inputs’ settling | Analyzer input settling measurement | `noise.settleTime` |
| Output used | DUT output configuration | `dac.output` |
| Lower tone | Lower tone frequency | `imd.f1` |
| Upper tone | Upper tone frequency | `imd.f2` |
| Second tone | Second tone frequency | `gen.f2` |
| Depth | Amplitude modulation (AM) depth | `gen.depth` |
| Deviation | Frequency modulation (FM) deviation | `gen.deviation` |
| Live: settle after a change | Live settling time | `thd.liveSettle` |
| Read the tone by | Resample to FFT bin | `thd.fit`, `tvf.fit` |
| THD counts | THD harmonic selection | `thd.thdCount` |
| Time the attenuator’s release | Analyzer attenuator release measurement | `thd.release` |
| Harmonic group, from / Harmonic group, from H | Harmonic group minimum order | `thd.hFrom`, `gen.hFrom` |
| Harmonic group, to / to H | Harmonic group maximum order | `thd.hTo`, `gen.hTo` |
| With the user curve | Additional user weighting | `thd.weightUser`, `noise.weightUser`, `tvf.weightUser`, `tvl.weightUser` … |
| Second pane | Second graph pane | `thd.panes`, `noise.panes`, `gen.panes` |
| Spectrogram frame | Spectrogram FFT size | `thd.sgFrame`, `gen.sgFrame` |
| THD+N at most | THD+N limit | `limits.thd` |
| Worst THD+N at most | Frequency sweep THD+N limit | `limits.tvf` |
| THD+N at most, -20 to 0 dBV | Level sweep THD+N limit | `limits.tvl` |
| Within ± / Flat within ± | Response tolerance (±) | `limits.fr` |
| Noise at most | Noise limit | `limits.noise` |
| Square overshoot at most / Overshoot at most | Overshoot limit | `limits.wave` |
| IMD at most | IMD limit | `limits.imd` |
| Worst crosstalk at most | Crosstalk limit | `limits.xtalk` |
| Pop peak at most / Largest peak at most | Transient peak limit | `limits.pop` |
| Wow & flutter at most | Wow & flutter limit | `limits.wf` |
| The inverse curve's top | Inverse RIAA high-frequency limit | `fr.emphTop`, `tvf.emphTop` |
| Fade at the ends | Sweep fade | `fr.fade` |
| Sweeps to average | Sweep averages | `fr.sweeps` |
| Correction curve on | Correction channels | `fr.corrOn` |
| Gain | Gain normalisation | `fr.norm` |
| Burst decay shows | Burst decay length (taken out in 0.32.0) | `fr.burstPeriods` |
| Slice window | Waterfall window length (taken out in 0.32.0) | `fr.csdWin` |
| Slices | Waterfall slices (taken out in 0.32.0) | `fr.csdSlices` |
| Quasi-peak read as | Quasi-peak statistic | `noise.qpRead` |
| The limit grades | Noise limit metric | `noise.grade` |
| The source holds a tone | External source type | `tvf.steadiness` |
| Coming up to the level limit | Generator level increments | `tvf.approach` |
| If it never settles | Settling timeout action | `tvf.settleOn`, `tvl.settleOn` |
| Settling floor | Settling tolerance floor | `tvf.settleFloor`, `tvl.settleFloor` |
| FFT size is | FFT size mode | `tvf.fftMode` |
| Stop when THD+N exceeds | THD+N stop threshold | `tvl.stopAt` |
| Stop when IMD exceeds | IMD stop threshold | `imd.stopAt` |
| Standard | IMD type | `imd.std` |
| Products | IMD products | `imd.kind` |
| An order's products add as | IMD summation method | `imd.sum` |
| Hum in TD+N and the noise | Multitone hum inclusion | `imd.mtHum` |
| Crosstalk and SNR | Multitone crosstalk and SNR | `imd.mtExtra` |
| Distortion against frequency, against | Multitone TD+N reference | `imd.mtRef` |
| Hold each level for | Dwell time | `maxout.hold` |
| Confirm the level found | Confirmation measurement | `maxout.confirm` |
| Flutter added, at | Test flutter rate | `wf.rate` |
| Flutter added, peak | Test flutter depth (peak) | `wf.depth` |
| Attack and release read | Attack and release timing criterion | `gen.timing` |
| Play for | Generator duration | `gen.duration` |
| If the analyzer is unplugged | Automatic reconnection | `analyzer.reconnect` |
| 384 kHz capture | 384 kHz sample rate | `analyzer.capture384` |
| The most a divider before the inputs takes | Divider voltage rating (RMS) | `path.extMaxV` |
| Generator levels in | Generator level unit | `path.genUnit` |
| Formats a sequence repeats over (44.1k/16, 48k/24, DSD64) / Formats a sequence repeats over | Sequence formats | `dac.formats` |
| The DAC's input word length | DUT input word length | `dac.inputBits` |
| The computer | Computer earthing | `dac.computer` |
| Warm-up | Warm-up time | `dac.warmupMin` |
| Low-level tone at | Low-level tone frequency | `lowlevel.toneAt` |
| Offsets | DC offset mode | `lowlevel.offsetPlan` |
| Upper band-edge | Upper band-edge frequency | `dac.bandEdge` |
| Seed | Random seed | `dac.seed` |
| Path checks | Signal path checks | `dac.checks` |
| Name | Project name | `session.name` |
| Serial | Serial number | `session.serial` |
| Valves or op-amps fitted | Valve or op-amp types | `session.tubes` |
| DC resistance, measured | DC resistance (Re) (taken out in 0.33.0) | `imp.re` |
| Cone area, Sd | Effective cone area (Sd) (taken out in 0.33.0) | `imp.sd` |
| Damping factor from | Damping factor method | `zout.dfForm` |
| The impedance of | Impedance measured | `zout.side` |
| Response into a loudspeaker | Loudspeaker load model | `zout.spk` |
| Sample rate / Rate | Analyzer sample rate | `analyzer.rate` |
| Sample rate | PCM sample rate | `dac.rate` |
| Signal | Generator signal | `thd.wave`, `trend.signal` |
| Signal | Waveform | `gen.signal` |
| Show / Graph shows | Graph | `thd.view`, `noise.view`, `wave.view`, `imd.view` … |
| Show limits | Limit check | `limits.on` |
| Units | Level unit | `thd.units`, `noise.units`, `gen.units` |
| THD and THD+N in / Distortion in | Distortion unit | `thd.thdUnit`, `gen.thdUnit`, `tvf.dist`, `tvl.dist` … |
| Reference | dBr reference level | `thd.dbrVal`, `gen.dbrVal` |
| Reference | Reference signal | `fr.ref` |
| Measure | Measurement mode | `imd.mode`, `maxout.mode` |
| Measure | Test | `nmod.what`, `oob.what`, `lowlevel.what`, `jtest.what` |
| Levels | Sweep levels | `tvl.plan` |
| Levels | Level list | `tvl.list` |
| Sample rate | Test file: sample rate | `tvf.fileRate` |
| Test file: bits / Bits | Test file: word length | `tvf.fileBits` |
| Level | Test file: level | `tvf.fileLevel` |
| Simulated QA403 | Demo mode | `analyzer.demo` |
| What it simulates | Demo device | `analyzer.demoDevice` |
| Device / Part under test | DUT name | `session.device` |
| What's connected / Between the outputs and the inputs | Test configuration | `session.dut` |
| The jig's series resistor / Series resistor | Jig series resistance | `session.rs` |
| Series resistor, each leg | Series resistance (per leg) | `zout.rs` |
| Allow a pass with no load / A pass with no load | Open-circuit measurement | `zout.openOk` |
| Clock gate: most excess scatter | Clock wander limit | `dac.gateExcessNs` |
| Clock gate: margin | Clock error margin | `dac.gateMarginDb` |
| Audio device | Playback device | `dac.device` |
| First tone to second | Amplitude ratio | `gen.ratio` |
| FFT size per step | FFT size | `tvf.fft`, `tvl.fft`, `xtalk.fft`, `zout.fft` … |
| Averages per step | Averages | `tvf.avg`, `tvl.avg` |
| Averaging | Averaging type | `thd.avgType`, `noise.avgType`, `gen.avgType` |
| Noise | Noise colour | `fr.noise` |
| Calibration | Path calibration | `fr.cal` |
| Trigger | Scope trigger | `thd.trig`, `gen.trig` |

#### Read-only rows

| Now | Becomes | Where |
|---|---|---|
| Your loads | Saved loads | read-only |
| Your dividers | Saved dividers | read-only |
| Its input | Undriven DUT input | read-only |
| Load on the device | Analyzer input impedance | read-only |
| Outputs / Why / Plays | Generator | read-only |
| On the outputs | Generator output | read-only |
| Level & distortion plays | Generator signal | read-only |
| Both outputs | DUT outputs | read-only |
| Channels | Driven channel | read-only |
| Measures | Analyzer input connections | read-only |
| Your loudspeaker | Loudspeaker impedance | read-only |
| First | Differential pass | read-only |
| Then | Common-mode pass | read-only |
| How | Procedure | read-only |
| Hookup | Jig wiring | read-only |
| Kept | Stored | read-only |
| Simulated distortion | Simulated harmonics | read-only |
| Simulations | Simulated response | read-only |
| Made | Created | read-only |
| Kept in | Location | read-only |
| Goes in | Copy saved to | read-only |
| A setup | Preset | read-only |
| At start | On startup | read-only |
| Before a tone | Hookup confirmation | read-only |
| After each run | Result check | read-only |
| When something misbehaves | Diagnostic archive | read-only |
| Glitches | Glitch detection | read-only |
| Recordings | WAV recording | read-only |
| Link | USB link | read-only |
| Clock | Sample clock | read-only |
| Address | API address | read-only |
| A run started elsewhere | Script and sequence runs | read-only |
| Dates | Date format | read-only |
| Each tone must last | Minimum tone duration | read-only |
| Part | DUT name | read-only |
| Now | Connected DUT | read-only |
| Ceiling | Generator level limit | read-only |
| Wiring / Wired as | Signal path configuration | read-only |
| Wired | Generator output configuration | read-only |
| Wired | Analyzer input configuration | read-only |

#### Choices

| Now | Becomes | Where |
|---|---|---|
| Manual mode: no sequence / Manual mode: no recipe / Manual (no sequence) | Manual mode | `session.kind` = `` (p-163) |
| Measure | On | `noise.settleTime`, `thd.release` = `Measure` |
| Resample / Resampling | On | `thd.fit`, `tvf.fit` = `Resample` |
| Window / Its window | Off | `thd.fit`, `tvf.fit` = `Window` |
| Clear harmonics | Resolved harmonics | `thd.thdCount` = `Clear harmonics` |
| Every harmonic bin | All harmonic bins | `thd.thdCount` = `Every harmonic bin` |
| Level | Noise level | `noise.grade` = `Level` |
| S/N against the reference | SNR | `noise.grade` = `S/N against the reference` |
| Normal | Adaptive | `tvf.approach` = `Normal` |
| Careful | 1 dB maximum | `tvf.approach` = `Careful` |
| Keep the last | Last acquisition | `tvf.settleOn`, `tvl.settleOn` = `Keep the last` |
| Keep the median try | Median acquisition | `tvf.settleOn`, `tvl.settleOn` = `Keep the median try` |
| Your own | Custom | `imd.std` = `Custom` |
| Left out | Excluded | `imd.mtHum` = `Left out` |
| Look for it | Reconnect automatically | `analyzer.reconnect` = `On` |
| Only say so | Notify only | `analyzer.reconnect` = `Off` |
| Earthed | Mains, earth pin | `dac.computer` = `Earthed` |
| Output / Its output | DUT output | `zout.side` = `Output` |
| Input / Its input | DUT input | `zout.side` = `Input` |
| Not worked out | Off | `zout.spk` = `Off` |
| A simulated 8 Ω two-way | Simulated 8 Ω two-way | `zout.spk` = `Simulated 8 Ω` |
| A simulated 4 Ω two-way | Simulated 4 Ω two-way | `zout.spk` = `Simulated 4 Ω` |
| Yours (import one) | Imported | `zout.spk` = `Imported` |
| Into a loudspeaker | Loaded response | `zout.show` = `Into a loudspeaker` |
| Show it here | Follow | the window's own |
| Stay on this page | Stay | the window's own |
| As the Mac has them | System setting | the window's own |
| False | Off | `analyzer.demo` = `False` |
| True | On | `analyzer.demo` = `True` |
| none | Loopback | `session.dut` = `none` |
| device / A device | DUT | `session.dut` = `device` |
| jig | Impedance jig | `session.dut` = `jig` |
| Not allowed | Off | `zout.openOk` = `False` |
| Allowed: line stages | On (line stages only) | `zout.openOk` = `True` |
| Faster | Auto (up to 87.5 %) | `thd.liveHop`, `noise.liveHop` = `Faster` |
| Every block | None | `thd.liveHop`, `noise.liveHop` = `Every block` |
| Off: listen only | Off (listen only) | `thd.wave` = `Off: listen only` |
| Listen / Listen only | Off (listen only) | `trend.signal` = `Listen` |
| Output volts / Volts out | DUT output voltage | `thd.drive`, `fr.drive`, `tvf.drive`, `tvl.drive` … = `Output volts` |
| Output watts / Watts out | DUT output power | `thd.drive`, `fr.drive`, `tvf.drive`, `tvl.drive` … = `Output watts` |
| Output level | DUT output level (dBV) | `tvl.xAxis` = `Output level` |
| Output level | DUT output level | `tvl.show` = `Output level` |
| Left level / The left level | Measured IN L | `thd.dbrRef`, `gen.dbrRef` = `Left level` |
| Measured | Generator off | `thd.snr` = `Measured` |
| Chirp / Log sweep | Log sweep | `fr.method` = `Chirp` |
| Stepped / Stepped tones | Stepped sine | `fr.method`, `xtalk.method` = `Stepped` |
| Right input | IN R | `fr.ref` = `Right input` |
| Both inputs | IN L and IN R | `fr.corrOn` = `Both inputs` |
| None: one reading per step | Off | `tvf.settle`, `tvl.settle` = `None` |
| Any number per octave… | Points per octave… | `tvf.pts` = `PPO` |
| Any number of steps… | Number of points… | `tvf.pts` = `N` |
| Your own list… | Custom list… | `tvf.pts` = `Custom` |
| Even steps | Uniform steps | `tvl.plan` = `Steps` |
| Your own list | Custom list… | `tvl.plan` = `Custom` |
| THD, normalised / THD, corrected for the response | THD, response-corrected | `tvf.show` = `THD, normalised` |
| Harmonics, normalised / Harmonics, corrected for the response | Harmonics, response-corrected | `tvf.show` = `Harmonics, normalised` |
| As set | As level control | `tvl.xAxis` = `As set` |
| As the standard | 60 Hz (standard) | `imd.lowTone` = `As the standard` |
| Off the mains | Away from mains | `imd.lowTone` = `Off the mains` |
| At one level | Single level | `imd.mode` = `Single` |
| Against level | Level sweep | `imd.mode` = `Sweep` |
| Against frequency | Frequency sweep | `imd.mode` = `Frequency` |
| 2σ (95th percentile) | 95th percentile (AES6) | `wf.peak` = `2σ (95th percentile)` |
| The pop | Transient | `pop.view` = `The pop` |
| Auto: the smallest that fits | Auto | `analyzer.outRange` = `Auto` |
| Measured: this unit’s own | Measured | `analyzer.settle`, `analyzer.relock` = `Measured` |
| Outputs off | Generator off | `analyzer.idle` = `Off` |
| Keep playing | Generator on | `analyzer.idle` = `Keep playing` |
| A loopback: cables only | Loopback | `analyzer.demoDevice` = `Loopback` |
| A valve line stage, unity gain | Valve line stage | `analyzer.demoDevice` = `Line stage` |
| An EL84 push-pull amp, 8 Ω | Push-pull amplifier | `analyzer.demoDevice` = `Push-pull amp` |
| A 300B single-ended amp, 8 Ω | Single-ended amplifier | `analyzer.demoDevice` = `Single-ended amp` |
| A feedback loop, by injection | Feedback loop | `analyzer.demoDevice` = `Feedback loop` |
| A loudspeaker driver, on the impedance jig | Loudspeaker driver | `analyzer.demoDevice` = `Loudspeaker driver` |
| Rectangle | Rectangular | `thd.win`, `noise.win`, `tvf.win`, `tvl.win` … = `Rectangle` |
| The band's top | Measurement bandwidth | `gen.noiseTop` = `The band's top` |
| 0.45 × the rate | 0.45 × sample rate | `gen.noiseTop` = `0.45 × the rate` |
| Quiet | Low noise | `dac.profile` = `Quiet` |
| As profiled | Profile default | `dac.modDither` = `As profiled` |
| Near 1 kHz, clear of mains and USB lines / Near 1 kHz, off the mains harmonics | Near 1 kHz (clear of mains and USB lines) | `lowlevel.toneAt` = `Near 1 kHz, clear of mains and USB lines` |

#### Panels

| Now | Becomes | Where |
|---|---|---|
| What its display shows | DUT display |  |
| The tone’s frequency | Tone frequency |  |
| The two passes | Differential and common-mode passes |  |
| Sample rate | Analyzer sample rate |  |
| Measure | Test |  |
| Input | Analyzer input |  |
| Band & weighting | Bandwidth & weighting |  |
| Readings | Display |  |
| Readings | Results |  |
| Time / Readings | Sampling |  |
| Inputs | Analyzer inputs |  |
| Outputs | Generator outputs |  |
| Input timing | Analyzer settling |  |
| Signal | Generator |  |
| Capture and reading | Acquisition |  |
| The DAC as described | DUT specifications |  |
| Power and warm-up | Test conditions |  |
| The test tone | Test signal |  |
| Listen | Acquisition |  |
| The channel listening | Undriven channel |  |
| What’s connected | Device under test |  |
| Setups and sharing | Presets and sharing |  |
| How the app knows | Hookup checks |  |
| This analyzer’s own figures | Analyzer characterisation |  |
| Wiring, pin by pin | Pin assignments |  |
| A test file to match | Test file |  |

#### Pages, menu and column heads

| Now | Becomes | Where |
|---|---|---|
| Square & triangle | Square & triangle response |  |
| Out of band | Out-of-band tests |  |
| J-test and jitter | J-test & jitter |  |
| DAC | DAC: device and path |  |
| Order ▲ | Order |  |
| L level | L dBc |  |
| R level | R dBc |  |
| L phase | L phase (°) |  |
| R phase | R phase (°) |  |
| L · over floor, dB | L · above noise floor, dB |  |
| R · over floor, dB | R · above noise floor, dB |  |

#### Results and words found while part 2 was built (decided 13 December 2026, built in 0.26.0)

| Now | Becomes | Where |
|---|---|---|
| the full-level output | the maximum output level | the DAC pages' words for AES17's L2 (f-1) |
| Mains hum against the full-level output / Mains hum, against the full-level output | Mains hum re maximum output level | `dac`, `noise` result powerLineReL2 (f-1) |
| Out-of-band noise, against the full-level output | Out-of-band noise re maximum output level | `oob` result oobNoiseReL2 (f-1) |
| Highest usable level | Maximum input level (DSD) | a DSD run's L1 (f-2) |
| Output at the highest usable level | Maximum output level (DSD) | a DSD run's L2 (f-2) |
| Highest usable level, for later runs | Maximum input level (DSD), for later runs | the DAC check page (f-2) |
| Response, largest departure from 997 Hz | Frequency response flatness | a converter's Stepped frequency sweep; its reference frequency in the line under the figure (f-3) |
| Noise density / Noise density at 1 kHz | Noise spectral density / Noise spectral density at 1 kHz | Noise & hum, Signal generator, Level & distortion (f-4) |
| Level, mean · first · last · lowest · highest · standard deviation · first to last · lowest to highest · highest less lowest · largest jump | RMS level, mean · first · … (all ten) | Data logging (f-5) |
| Level, peak as a sine | Level (equivalent sine) | IMD (f-6) |
| Level, peak to peak | Peak-to-peak level | Square & triangle response (f-7) |
| ±1 dB, low end / ±1 dB, high end | Lower ±1 dB point / Upper ±1 dB point | Frequency response (f-8) |
| Spread over the repeats | Repeatability | a converter's repeat card (f-9) |
| Maximum output against the rated output | Maximum output re rated output | Maximum output (f-10) |
| Output 3 dB over the maximum input level | kept | Out-of-band tests (f-11) |
| Distortion of what came back | THD, THD+N and SNR | the Signal generator's card explanation (f-12) |

By the same rule, not asked: the explanation of Frequency response's flatness card, titled "Response, lowest and
highest", is titled **Frequency response flatness**, the card's name.

#### Four names left from part 1 (decided 13 December 2026, built in 0.26.0)

| Now | Becomes | Where |
|---|---|---|
| Not graded | Not judged | a figure's chip, the Worst tile, the graph's header: a figure the limits could not judge while limits are on (p-161); not Limit checking disabled, a step's choice |
| Sequence started / one of a sequence / Sequence 1 of 3 | Batch started / one of a batch / Batch 1 of 3 | the job of several measurements only a script starts (p-162); a test sequence keeps its name |
| Sequences / Formats a sequence repeats over / Manual mode: no sequence | Sequence formats (panel and setting) / Manual mode (choice) | the DAC page and the Project page (p-163; built in 0.25.0 but for the setting's name in a message) |
| Sequence creator | Sequence editor | the sheet, its title, "About the sequence editor" (p-164) |

#### Kept as they are

“Afterwards”, “All in band”, “All the tones”, “Atten light”, “Both passes”, “Each step”, “Each tone”, “Format”, “From the spectrum”, “Fundamental (IEEE)”, “Generator safety”, “H2 – H10”, “H2 – H5”, “High level”, “High voltage”, “Impedance”, “Included”, “L dBV”, “Link light”, “Mains voltage”, “Maximum output”, “Method”, “Model or build”, “On battery”, “Other projects”, “Output & input impedance”, “R dBV”, “Range change to 0 dBV”, “Room temperature”, “Run light”, “Runs between projects”, “SMPTE low tone”, “Save a copy”, “Signal path”, “Typed”, “Version”, “Whole recording”, “Whole signal (IEC, AP)”.


## Saved, not kept (the owner, 16 December 2026; built in 0.38.0)

"Saved instead of kept. Period." Wherever the program tells a person that it stores something, or offers to (a run, a
baseline, a characterisation, a setting, a preset, a sequence, a note, a live view, the parts list), the word is
"save": "saved", "not saved", "Save", "a saved run", "saved for this analyzer". The place the runs are listed stays the
**run history**; one run in it is **a saved run**. "Keep" in its other senses stays: Keep running (the quit question),
the tone kept between runs, a step that keeps its last try, a DAC that keeps 16 bits. Words a run or the project's log
stored before 0.38.0 are shown in today's words; nothing stored is rewritten, and no member, route or value was renamed
(`kept`, `POST /api/v1/live/keep`, `keep`, `--keep` stay).

| Before | Now | Where |
|---|---|---|
| Keep | Save | live mode's button beside Stop; the parts list's button |
| Note kept with the run | Note saved with the run | a check of an older run's after-run notes |
| Capture checked, Capture verified | Check passed | the card's 384 kHz line, both parts passed (one word, passed, for the check's good result) |
| Needs a DAC attached and set up | Part 2 not run | the card's 384 kHz line, part 1 passed |
| Nothing playing, With a DAC | Part 1 of 2 (nothing playing), Part 2 of 2 (with a DAC) | the 384 kHz check's two parts, wherever they are named |
| Run with a DAC | Run part 2 (with a DAC) | the card's 384 kHz line, where part 1 has passed |
| Show the figures | View 384 kHz check results | the 384 kHz line's button, the 384 kHz check's panel |
| View the readout | View characterisation results | the card's button under the 48, 96 and 192 kHz lines, the ending's |
| Your parts | Saved loads and dividers | the bench's loads and dividers, for every project ("part" names the 384 kHz check's two parts alone) |

## The decided words (the owner, 19 December 2026; built in 0.43.0)

The owner decided these names and words, some himself and some on the advice of the two engineers he asked. Names
that programs read stay: `live` in the API, in settings and in stored runs, the `.qa403setup.json` file and its
`format`, the channel key `LR`. Words an earlier version stored are shown in today's words (`app/shown.py`); nothing
stored is rewritten. Industry terms are not renamed.

| Before | Now | Where |
|---|---|---|
| Live, live mode | Continuous, continuous mode | the run line, the graph's tag, the banners, the Guide, the help, the log |
| Live settling time | Continuous mode settling time | `thd.liveSettle` |
| Live (the analyzer's chip, connected to a real unit) | Connected | the Analyzer page |
| Presets and sharing; Preset (what it holds); Template | Templates and sharing; Template; Template name | the Project page |
| Save as a template, Export setup…, Import setup… | Save template, Export template…, Import template… | the Project page |
| setup (a project's whole settings, or one page's) | template (the whole project), preset (one page's) | the Guide, the help, messages and the log |
| LR (a figure of both channels together) | Both | cards, tables, the report and the CSV |
| Burst squashed by | Burst compression | Signal generator's recovery card |
| The two peaks | Peak asymmetry | the peaks card, its help topic |
| none found, no rounding to 16 bits shown (Word-length reduction, passed) | No rounding detected, No rounding to 16 bits detected | the DAC check's row, the run's line, the CSV |

Kept as they are, by decision: "Word-length reduction" and "Lowest THD+N". A difference between the channels is marked
"R−L"; the DAC's interchannel phase stays "L−R", because it is read left less right and marking it otherwise would
need its sign turned.

## Three-tone intermodulation (built in 0.49.0)

Industry terms, after R. Cordell's in-band three-tone test (J. Audio Eng. Soc., 1981), on the list as decided by the
owner's brief of 20 December 2026: the IMD type **Three-tone** (`imd.std`). One thing, one name: the three tones are
the lower, middle and upper tone, as Custom's two are the lower and upper, so the settings are **Lower tone
frequency** and **Upper tone frequency** (the same entries as Custom's, now also `imd.tf1` and `imd.tf3`), **Middle
tone frequency** (`imd.tf2`), **Middle tone level** and **Upper tone level** (`imd.tl2`, `imd.tl3`, in dB against the
lower tone); the results **Three-tone IMD** (every product read alone, as powers), **Second-order IMD** (f2 − f1 and
the like), **Third-order IMD** (every third-order product, the triple beats among them), **Triple beat** (f1 ± f2 ± f3
alone), and **Lower tone**, **Middle tone** and **Upper tone** for each tone's level. A product is named by its formula
in the tones' names ("f3 − f2 − f1"); f1, f2 and f3 are the lower, middle and upper tone, as the products table's note
says once.

## Three-tone for a DAC project (built in 0.50.0)

The names of 0.49.0, one thing one name, on a DAC project's Intermodulation page: the results **Three-tone IMD**,
**Second-order IMD**, **Third-order IMD**, **Triple beat**, and **Lower tone**, **Middle tone** and **Upper tone**.
One setting is added, on the DAC page: **Three-tone frequencies** (`dac.threeTones`), its choices named by the tones
themselves, **9, 10.05 and 20 kHz** (the default tones, those of the in-band three-tone test Robert Cordell proposed
in 1981, the analogue page's defaults; the window's hints say "The default tones, from Cordell's in-band
test", and the help topic Three-tone intermodulation says who he is) and **8.6, 9.725 and 19.313 kHz** (all three
below 0.45 of 44.1 kHz, the low products clear of the multiples of 50 and 60 Hz). The signal is named by its tones and
level, "9, 10.05 and 20 kHz at −1 dBFS"; its part, as the person who plays the files hears it, "Three tones". Its
spectrum is the view **Three-tone spectrum**; the run's warning for a product on the mains is the check **Products
clear of the mains**, as on an analogue run.

## Names added in 0.30.0, not yet decided

The program playing to a DAC itself added these; the two record rows are on the list (`app/ui/terms.json`, kind
`name`) as not yet decided, and the words beside them are the program's own sentences, for the owner:

- **Played to** (a converter record's row): the device this computer played the test files to itself, with sole
  use. Weighed: "Playback device" (the setting's name, kept for the setting), "Output device" (Audio MIDI Setup's).
- **Read back before the files played** (a converter record's row): each rate, format, sole use and volume the device
  read back before the files at that rate played. Weighed: "Device read-back" (but "readback" already names the
  audio-device route's own row), "Settings read back".
- **in use by another program**, **held by another program** (the Playback device list, and the refusal with the
  condition `in_use`): a device running for another program, or whose sole use another program holds. Weighed:
  Core Audio's "running somewhere" and "hog mode" (the system's terms, not a user's; the program says "sole use").
- No setting was added: **Playback device** (`dac.device`) is shown also for File playback with Playback mode
  Automatic ("This computer"), where the program has the computer's audio devices.

## Result layout (28 December 2026)

The owner's words for its two choices: "how about we give the user layout options?  The two choices can be stacked columns, and ledger."

| Name | What it is | Basis |
|---|---|---|
| Result layout | how the results on a measurement page are laid out (`resultLayout`) | plain engineering wording; "result" by rule 4 |
| Stacked columns, Ledger | its choices: the result cards in stacks; one result per row | the owner's own wording |
| Result, Left / Both, Right, Status | the ledger's column headings (the link Detail has none) | Result and Status as in the tables; the others from the picture the owner saw |
| L over R; R, the reference; L→R; R→L; The part | the ledger's column headings on a page that shows these instead of the left and right channels | the column headings of the page's own tables |

## Loop inversion (29 December 2026), not yet decided

One setting is added to Frequency response, shown while Loop gain is On. Its four names are on the list as not yet decided.

| Name | What it is | Basis |
|---|---|---|
| Loop inversion | whether the measurement includes the inversion that makes the feedback negative (`fr.loopInversion`) | plain engineering wording |
| Automatic, In the measurement, Not in the measurement | its choices: `auto`, `included`, `excluded` | plain engineering wording |

A margin's words stay: phase margin, gain margin and modulus margin. The graph's marker **Max drop** and the Detail
row **Maximum gain drop** say how far the loop gain can fall before a conditionally stable loop oscillates.

## How the terminology is kept

Renaming once is not enough: the next change can coin a new phrase or use two words for one thing. These are
built with the renaming and hold from then on.

1. **One list of names.** The names in this file are kept in one machine-readable list in the repository (each
   name, what it names, its hint, its basis). The window, the Guide, the report and the CSV take a name from where
   it is defined once, not from a copy.
2. **A test that fails on a name that is not on the list.** Every setting's label, card, check, graph and view
   name, page title, column head and state word the window can show is collected (as the wording guard already
   collects every string) and must be on the list. A new name fails the suite until it is added, and adding one
   needs its basis written beside it: the industry's term with where it was read, or the reason no such term
   exists.
3. **A test that fails on a retired phrase.** The 187 old names, and the patterns the rules exclude ("against" in
   a graph's name, "its" in a label, a label that says "input" or "output" without saying whose, a name in title
   case, a setting with no hint or a hint over 60 characters), may not appear anywhere the user reads: the window,
   the Guide, the report, the CSV's text and these documents.
4. **A new name is the owner's decision.** A change that needs a name not on the list proposes it with its basis
   in the questions issue, takes the nearest listed name meanwhile, and says so in its release note. The list
   changes only in a commit that says who decided.
5. **Every review asks.** The brief for each build and for each outside review names this file, and asks for any
   word that is new, used in two senses, or that names one thing two ways.
6. **A sweep at each release** of the names added since the last one, so that drift is caught while it is one or
   two names and not two hundred.

### Where the list is, and how a name is added

The list is `app/ui/terms.json`, read by the program (`app/terms.py`), by the window (it is loaded with the Guide) and by
the tests. Each entry gives the name, what it names (`kind`: setting, choice, panel, page, menu, state, column, view,
button, result, check, graph), the settings keys or page it is the name of (for a result, a check or a view, `codes`:
where the program identifies it, by a figure's id, a reading's key, a check's family or a view's id), its hint (a
setting's explanation, 60 characters at most; a panel's, the sentence under its title; any other's, twelve words at most),
its basis, the names it had before (`was`), and its status: `decided` (the owner's decision, with the basis it rests on), `kept`, or `not yet
decided` (a name found in the program and not yet put to the owner: it may stay as it is shown, it may not spread).
`built: false` marks a decided name not yet carried out; the window still shows its `was`.

Beside the entries, the list holds `choiceLines` (one line for each choice whose name does not say what it is, shown by the
(i) of its setting), `cards` (the sentence under the title of a card that is not a settings panel) and `rows` (the
explanation under a row that is no setting). A figure worked out for the present values, a warning and a refusal are
written where they are worked out, never in the list.

A setting's hint, and the name a choice of a setting is shown by, are taken from the list. Labels written in a page's
code are held to it by `tests/test_terms.py` (every label, choice, panel and page defined in the code, and no retired
name or excluded pattern in the Guide, the window's sentences, `docs/` or the README) and by
`tests/test_window_words.py` (every name the window shows, for both kinds of project). Results, checks and views are
collected from the presentation of every saved run (`tests/test_terms.py`) and from what the window draws, with the
graphs' titles (`tests/test_window_words.py`); a name with a figure in it ("Gain at 1 kHz") is held by its shape, and a
result qualified ("Gain matching, largest") by the name it qualifies. A name that is not on the list fails both. To add one: propose it with its basis in the questions issue; once the owner has decided, add the entry
(`status: "decided"`, `basis` saying the industry's term and where it was read, or why there is none, and `was` for any
name it replaces) in a commit that says who decided. Honest exceptions to a rule (a label that says "input" or
"output" without whose) go in the list's `exceptions`, each with its reason.

Beside the entries the list holds three more things the tests read (since 0.29.0): `retiredPhrases`, the phrases and
words an earlier version's window used, which the words guard finds wherever the window shows text; `qualifiers`,
what may follow a listed result's name ("Gain matching, largest", "THD+N at 1 kHz"), by its shape, each with why, so
that a result qualified by anything else is not held by its base name; and `unlisted`, the names a guard found that
are not on the list and wait for the owner (each with where it was found and why it is held): shown as they are,
passed, and only ever fewer, by the owner deciding them.

What the tests cannot catch is a sentence of prose that explains something in loose words; that is what the
reviews and the reading of each release's pictures are for.

## What was checked, and what was not

Each chosen term was looked up in the manuals named above. Of the 187: 51 are confirmed as a source's own wording,
43 are close to it and would be recognised, 81 are plain engineering wording, and 8 are not any product's label but
plain enough to be understood (the two "… settling time" names for the range and the rate, the three "… (equivalent
sine)" names, "Octave base", "Bandwidth reference", "Spot frequencies"). Four are the owner's own wording.

Not checked: AES17's text beyond its clause titles; the IEC standards beyond their public previews; the labels a
QA40x shows only in its running program. Whether a name reads well on its page is judged when it is built, with
pictures.

The guards, as of 0.29.0. The names test reads every state the words guard opens (each page with each saved run on
show, opened through its checks, evidence, cards' detail, every result, steps and every view of its graph, the
Guide, the dialogs and editors, the stops at the bench and the nothing-run-yet project), for both kinds of project,
and holds there every setting, choice, panel, page, column head, result, check, view and graph title as drawn (a
title built from parts, whole) to the list; a converter record's row names are held too, read where the record is
made. Not held: the report's picture titles (captions, app/plots.py), a check evidence table's column heads, and the
words a person typed (a by-hand log's sweep variable stands as "{typed}" in a name). The prose was gone through for
"reading" and "page" in the Guide, every (i) and hint, and the window's, the report's and the CSV's sentences:
result for a figure a measurement gives, acquisition for one recording analysed, sample for one point of a log,
measurement for "page" meaning one; "reading" stays in a name that holds it and for a meter's live reading. Not gone
through: docs/api.md's prose (much of it the key `readings`) and the Python messages a run stores.

## 0.56.0: the start page and all project settings (22 December 2026)

Decided by the owner on 22 December 2026: "Template is ambiguous", and "don't use "..." notation in the tool. It's too
casual". No button, link, menu item, heading or pulldown entry ends in an ellipsis since 0.56.0; the tables above give each
name as it was at the time.

| Before | Now | Where |
|---|---|---|
| Templates and sharing | Settings & sharing | the Project page |
| Template; Export template…, Import template… | All project settings; Export all project settings, Import all project settings | the Project page, the Guide, the log |
| Template name, Save template, Start from | gone | the Project page, the Projects page |
| Make the project | Create the project | the Projects page |
| Create a sequence… (on the Projects page) | Create a custom sequence | the Projects page |
| Open, Remove from recent, Open another…, Import a project (.zip)… | Browse / Open Recent Project | the Projects page, the Project page |
