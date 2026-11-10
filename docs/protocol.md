# QA403 USB interface: what is known

Sources: **[P]** PyQa40x (QuantAsylum, MIT) · **[B]** QA40x_BareMetal (QuantAsylum) · **[A]** ASIO401 (Etienne
Dechamps; the sample-rate register came from private correspondence with QuantAsylum) · **[W]** QuantAsylum's QA40x
wiki · **[F]** QuantAsylum's forum, thread "QA40x BareMetal" (forum.quantasylum.com/t/qa40x-baremetal/769; Matt's reply of
6 Aug 2026 shows the register-9 values) · **[T]** our trial, 9 Nov 2026 (tube-bench `scripts/qa403_usb_trial.py`,
`captures/2026-11-09_qa403_usb_trial/summary.txt`), unit serial 1234_ABCD.

## Identity

- VID 0x16C0, PID 0x4E39 for the QA403 (0x4E37 for the QA402) [P][B][W]. In firmware-update (bootloader) mode the
  analyzer appears as 0x1FC9:0x0022 [W].
- High-speed USB, one configuration, interface 0, vendor class 255. Bulk endpoints 0x01/0x81 (registers), 0x02/0x82
  (samples), 0x03/0x83 (not used by any published code) [T].
- macOS attaches no driver and leaves the device unconfigured: select configuration 1, then claim interface 0 [T][B].

## Registers

Write: five bytes, `>BI` (register number, 32-bit big-endian value), to endpoint 0x01. Read: write the register number
with bit 7 set and value 0, then read four bytes (big-endian) from endpoint 0x81 [P][B].

| Register | Use | Source |
|---|---|---|
| 0 | scratch: write a value and read it back to check the link | [B] |
| 5 | input range: the index of 0, 6, 12 … 42 dBV; 24 dBV and up put the attenuator in (Atten LED) | [P][B][T] |
| 6 | output range: 0, 1, 2, 3 = −12, −2, +8, +18 dBV | [P][B] |
| 8 | streaming: 5 starts it (and lights the RUN LED), 0 stops it | [P][B] |
| 9 | sample rate: 0, 1, 2 = 48, 96, 192 kHz; QuantAsylum's code also has 3 = 384 kHz, without saying which models take it [F] (not used here) | [A][P][F] |
| 0x0D | calibration page select (0x10) | [P] |
| 0x19 | calibration data: 128 reads in a row return the 512-byte page | [P] |

Not known for the QA403: the Link LED, the firmware version, overload flags. On the older QA401, QuantAsylum told the
ASIO401 author that writing register 7 = 3 at intervals "seems to keep the Link LED on during streaming" [A]; nothing
published says the same for the QA403, and the QA401's register map differs. Unpublished registers are not written
(README, Safety).

ASIO401's reset writes 8 = 0, then 5, 6 and 9, then waits 50 ms, because otherwise "the hardware 'skips past' the zero
state" [A].

Registers 5, 6, 8 and 9 read back the value last written (`scripts/hw_check.py`, 9 Nov 2026) [T]. The driver
therefore writes the sample rate only when it changes, since writing it resets the converters.

## Calibration page

512 bytes, little-endian. ADC entries for 0 … 42 dBV at offsets 24 + 12·i; DAC entries for −12, −2, +8, +18 dBV at
120 + 12·i. Each entry is left then right, six bytes each: int16 level (equal to the range's name) and float32
correction in dB [P][T]. On this unit the ADC corrections are +9.38 to +9.77 dB and the DAC corrections −1.05 to
−1.30 dB; left and right DAC factors differ by 0.003 dB at most [T].

## Streaming

- Samples are interleaved 32-bit little-endian signed integers, two channels, in both directions on 0x02/0x82 [P][A].
- PyQa40x sends 16 KB transfers (2048 stereo frames), keeps up to five in flight, and posts one 16 KB read per write;
  the total length is then a multiple of 2048 frames [P].
- The QA403 starts only once its internal queue (1024 frames) is full, and writes need a granularity of 64 frames
  (both measured by ASIO401) [A].
- Output slot 0 drives OUT R and slot 1 drives OUT L [P][T].
- Output-to-input latency: 46 frames at 48 kHz, 1.0 ms [T].
- Scaling [P]: DAC fraction = volts · 10^(−(range + 3)/20) · 10^(cal/20); ADC volts = raw / (2³¹ − 1) · 10^(cal/20) ·
  10^((range − 6)/20), with ranges in dBV. A 0 dBV tone looped back through this scaling reads −0.008 dBV, against
  −0.019 dBV in QuantAsylum's application [T]. (PyQa40x applies the left DAC factor to slot 0, that is to OUT R; on
  this unit the two factors differ by 0.003 dB, so it makes no measurable difference.)
- **Continuous streaming** works the same way with no end: the analyzer streams for as long as writes keep coming,
  each with its read. Tested 10 Nov 2026 with the outputs silent (`scripts/live_check.py`, captures/2026-11-10_live_check):
  10 s at each rate with 5, 10 and 19 transfers in flight at 48, 96 and 192 kHz (at least 0.2 s of output queued),
  no gaps: 15, 29 and 57 consecutive 32k blocks, and the data arrived at 48 001.9, 96 005.0 and 192 005.9 frames per
  second of the Mac's clock (+40 ppm at every rate: the two crystals; one lost 2048-frame chunk would show as −0.4 %).
  No output-queue underruns. Registers are written only with the stream stopped, as for single acquisitions: a live
  session stops and restarts the stream to change a range [T].

## Balanced and unbalanced

There is no mode to set: the hardware is differential on both sides. Sources: **[N]** tube-bench
`docs/instruments/QA403_Operating_Notes_v1.md`, and **[W]**.

- **Inputs:** two differential pairs. Each input reads IN+ minus IN−; "unbalanced" means a terminator (or shorting
  cap) on IN−, which QuantAsylum asks for so the open input doesn't pick up noise [W][N]. 100 kΩ single-ended, 200 kΩ
  balanced. AC-coupled: 4.7 µF in series, then 470 Ω, then a 100 kΩ divider, corner about 0.4 Hz [N]. That corner
  accounts for the +0.9° phase lead measured at 20 Hz, and its time constant (about 0.5 s) matches the DC settling
  after a range change [T].
- **Outputs:** two differential pairs, DC-coupled, 100 Ω per leg. OUT+ and OUT− are driven 180° apart, so 0 dBV on
  the generator is 1 V RMS on OUT+ but 2 V RMS across OUT+ and OUT−: "balanced connections will be 6 dB louder"
  [W][N]. Full scale 8 V RMS (+18 dBV) per leg, +24 dBV balanced; minimum load 200 Ω, preferably over 1 kΩ; never put a
  terminator on an output [N][W]. For XLR: OUT+ to pin 2, OUT− to pin 3, the BNC shells to pin 1 [W].
- **In this package:** levels and the ceiling are the voltage at the device; `arm(..., output="balanced")` halves
  each leg. The input wiring is a label on recordings (`input_wiring`); the reading is the same differential voltage
  either way. Tested on the bench so far: unbalanced only.

## Behaviour to design around

- **Into 0 dBV from an attenuated range:** switching the input straight from +24 … +42 dBV to 0 dBV gives, about a
  second later, a burst of about −21 dBV on both inputs, with the noise about 10 dB high before it. It is timed from
  the range change, not from streaming or the sample-rate register. Into 0 dBV from +6, +12 or +18 after a second
  there: no burst. But +42 → +6 → 0 with only a register read (about a millisecond) at +6 bursts too; 50 ms at +6
  does not, and neither does waiting 2.5 s. The driver keeps at least 100 ms between the attenuator coming out and
  0 dBV [T].
- **DC settling:** after an input-range change the DC offset settles with a time constant of about 0.6 s (the right
  input ends near +9 mV). Most of it lies below 20 Hz [T].
- **Sample-rate changes** reset the converters: QuantAsylum's application gives a click on the outputs and DC settling
  for a second or two (tube-bench QA403 notes).
- **Third harmonic:** about 3 dB lower through this path than through QuantAsylum's application (−124.5 against
  −121.6 dBc). Our THD arithmetic reproduces the application's to 0.1 dB on the application's own samples, so the
  difference is in the signal; the cause is not known [T].
- **Front-panel LEDs:** RUN follows register 8 [B]; Atten follows the input range [T]; Link never lit in the trial, nor in
  the app (10 Nov). QuantAsylum's wiki says Link stays on "if the application is running" [W]: something the
  application does, not yet known.
- **One owner at a time:** either QuantAsylum's application (or a Parallels VM holding the device) or this code.
