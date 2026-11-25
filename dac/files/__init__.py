"""Test files and DoP: the formats a DAC's signal travels in when the program doesn't feed the DAC itself.

- `wav`: 16 and 24-bit integer PCM WAVE files, written and read as integer codes [design 4.3].
- `dsf`: DSF files of 1-bit DSD [DSF 1.01; design 4.3, 5.5].
- `dsdiff`: DSDIFF files of uncompressed 1-bit DSD [DSDIFF 1.5; design 4.3, 5.5].
- `dop`: DSD over PCM frames, its markers and lock [DoP 1.1; design 4.4], and the DSD silence pattern
  [DSDIFF 1.5 §1.2].
- `header` and `manifest`: the audible header that names each file, and the set's manifest [design 4.3], both the
  program's own.

Every module works on numpy arrays: PCM codes are int32 [n, channels]; DSD bits are uint8 [n, channels] of 0 and 1,
oldest first, 1 meaning +1. Anything malformed raises ValueError with a sentence saying what is wrong.
"""
