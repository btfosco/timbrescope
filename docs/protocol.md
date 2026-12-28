# QA403 USB interface: what is known

> **House rule.** The program writes only registers that QuantAsylum has published; `pack_write` in `qa403/protocol.py`
> refuses every other. A register that this page describes but does not call published may be read about here, and is
> never written. Nobody writes an unpublished register on a real unit to find out what it does, and nobody enters the
> firmware-update mode.

This page is a record, kept by hand: a new fact about the hardware goes here in the same change as the code that uses
it. **Every fact carries a source key in square brackets**, such as [P] or [T]. The keys are explained below. [T] means
that it was observed on this project's own bench, on one QA403. A sentence without a key usually describes this
program.

The page mixes two kinds of fact: those of the QA40x family, from published sources, and observations on that one QA403.
Do not read an observation as a property of every unit or model. [Adding another model](#adding-another-model) says how
a second model is recorded.

Sources: **[P]** PyQa40x (QuantAsylum, MIT) · **[B]** QA40x_BareMetal (QuantAsylum) · **[A]** ASIO401 (Etienne
Dechamps; the sample-rate register came from private correspondence with QuantAsylum) · **[W]** QuantAsylum's QA40x
wiki · **[F]** QuantAsylum's forum, thread "QA40x BareMetal" (forum.quantasylum.com/t/qa40x-baremetal/769; QuantAsylum's reply of
6 Aug 2026 shows the register-9 values; its reply of Nov 2026 says what register 0 and the LINK LED do) · **[T]** a trial of 9 Nov 2026 on one unit, driving it straight over USB beside QuantAsylum's application, and the
bench checks since (`captures/` here) · **[R]** qa40x-rs
(github.com/GarageDeveloper/qa40x-rs, MIT/Apache; `doc/device-notes.md` comes from USB captures of QuantAsylum's
application) · **[TB]** tonebench (github.com/breedj/tonebench-audio-equipment-analyzer, no licence: facts only;
measurements on one QA403, firmware 60).

## Identity

- VID 0x16C0, PID 0x4E39 for the QA403 (0x4E37 for the QA402) [P][B][W]. In firmware-update (bootloader) mode the
  analyzer appears as 0x1FC9:0x0022 [W].
- High-speed USB, one configuration, interface 0, vendor class 255. Bulk endpoints 0x01/0x81 (registers), 0x02/0x82
  (samples), 0x03/0x83 (the front-panel I2S expansion port's stream, per [R]; not used here) [T][R].
- Register 0x0F, written 0xDEADBEEF then 0xCAFEBABE, resets the analyzer into that bootloader (an NXP KBOOT ROM
  bootloader) for a firmware update [R]. Never written here; the two-value unlock means a stray write can't do it.
- macOS attaches no driver and leaves the device unconfigured: select configuration 1, then claim interface 0 [T][B].

## Registers

Write: five bytes, `>BI` (register number, 32-bit big-endian value), to endpoint 0x01. Read: write the register number
with bit 7 set and value 0, then read four bytes (big-endian) from endpoint 0x81 [P][B].

| Register | Use | Source |
|---|---|---|
| 0 | scratch: write a value and read it back to check the link. Writing it is what keeps the LINK LED lit; QuantAsylum's application does it about once a second [R]. QuantAsylum confirms it [F]: any write to register 0 turns the LED on for one second, the register does nothing else, and a write with its read back should complete in tens of microseconds, so it also serves to time the USB link. On the unit tested the LED goes out a little under a second after a write, so at 1 Hz it blinks [T]: the app has the driver write it and read it back every 0.25 s from connect to close (a script that uses the driver alone chooses this with `keepalive_s`; by default there is none), during acquisitions and live streams too (`QA403.keepalive`, `transport.ping`). The driver also checks the link this way at connect, retrying once for a stale answer. | [B][R][T][F] |
| 5 | input range: the index of 0, 6, 12 … 42 dBV; 24 dBV and up put the attenuator in (Atten LED) | [P][B][T] |
| 6 | output range: 0, 1, 2, 3 = −12, −2, +8, +18 dBV | [P][B] |
| 8 | streaming: 5 starts it (and lights the RUN LED), 0 stops it | [P][B] |
| 9 | sample rate: 0, 1, 2 = 48, 96, 192 kHz. 3 = 384 kHz [F] works for recording only, with the noise floor of the other rates in the audio band [TB] (`docs/bench-log.md`, 22 November 2026); its rate is nominal, as every setting's is: timed by the arrival of each block, the line fitted to the earliest arrivals, every rate read within 8.6 to 9.2 parts per million of the computer's clock on the unit tested (`docs/bench-log.md`, 22 November 2026). The 382.7 kHz this note once gave came from timing whole calls, which reads up to 1 % low (the same log). Played at 384 kHz the DAC gives garbage whose near-DC content cycled the output protection relay about once a second until a power cycle [TB][A]. QuantAsylum's application greys it out; a reply in the same forum thread (Nov 2026) says the application enables it, ADC only, when started as `QA40x.exe -384k`. Here it is built as capture only and offered only for an analyzer whose own 384 kHz check has passed (`app/check384.py`, since 0.34.0). On any other analyzer, only that check itself writes 3, or a script that gives the driver `capture_384=True`. | [A][P][F][TB], `docs/bench-log.md` |
| 0x0D | calibration page select (0x10) | [P] |
| 0x19 | calibration data: 128 reads in a row return the 512-byte page | [P] |

Status registers, read-only (from [R]'s captures of QuantAsylum's application, which polls them; read here, never written):

| Register | Reads | On the unit tested [T] |
|---|---|---|
| 0x10 | firmware build | 60 |
| 0x11 | USB supply, mV | 4950 |
| 0x12 | USB current, mA | 790 |
| 0x16 | board temperature, tenths of a degree C | 250 (25.0 °C) |
| 0x1D | the serial number's hex digits | for example 0x1234ABCD = "1234_ABCD", as the USB serial string |

[R] also lists 0x0A (front-panel I2S on/off; QuantAsylum's application writes 0 at connect), 0x0B (I2S width),
0x13 (isolated-rail current; a constant 0x1212 on a QA403 [TB]), 0x14/0x15 (a firmware trace buffer and its length),
0x1B/0x1C (constant capability words) and 0x1E (stream status). None of them is touched here.

Not known: overload flags. On the older QA401, writing register 7 = 3 at intervals "seems to keep the Link LED on
during streaming" [A]; nothing uses register 7 on the QA40x, where the LINK LED follows register 0 instead [R]. Read
once on 10 Nov 2026, register 7 held 0 [T]. Unpublished registers are not written (README, Safety). The sentence about
the QA401 is an observation quoted from another project. It is not a published specification, and it gives no permission
to write register 7 on any model.

ASIO401's reset writes 8 = 0, then 5, 6 and 9, then waits 50 ms, because otherwise "the hardware 'skips past' the zero
state" [A].

Registers 5, 6, 8 and 9 read back the value last written (`scripts/hw_check.py`, 9 Nov 2026) [T]. The driver
therefore writes the sample rate only when it changes, since writing it resets the converters.

## Calibration page

512 bytes, little-endian. ADC entries for 0 … 42 dBV at offsets 24 + 12·i; DAC entries for −12, −2, +8, +18 dBV at
120 + 12·i. Each entry is left then right, six bytes each: int16 level (equal to the range's name) and float32
correction in dB [P][T]. On the unit tested the ADC corrections are +9.38 to +9.77 dB and the DAC corrections −1.05 to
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
  the unit tested the two factors differ by 0.003 dB, so it makes no measurable difference.)
- **Continuous streaming** works the same way with no end: the analyzer streams for as long as writes keep coming,
  each with its read. Tested 10 Nov 2026 with the outputs silent (`scripts/live_check.py`, captures/2026-11-10_live_check):
  10 s at each rate with 5, 10 and 19 transfers in flight at 48, 96 and 192 kHz (at least 0.2 s of output queued),
  no gaps: 15, 29 and 57 consecutive 32k blocks, and the data arrived at 48 001.9, 96 005.0 and 192 005.9 frames per
  second of the Mac's clock (about 40, 52 and 31 ppm fast: the two crystals; one lost 2048-frame chunk would show as −0.4 %).
  No output-queue underruns. Ranges and the sample rate are written only with the stream stopped, as for single
  acquisitions: a live session stops and restarts the stream to change a range [T]. Register 0 is the exception (see
  "Register traffic during an acquisition" below).
  Since 0.67.0 a listening run (Switching transients) keeps 0.8 s of output queued: 19, 38 and 75 transfers in flight at
  48, 96 and 192 kHz, each with a timeout of 1.6 s (1 s otherwise). If the computer refuses a transfer after the usual
  5, 10 or 19 have been queued, the stream goes on with those already queued, and never has more in flight from then on. A
  refusal because the analyzer was unplugged is an error, as at any other time. At the end, the queued output (silence)
  plays out, as in every continuous stream; it is not cancelled, unless the stream ended with an error or the output has
  not played out within 2 s. A transfer that has not come back 2 s after it was
  cancelled is reported, but the driver does not recover from it. Its recovery (stop the stream, then drain both IN
  endpoints) runs only when the analyzer is opened.
  Two more things are new since 0.67.0 in every continuous stream. An input transfer counts as in flight until its data has
  arrived, so the next pair of transfers waits for it (before, only the output transfers were counted). And if the
  connection is closed while the stream is still running, the driver ends the stream first. If the stream has not ended after
  8 s (9 s in a listening run), the driver writes no register and leaves the connection open, and the connection is closed
  when the stream ends. If the app quits before that, the analyzer may go on streaming until it is opened again, when the
  recovery stops it. None of this has been tried on a real analyzer.
- **Single acquisitions** (sweeps, single tones, the captures of a DAC run) keep 0.2 s of output queued since 0.69.0, whether
  they play or only record: 5, 10 and 19 transfers in flight at 48, 96 and 192 kHz, as in a continuous stream. Before, it was
  5 at every rate, which is 107 ms at 96 kHz and 53 ms at 192 kHz. At 384 kHz it was 38 already. The timeout of a transfer
  is still 1 s. If the computer refuses a transfer, the acquisition fails, as before. A stop cancels everything that is
  queued, as before. That is now up to 19 output transfers at 192 kHz instead of 5.
  The driver notes when it queues each transfer and when its data arrives. If the queue was empty when a transfer was
  queued, or if every later transfer arrives late by the same amount, frames may be missing. The acquisition is then
  repeated once, unless the first recording overloaded or the measurement would have stopped because of it. The analyzer
  can therefore get the same signal twice in a row. Some recordings are never repeated: those that measure what happens
  right after a change, pairs that follow each other without a pause, and a DAC's test files and DSD signals
  (`qa403/acquisitions.py`; the list is in [changes.md](changes.md), under "Not repeated").
  - An empty queue counts as a possible loss, also at the start and at the end of a recording, unless everything that may
    be missing lies in the part that is thrown away. The queue counts as
    empty if a transfer was queued more than 0.25 ms after the one before it must have finished. (USB ends a transfer only
    every 0.125 ms, and the driver notes the time just after it has queued one: 0.25 ms covers both.) To work out when a
    transfer must have finished, the driver uses the rate at which the analyzer's transfers arrive, if that rate is within
    250 ppm of the computer's clock.
  - If the first arrivals are all late by the same amount, either the analyzer started late or the computer noticed the
    arrivals late. The driver assumes a late start only after 0.25 s of even arrivals. Until then, if a transfer is queued
    half a transfer or more after the earlier ones should have finished, frames may be missing. The driver then reports the
    largest possible loss.
  - At the end, transfers that only arrive late do not count, because a busy computer has the same effect.
  - At the start, a steady delay that begins within the first five transfers counts only if it is at least half a transfer
    plus 1 ms long (6.3 ms at 192 kHz) and begins in the part that the measurement uses. A shorter one, or one that begins in
    the part that is thrown away, does not count if the queue was never empty, because it is not known how evenly the first
    transfers of a real analyzer arrive.
  - The time at which a transfer was queued is noted after the driver has handed over both the output and the input
    transfer.
  - The thread that reads the transfers asks macOS for a higher quality of service, as in a continuous stream.
  - After a stop the driver waits up to 2 s for the cancelled transfers, tells the analyzer to stop streaming, and waits up to
    0.5 s more for those still missing. If some have not come back by then, nothing more is played or recorded on that
    connection. Disconnect the analyzer, then connect it again. Before 0.69.0 the driver went on in that case. Only this
    refusal and the extra 0.5 s are new for a real analyzer. If the transfers come back within 2 s, a stop works as before.

  None of this has been tried on a real analyzer.

## Balanced and unbalanced

There is no mode to set: the hardware is differential on both sides. Sources: **[N]** QuantAsylum's QA40x User Manual (rev 1.20) and QA403 Product Sheet (rev H),
and **[W]**.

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
  either way. Tested on the bench both ways. The consequence for comparing figures: this package's 0 dBV on a balanced
  output is QuantAsylum's −6 dBV, the same voltage at the device.

## Behaviour to design around

- **Into 0 dBV from an attenuated range:** switching the input straight from +24 … +42 dBV to 0 dBV gives, about a
  second later, a burst of about −21 dBV on both inputs, with the noise about 10 dB high before it. It is timed from
  the range change, not from streaming or the sample-rate register. Into 0 dBV from +6, +12 or +18 after a second
  there: no burst. But +42 → +6 → 0 with only a register read (about a millisecond) at +6 bursts too; 50 ms at +6
  does not, and neither does waiting 2.5 s. The driver keeps at least 100 ms between the attenuator coming out and
  0 dBV [T].
- **The attenuator's release is prompt on the unit tested.** [TB] measured readings "exactly 24 dB low" for about 1.05 s after
  leaving +24 … +42 dBV on their QA403. Checked here with a tone playing from the moment of the range write
  (`scripts/settling_checks.py attenuator`, which needs `--by` and `--out`; `captures/2026-11-10_settling_checks`): 42 → 6, 42 → 0 via +6, 30 → 18
  and 12 → 6 all read within 0.1 dB of the final level from the first 50 ms window on [T]. No extra wait is needed.
- **A low corner near 0.3 Hz, and edges of 12 µs:** on the balanced loopback a 50 Hz square sags 1.91 % over each
  flat top at 48 and 192 kHz alike (`scripts/wave_check.py`, `captures/2026-11-10_wave_hw`): a first-order corner at
  0.31 Hz somewhere in the outputs or inputs, not DC coupling end to end. A device's tilt at 50 Hz reads on top of it.
  Edges: the app's band-limited square (Gaussian, −3 dB at 0.15 × the rate) comes back with a 10–90 % rise of
  47.05 µs at 48 kHz (the stimulus's own: 47.07 µs) and 11.93 µs at 192 kHz (11.77 µs): the analyzer itself adds
  about 0.16 µs at 192 kHz, no overshoot (0.04 %) and no ringing [T].
- **DC settling:** after an input-range change the DC offset settles with a time constant of about 0.6 s (the right
  input ends near +9 mV). Most of it lies below 20 Hz [T].
- **Sample-rate changes** reset the converters: QuantAsylum's application gives a click on the outputs and DC settling
  for a second or two [N]. They also leave the converters' clock re-locking, in small steps of
  sampling phase (20.3 ns [TB]), for up to about 40 s. Meanwhile a tone grows a skirt of noise and THD+N reads high;
  THD doesn't change. Measured on a 0 dBV 1 kHz loopback (`scripts/settling_checks.py relock`): THD+N −94.9 dB at
  once, −107.5 dB from 12 s at 96 kHz; settled from 20 s at 192 kHz (−96.4 dB at 12–16 s); −92.9 dB at once and
  −100 to −102 dB until 32 s at 48 kHz, −107.6 dB from 36 s [T]. Settled, all three rates read the same −107.5 dB: the
  earlier "THD+N −97.5 / −94.8 dB at 96 / 192 kHz" came from measuring 6 and 4 s after the change. The driver records
  when it changed the rate and acquisitions wait `relock_s`. In the app this is "Sample-rate settling time". Its default,
  Measured, waits 45 s until this analyzer's settling has been timed at that rate, then 1.5 times the time measured, and
  never less than 45 s (`relock_wait` in `app/baseline.py`).
- **Register 8 outlives its host** [TB]: a program that dies mid-acquisition leaves the analyzer streaming, and only a
  power cycle stopped it in their tests, for QuantAsylum's application too. At open the transport writes 8 = 0 and
  drains both IN endpoints (sample data, a stale register answer) before the link check [TB][R].
- **Register traffic during an acquisition:** [TB] saw register traffic while sample transfers were in flight hang a
  transfer until a power cycle; [R] traced its own such failure to undrained cancelled transfers, and says
  QuantAsylum's application does write register 0 during measurements. Tested here (`scripts/link_checks.py`,
  `captures/2026-11-10_link_checks*`): pinging register 0 every 0.25 s through a 22 s single acquisition and 50 s of
  live streaming, at 48 and 192 kHz, lost no sample (largest phase step of a 1 kHz tone 0.0001 deg at 48 kHz; at
  192 kHz 0.0072 deg, one clock re-lock step, where a lost sample is 1.88 deg), dropped no block, had no underrun, and
  the analyzer answered afterwards [T]. During a single acquisition only register 0 is touched; during a live stream
  the keepalive also reads the status registers (0x11, 0x12, 0x16: USB supply, current, temperature) once a second,
  as it did in the live runs above. One lock serialises register exchanges. A ping that fails during a single
  acquisition stops its pinging until that acquisition ends; one that fails during a live stream stops the keepalive's
  until that live session ends (the next one pings again).
- **Hum on one output leg:** used unbalanced (OUT+ alone against the shell), an output of the unit tested carries a line
  at the mains frequency of about half a microvolt: −122 dBV in an unbalanced loopback (OUT L+ straight to IN L+,
  IN L− terminated; 180 Hz at −129 dBV, 120 Hz at −142 dBV), 40 dB over the noise in its bin, where a balanced
  loopback reads −140 dBV for all of its hum. It is common to the two legs of an output, so a balanced connection
  cancels it. Different leads, a wire between the grounds, and a powered USB hub in place of the computer's own port changed nothing. It matters only to something with a
  great deal of gain at 60 Hz on an unbalanced input: a phono stage turned it into −65 dBV at its output. An
  attenuator between the analyzer and such an input takes it down with the signal, and the level is set that much
  higher. So it is not the computer's 5 V supply [T].
  It is not simply made in the output stage either. On a bench with no earth anywhere (the computer and the phono
  stage's supply on two-pin plugs, the analyzer isolated from the computer) the line read −60.2 / −60.6 dBV at the
  stage's output; an earth wire on one of the analyzer's shells raised it to −48.2 / −50.9 dBV, and on the stage's
  ground post instead to −54.5 / −47.9 dBV, with 180 Hz up by 23 to 28 dB each time and the channels no longer
  alike (`captures/2026-11-13_phono_hum_earth`). It moves with where current can flow in the grounds and is least
  with everything floating, and its harmonics are the odd ones, as mains voltage coupled through a small capacitance
  gives. That reads as the leakage of unearthed supplies returning through the signal grounds, in series with an
  unbalanced input; which supply leads, and what the −122 dBV of a cable-only loopback is made of, is not known [T].
- **Third harmonic:** about 3 dB lower through this path than through QuantAsylum's application (−124.5 against
  −121.6 dBc). The THD arithmetic of 9 Nov 2026 reproduced the application's to 0.1 dB on the application's own samples
  (the arithmetic since takes the floor off each harmonic; "Every harmonic bin" reads as the application does), so the
  difference is in the signal; the cause is not known [T].
- **Front-panel LEDs:** RUN follows register 8 [B]; Atten follows the input range [T]; Link stays on "if the
  application is running" [W], because the application writes register 0 about once a second [R]; each write lights it for one second [F]. Until 10 Nov 2026
  this code never wrote register 0, and Link never lit; the keepalive now does it.
- **One owner at a time:** either QuantAsylum's application (or a virtual machine holding the device) or this code.

## Adding another model

Another analyzer model gets a page of its own, `docs/protocol-<model>.md`. Do not add its facts to the tables above:
the same register number can mean something else on another model.

The new page holds:

- **Sources**, with the same keys as this page where the source is the same, and new keys for new sources. Say for each
  whether it is the vendor's own publication, another project (with its licence), or an observation on a bench.
- **Identity**: USB vendor and product numbers, configuration, interface, endpoints, and how the firmware-update mode
  looks on USB, so that the program can keep away from it.
- **A register table of its own.** For each register: its use, whether it is published, and the source. The list of
  registers that the driver may write comes from the published ones only.
- **The calibration layout**, and the scaling between samples and volts, with the order of the channels.
- **The input and output ranges**, where an attenuator comes in, the electrical limits, and the state that is safe at
  rest. The limits come from the maker's documents.
- **The sample rates**, the delay from output to input, and the settling after a change of range or rate.
- **Unknowns, listed as unknowns.** An empty place in the table is better than a value taken over from the QA403.
- **Bench evidence**: the date, the firmware, the wiring, what was run and what it showed, without the serial number.

A fact that is proven for both models stays on one page, and the other page links to it.

Where the code assumes a QA403 is listed in [architecture.md](architecture.md#where-a-qa403-is-assumed). What a new model
must show to be accepted is in [CONTRIBUTING.md](../CONTRIBUTING.md#what-a-change-must-show-to-be-accepted).
