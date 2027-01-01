# Playing test signals to a DAC

This document explains how Timbrescope sends its test signals from the Mac to a DAC. The analyzer itself is a plain
USB device and never goes through Core Audio. The Mac's audio output carries what is played to a DAC, and a run's residual
when you press Listen. This page is for the app's user, and is kept up to date by hand.

## The three routes

You choose the route with the Signal source and Playback mode settings. Signal source appears on DAC: device and path
and on every page that can measure a DAC.

| Route | What happens |
|---|---|
| Audio device | Timbrescope plays the signals to one of the Mac's audio outputs, through Core Audio. |
| File playback, automatic | Timbrescope writes test files and plays each one through one of the Mac's audio outputs. |
| File playback, manual | Timbrescope writes test files, and you play them from any player when asked. |

- **Test files** are WAV for PCM, and DSF or DSDIFF for DSD.
- **Taking control of the device**: when Timbrescope plays to a device itself, it takes exclusive use of it, sets its
  sample rate and its format, unmutes it and **sets its volume to full (0 dB)**. The format is a 24-bit one where the
  device offers it and it carries the signal, otherwise the widest integer format that the device offers. Afterwards
  Timbrescope restores the original settings, also if the app quits or is killed. A setting that you changed yourself in
  the meantime stays as you set it. What cannot be restored is shown in a banner.
- **Loudspeakers**: an output that the Mac reports as its own loudspeakers is refused. A display, a receiver or a
  headphone output is offered, with one more hookup check, because it plays the test signals at full level.
- **DSD**: the Audio device route and automatic file playback play PCM only. Timbrescope
  can't know whether a DAC decodes DoP, so it sends no DSD to a real device at any rate. For DSD, choose manual file
  playback and use a player that sends the DSD to the DAC untouched, as DoP or as native DSD. Test files are written
  from DSD64 to DSD1024. A long signal at DSD1024 takes minutes and several GB of memory to make.
- **Path checks**: through an audio device, each run checks rate, word length, level and continuity. A run from test
  files is checked for rate and word length only, because no check can detect a player's volume or equaliser.

## The compiled helper

The app from the disk image includes a small compiled helper library, so it needs no compiler. When you run from a
checkout, Timbrescope compiles the library on first use with the Mac's C compiler (`cc`) into a cache folder,
`~/Library/Caches/Timbrescope/native`. Homebrew's installation already provides the compiler. Without the library, the
calculations use slower code with the same method, and playing to an audio device is not available.

## How far this has been tried

Playing to a device has not yet been tried on the bench with a real DAC. The program's own route to a device has run
on one real output only: an HDMI display, with digital silence (15 December 2026). Everything else was tested on the
simulated analyzer and simulated DACs.
