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

The licences named here are those of the packages, not of Timbrescope itself. None of these is in this repository. For a checkout, `pip` and Homebrew install them (README, Install), each under its
own licence.

| Package | Used for | Licence |
|---|---|---|
| NumPy | The arithmetic on signals | BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0-1.0 |
| libusb1 (python-libusb1), and the libusb library it loads | The USB link to the analyzer | LGPL-2.1-or-later |
| pywebview | The window | BSD-3-Clause |
| Matplotlib | The graphs in reports and in the pictures the API gives | Matplotlib's licence, which is based on the PSF licence |
| pytest, pytest-xdist | Running the tests | MIT |
| PyInstaller | Building the app in the disk image | GPL-2.0-or-later, with an exception that allows programs under any licence to be built with it |

## What is inside the app in the disk image

The licences named here are those of the parts that the app holds, not of Timbrescope itself.

The app holds the parts below, unchanged. Their licence texts are in the app, in `Contents/Resources/licences`, one folder for
each; that of Python also has the texts of some libraries that the app leaves out. Exact versions, with checksums:
`scripts/installer_requirements.txt` for the packages, [docs/testing.md](docs/testing.md#the-installer) for Python and
libusb.

| Part | Licence | Source |
|---|---|---|
| Python 3.13, as python-build-standalone builds it | PSF-2.0 | <https://github.com/python/cpython>, <https://github.com/astral-sh/python-build-standalone> |
| In that Python: OpenSSL | Apache-2.0 | <https://github.com/openssl/openssl> |
| … libffi, Expat | MIT | <https://github.com/libffi/libffi>, <https://github.com/libexpat/libexpat> |
| … mpdecimal | BSD-2-Clause | <https://www.bytereef.org/mpdecimal/> |
| … libuuid, libedit | BSD-3-Clause | <https://sourceforge.net/projects/libuuid/>, <https://thrysoee.dk/editline/> |
| … bzip2 | bzip2-1.0.6 | <https://sourceware.org/bzip2/> |
| … liblzma (XZ Utils) | 0BSD | <https://github.com/tukaani-project/xz> |
| … zlib-ng | Zlib | <https://github.com/zlib-ng/zlib-ng> |
| libusb, a library of its own beside the package that loads it | LGPL-2.1-or-later | <https://github.com/libusb/libusb> |
| libusb1 (python-libusb1) | LGPL-2.1-or-later | <https://github.com/vpelletier/python-libusb1> |
| NumPy | BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0-1.0 | <https://github.com/numpy/numpy> |
| In NumPy: OpenBLAS with LAPACK | BSD-3-Clause | <https://github.com/OpenMathLib/OpenBLAS> |
| … libgfortran, libgcc | GPL-3.0-or-later, with the GCC Runtime Library Exception | <https://gcc.gnu.org> |
| … libquadmath | LGPL-2.1-or-later | <https://gcc.gnu.org> |
| Matplotlib, with the DejaVu and STIX fonts | Matplotlib's licence, which is based on the PSF licence; the fonts' own | <https://github.com/matplotlib/matplotlib> |
| Pillow, with the image libraries in its package (libjpeg-turbo, libtiff, OpenJPEG, Little CMS, libwebp, libavif, libxcb, libXau, XZ Utils, zlib-ng) | MIT-CMU; the licences of the libraries are in Pillow's licence file | <https://github.com/python-pillow/Pillow> |
| ContourPy, kiwisolver, cycler, python-dateutil | BSD-3-Clause | <https://github.com/contourpy/contourpy>, <https://github.com/nucleic/kiwi>, <https://github.com/matplotlib/cycler>, <https://github.com/dateutil/dateutil> |
| fontTools, pyparsing | MIT | <https://github.com/fonttools/fonttools>, <https://github.com/pyparsing/pyparsing> |
| packaging | Apache-2.0 or BSD-2-Clause | <https://github.com/pypa/packaging> |
| pywebview | BSD-3-Clause | <https://github.com/r0x0r/pywebview> |
| bottle | MIT | <https://github.com/bottlepy/bottle> |
| proxy_tools | MIT (its package has no licence text) | <https://github.com/jtushman/proxy_tools> |
| typing_extensions | PSF-2.0 | <https://github.com/python/typing_extensions> |
| PyObjC (core, Cocoa, WebKit, UniformTypeIdentifiers) | MIT | <https://github.com/ronaldoussoren/pyobjc> |
| PyInstaller's start program | GPL-2.0-or-later, with an exception that allows programs under any licence to be built with it | <https://github.com/pyinstaller/pyinstaller> |
