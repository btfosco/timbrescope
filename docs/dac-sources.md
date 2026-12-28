# Sources cited in the DAC code

This page is a reference for contributors: look up here what a citation in a comment means. It is kept by hand.
`tests/test_fix_docs-dac-sources-md_index.py` and `tests/test_fix_dac-meas-lowlevel_source_names.py` check parts of it.
None of the sources is in the repository.

The comments and docstrings of the DAC measurements cite where each measurement and technique comes from. A
citation is a key from this page in square brackets, followed by the place in the source: a clause, section,
equation, table, figure or page. For example `[AES17 6.3.5]`, `[BS.468-4 Table 1]`, `[Heinzel 2002, eq. 23]`,
`[Dunn AN-5 p. 98]`.

Where a method is the program's own, the comment says so and cites the design specification instead. A
standard or paper is cited only where the code follows it; where the code departs from the source, the comment
says how.

A few papers are not cited by key but named in the prose of a comment, by author and AES paper number, for example
"Harpe, Reefman and Janssen, AES paper 5845, 2003, §3.1". Their rows say so, and count those mentions instead.

The last column counts the citations in the code (the number in brackets), most first, as they stood on
25 November 2026. The code has grown since: use the column to find a file, not as a present count.

## Standards and format specifications

| Key | Source | Cited in |
|---|---|---|
| AES17 | AES17-2020, AES standard method for digital audio engineering: Measurement of digital audio equipment | `dac/meas/aes17.py` (182), `dac/meas/aes17more.py` (170), `app/dacsource.py` (69), `dac/filters.py` (34), `dac/meas/dsd.py` (28), `dac/meas/checks.py` (26), and 41 more files; the tests (338) |
| BS.468-4 | ITU-R BS.468-4, Measurement of audio-frequency noise voltage level in sound broadcasting (1986) | `dac/meas/spectra.py` (5), `dac/filters.py` (4), `dac/meas/aes17.py` (3), `dac/checkvalues.py` (2), `qa403/measure.py` (2), `app/dacsource.py` (1), and 1 more files; the tests (6) |
| DoP 1.1 | DoP open Standard: Method for transferring DSD Audio over PCM Frames, version 1.1 (2012) | `dac/files/dop.py` (15), `dac/dsd/render.py` (8), `dac/sink/base.py` (6), `dac/thresholds.py` (6), `app/settings.py` (3), `dac/sim/dac.py` (3), and 11 more files; the tests (22) |
| DSF 1.01 | Sony, DSF File Format Specification, version 1.01 (2005) | `dac/files/dsf.py` (10), `dac/files/__init__.py` (1), `dac/files/dop.py` (1), `dac/sink/files.py` (1); the tests (3) |
| DSDIFF 1.5 | Philips, Direct Stream Digital Interchange File Format, version 1.5 (2004), and its Recommended usage | `dac/files/dsdiff.py` (16), `dac/dsd/render.py` (3), `dac/files/__init__.py` (2), `dac/files/dop.py` (2), `dac/sink/files.py` (2), `dac/files/dsf.py` (1), and 3 more files; the tests (9) |
| SA-CD Part 2 | Super Audio CD System Description, Part 2, Audio Specification, version 2.0 (2004): annexes D and E, the part the code uses | `dac/dsd/figures.py` (22), `dac/meas/dsd.py` (13), `dac/sim/dac.py` (8), `dac/thresholds.py` (7), `dac/pathcheck.py` (4), `dac/dsd/render.py` (3), and 10 more files; the tests (38) |

## Measurement references

| Key | Source | Cited in |
|---|---|---|
| Heinzel 2002 | Heinzel, Rüdiger and Schilling, Spectrum and spectral density estimation by the Discrete Fourier transform (DFT), including a comprehensive list of window functions and some new flat-top windows | `qa403/measure.py` (32), `dac/spectra.py` (24), `dac/meas/spectra.py` (5), `dac/clock/turnback.py` (4), `dac/dsd/figures.py` (4), `app/characterise.py` (3), and 14 more files; the tests (30) |
| Dunn AN-5 | Julian Dunn, Measurement Techniques for Digital Audio, Audio Precision Application Note 5. Pages are cited as printed (the printed page is the PDF's page less 7) | `dac/meas/spectra.py` (52), `dac/meas/lowlevel.py` (38), `dac/signals/exact.py` (17), `dac/checkvalues.py` (11), `dac/meas/aes17.py` (10), `app/dacsource.py` (8), and 15 more files; the tests (71) |
| Dunn & Dennis 1994 | The Diagnosis and Solution of Jitter-Related Problems in Digital Audio Systems, AES preprint 3868 | `dac/meas/lowlevel.py` (11), `dac/signals/exact.py` (4), `app/dacsource.py` (1), `dac/assent.py` (1), `dac/checkvalues.py` (1); the tests (14) |
| Dunn 1992 | Jitter: Specification and Assessment in Digital Audio Equipment, AES preprint 3361 | `dac/meas/lowlevel.py` (3), `dac/checkvalues.py` (2), `dac/clock/fit.py` (1), `dac/sim/dac.py` (1); the tests (4) |
| AP 2700 | Audio Precision, 2700 Series User's Manual (2019). Pages are cited as printed (the printed page is the PDF's page less 30) | `dac/signals/exact.py` (13), `dac/meas/lowlevel.py` (9), `dac/meas/checks.py` (6), `app/dacsource.py` (5), `dac/meas/spectra.py` (4), `dac/signals/tones.py` (3), and 8 more files; the tests (3) |
| TI SLAA114 | Neesgaard, Digital Audio Measurements, Texas Instruments SLAA114 (2001) | `dac/meas/checks.py` (6), `dac/meas/spectra.py` (2) |
| MT-013 | Kester, Evaluating High Speed DAC Performance, Analog Devices tutorial MT-013 (2008) | `dac/signals/exact.py` (3), `app/dacsource.py` (2); the tests (2) |
| QA403 sheet | QuantAsylum, QA403 Product Sheet, revision H (2022) | `app/characterise.py` (3), `dac/thresholds.py` (2), `app/settings.py` (1), `dac/checkvalues.py` (1), `dac/meas/lowlevel.py` (1) |

## The 1-bit modulator

| Key | Source | Cited in |
|---|---|---|
| Lipshitz & Vanderkooy 2001 | Why 1-Bit Sigma-Delta Conversion is Unsuitable for High-Quality Applications, AES paper 5395 | `dac/dsd/reference.py` (6), `dac/dsd/referees.py` (4), `dac/dsd/profiles.py` (3), `dac/dsd/checks.py` (2), `dac/dsd/patterns.py` (2), `dac/checkvalues.py` (1), and 2 more files; the tests (9) |
| Lipshitz & Vanderkooy 2000 | Why Professional 1-Bit Sigma-Delta Conversion is a Bad Idea, AES preprint 5188 | not cited by key (background reading for the design) |
| Reiss 2008 | Understanding Sigma-Delta Modulation: The Solved and Unsolved Issues, J. Audio Eng. Soc. vol. 56 no. 1/2 | `dac/dsd/checks.py` (6), `dac/dsd/ntf.py` (5), `dac/dsd/reference.py` (4), `dac/dsd/profiles.py` (2), `dac/dsd/render.py` (2), `dac/dsd/referees.py` (1), and 1 more files; the tests (11) |
| Reefman & Janssen 2004 | One-bit Audio: An Overview, J. Audio Eng. Soc. vol. 52 no. 3, and the report version | `dac/dsd/profiles.py` (3), `dac/dsd/reference.py` (3), `dac/dsd/render.py` (1); the tests (1) |
| Reiss & Sandler 2004 | The Harmonic Content of a Limit Cycle in a DSD Bitstream, AES paper 6092 | `dac/dsd/checks.py` (3) |
| Reiss & Sandler 2003 | They Exist: Limit Cycles in High Order Sigma Delta Modulators, AES paper 5832 | not cited by key (background reading for the design) |
| Reefman et al. 2003 | Stability Analysis of Limit Cycles in High Order Sigma Delta Modulators, AES paper 5936 | `dac/dsd/checks.py` (1), `dac/dsd/ntf.py` (1), `dac/dsd/patterns.py` (1) |
| Reefman & Janssen 2002 | DC Analysis of High Order Sigma Delta Modulators, AES paper 5693 | `dac/dsd/checks.py` (1) |
| Norsworthy & Rich 1993 | Idle Channel Tones and Dithering in Delta-Sigma Modulators, AES preprint 3711 | `dac/meas/lowlevel.py` (11), `dac/signals/exact.py` (5), `dac/dsd/checks.py` (2), `dac/dsd/profiles.py` (1); the tests (5) |
| Perez Gonzalez & Reiss 2007 | Idle Tone Behavior in Sigma Delta Modulation, AES paper 7108 | not cited by key in the code; named with its paper number in `dac/dsd/patterns.py` (1), `dac/dsd/checks.py` (1); the tests (2) |
| Reefman & Nuijten 2001 | Why Direct Stream Digital is the best choice as a digital audio format, AES paper 5396 | not cited by key; named with its paper number in `dac/dsd/profiles.py` (2), `dac/dsd/checks.py` (1), `dac/dsd/figures.py` (1), `dac/dsd/reference.py` (1) |
| Angus 2002 | The Effect of Idle Tone Structure on Effective Dither in Delta-Sigma Modulation Systems: Part 2, AES paper 5692 | not cited by key; named with its paper number in `dac/dsd/checks.py` (2); the tests (2) |
| Harpe et al. 2003 | Harpe, Reefman and Janssen, Efficient Trellis-type Sigma Delta Modulator, AES paper 5845. One of the papers on the search-based (trellis) modulators, whose building was put off; the code takes its model of the in-band noise from it | not cited by key; named with its paper number in `dac/dsd/checks.py` (4); the tests (1) |
| Hawksford 2003 | Parametrically Controlled Noise Shaping in Variable State-Step-Back Pseudo-Trellis SDM, AES paper 5877. One of the papers on the search-based (trellis) modulators, whose building was put off; the code follows its averaging over dither seeds | not cited by key; named with its paper number in `dac/dsd/figures.py` (2) |
| Heeb et al. 2016 | Heeb, Leidi, Frei and Lavanchy, Low Complexity, Software Based, High Rate DSD Modulator Using Vector Quantification, AES paper 9489. One of the papers on the search-based (trellis) modulators, whose building was put off; the code cites its Table 1 for the choice of rates | not cited by key; named with its paper number in `dac/dsd/profiles.py` (1) |
| Vanderkooy & Lipshitz I to IV | Towards a Better Understanding of 1-Bit Sigma-Delta Modulators, parts 1 to 4, AES papers 5398, 5477, 5620, 6093 | `dac/dsd/checks.py` (12), `dac/dsd/patterns.py` (4), `dac/dsd/profiles.py` (3), `dac/dsd/ntf.py` (2), `dac/dsd/reference.py` (2), `dac/meas/dsd.py` (2), and 1 more files; the tests (6) |
| Gerzon & Craven 1989 | Optimal Noise Shaping and Dither of Digital Signals, AES preprint 2822 | `dac/dsd/checks.py` (2), `dac/dsd/ntf.py` (2), `dac/dsd/profiles.py` (1); the tests (2) |
| Angus 2001 | Achieving Effective Dither in Delta-Sigma Modulation Systems, AES paper 5393 | not cited by key (background reading for the design) |

## The program's own documents

| Form | What it cites |
|---|---|
| `[design 7.3]`, `[design Appendix B]`, `[design Decision 13]`, `[design T12]`, `[design 0, rule 2]` | The design specification of the DAC measurements, by section, appendix, decision, test or rule |
| `[design errata E14]`, `[design errata, "Full scale"]` | The errata to that specification. Where the two differ, the code follows the errata |
| `[design F4/F5 3]`, `[design F10 step 1, 5]` | The two short specifications for the window's costs and overlap, and for analysing a saved capture again |

These are cited about 2,700 times in the code and about 1,500 times in the tests at version 0.72.0.

**The design specification is not in the repository**, nor are its errata and the two short specifications. The code
and the tests are the authority: where a comment cites `[design …]`, read the code beside it and the test that names the
same place. Do not write new `[design …]` citations.

## Sources named in words

Some sources have no key and are named in full where they are used: the RIFF WAVE format and
WAVE_FORMAT_EXTENSIBLE; IEC 61260-1 (band filters); IEC 60908 (the compact disc's emphasis); IEC 61672-1 (the
A-weighting curve); IEC 60268-2 (the difference-frequency distortion figure); IEC 60268-3 (the 10 Ω imbalance of a CMRR test); J. F. Kaiser, "Nonrecursive digital
filter design using the I0-sinh window function", Proc. IEEE ISCAS, 1974 (the formulas for a Kaiser window's beta
and a filter's length); Schroeder's low-peak-factor phases (IEEE Trans. Inf. Theory, 1970); the Wilson-Hilferty and
Satterthwaite approximations for chi-square; SplitMix64 (Steele, Lea and Flood, 2014); and textbook techniques such
as a Kaiser-windowed sinc, Gauss-Newton fitting and Welch's method, which are described in words.
