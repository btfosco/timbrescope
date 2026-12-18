# Playing test signals to a DAC

This document explains how Timbrescope sends its test signals from the Mac to a DAC. The analyzer itself is a plain
USB device and never goes through Core Audio; the Mac's audio output carries only what is played to a DAC.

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
  sample rate and format, and restores the original settings afterwards.
- **DSD**: the Audio device route and automatic file playback play PCM only. For DSD, choose manual file playback and
  use a player that passes DoP through untouched.
- **Path checks**: through an audio device, each run checks rate, word length, level and continuity. A run from test
  files is checked for rate and word length only, because no check can detect a player's volume or equaliser.

## The compiled helper

On first use, the DAC measurements need a small helper library, which Timbrescope compiles with the Mac's C compiler
(`cc`). Homebrew's installation already provides the compiler.

## How far this has been tried

Playing to a device has not yet been tried on the bench with a real DAC. The program's own route to a device has run
on one real output only: an HDMI display, with digital silence (15 December 2026). Everything else was tested on the
simulated analyzer and simulated DACs.
