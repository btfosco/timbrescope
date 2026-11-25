# Third-party notices

The register map, calibration-page layout and streaming scheme used in `qa403/` follow QuantAsylum's PyQa40x.
Its licence:

```
MIT License

Copyright (c) 2026 QuantAsylum

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Measuring DACs

Nothing third-party new ships with the DAC measurements yet: they use NumPy and Python's standard library, as the rest
of the program does. The audio-device route, which plays to the computer's audio output, will bring `sounddevice`
(MIT), with the PortAudio library inside it (MIT-style) and `cffi` and `pycparser` (MIT, BSD) beside it, once its
trial on the bench with a real DAC is done; their licences will be added here then.

The compiled library under `dac/native/` (the DSD modulator's inner loop and the resampler's) is the program's own
code, built from its one C source file with no third-party code in it.

The standards and format specifications the DAC measurements follow are cited by clause, not included: AES17-2020
(Audio Engineering Society), ITU-R BS.468-4 (International Telecommunication Union), the Super Audio CD System
Description's audio level annexes (Philips and Sony), DSD over PCM (DoP) version 1.1, the DSF file format
specification version 1.01 (Sony) and the DSDIFF 1.5 specification (Philips). None of them, nor any long extract,
is in this repository.
