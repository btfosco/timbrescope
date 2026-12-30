# Notices

Timbrescope. Copyright 2026 The Timbrescope Authors. All rights reserved: no licence has been granted for Timbrescope's
own code and documents.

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
of the program does. The audio-device route, which plays to the computer's audio output, uses macOS's own Core Audio through Python's
`ctypes` module, so it adds no third-party package.

The compiled library (the inner loops of the DSD modulator and the resampler, and the part that hands samples to an audio
device) is the program's own code. It is built from the one C source file under `dac/native/`, `dacnative.c`, with no
third-party code in it. From a checkout, each computer builds it for itself, into a cache folder; the app in the disk
image holds it. It is never in this repository.

The standards and format specifications the DAC measurements follow are cited by clause, not included: AES17-2020
(Audio Engineering Society), ITU-R BS.468-4 (International Telecommunication Union), the Super Audio CD System
Description's audio level annexes (Philips and Sony), DSD over PCM (DoP) version 1.1, the DSF file format
specification version 1.01 (Sony) and the DSDIFF 1.5 specification (Philips). None of them, nor any long extract,
is in this repository.

## Sources of facts about the analyzer

What is known of the QA403's USB interface also comes from the projects below. [docs/protocol.md](docs/protocol.md) says
which fact comes from which.

| Project | What is used |
|---|---|
| QuantAsylum's QA40x_BareMetal example, wiki, forum, user manual and product sheet | Facts about the hardware |
| ASIO401 (Etienne Dechamps) | Observations about the hardware, cited |
| qa40x-rs (GarageDeveloper), MIT/Apache | Observations about the hardware, cited |

## Packages the program needs

None of these is in this repository. For a checkout, `pip` and Homebrew install them (README, Install), each under its
own licence. The app in the disk image holds all but pytest and pytest-xdist, of PyInstaller only the start program, and
with them Python itself and the packages and libraries that they need in turn. Their licences are in the app, in
`Contents/Resources/licences`.

| Package | Used for | Licence |
|---|---|---|
| NumPy | The arithmetic on signals | BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0-1.0 |
| libusb1 (python-libusb1), and the libusb library it loads | The USB link to the analyzer | LGPL-2.1-or-later |
| pywebview | The window | BSD-3-Clause |
| Matplotlib | The graphs in reports and in the pictures the API gives | Matplotlib's licence, which is based on the PSF licence |
| pytest, pytest-xdist | Running the tests | MIT |
| PyInstaller | Building the app in the disk image | GPL-2.0-or-later, with an exception that allows programs under any licence to be built with it |
