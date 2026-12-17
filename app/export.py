"""A run's recording as a WAV file that carries its own notes [design F10 step 1, 5], for the outside witnesses of
[design 13.2]: a program the analysis shares nothing with reads the same recording.

The WAV says what 1.0 stands for, the input range, the rate, the measurement, the run and a label for the analyzer
unit, in a LIST/INFO chunk (where common audio tools show a comment), and the same notes are written as a small text
file beside it for tools that drop such chunks. It never carries a host name, a user name or a file path, and carries
the unit's serial number only when asked, each time [design F10 step 1, 5]. The file is a RIFF WAVE file of 32-bit
IEEE floats (format tag 3) with a LIST/INFO chunk, as Microsoft and IBM's RIFF specification defines them (no local
copy; described here in words).

The unit label is a random one, given to each unit the first time the program sees it, and kept with its serial in
the program's own settings on this machine (units.json in the Store's config folder; in memory when the Store has
none). It is never made from the serial: a short serial is recovered from a hash of it by trying them all
[design F10 step 1, 5]. The label's form and the table it is kept in are the program's own.

Pure functions apart from unit_label, which reads and writes that one file."""
from __future__ import annotations

import json
import math
import os
import secrets
import struct
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import APP_VERSION

SOFTWARE = f"Timbrescope {APP_VERSION}"
UNITS_FILE = "units.json"                    # in the Store's config folder: {"labels": {serial: label}}
LABEL_NOT_KEPT = "made for this export alone: the unit's label could not be saved"
UNREADABLE_STEM = "units.unreadable"          # an unreadable UNITS_FILE is set aside as this (-2, -3 ...) .json
LABEL_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"    # no 0/O or 1/I: a label is read aloud and typed
LABEL_LENGTH = 8                              # 32 ** 8 = 2 ** 40 labels: two units never meet by chance
LABEL_PREFIX = "U-"
SCALES = ("volts", "range")                   # 1.0 = 1 V at the device, or 1.0 = the input range's full-scale peak
WAV_NOT_RECORD = ("32-bit float, so the samples are rounded: the run's own record in its project is the exact one, "
                  "and analysing it again gives the run's figures exactly; this file does not.")

# The notes' keys, in the order they are written (the text file's lines and the WAV's comment are the same text).
K_VOLTS = "Volts at 1.0"
K_SCALE = "Scale"
K_RANGE = "Input range"
K_RANGE_PEAK = "Input range's full scale"
K_GAIN = "Gain before the inputs"
K_RATE = "Rate"
K_MEAS = "Measurement"
K_RUN = "Run"
K_PART = "Part"
K_UNIT = "Unit"
K_SERIAL = "Serial number"
K_SOFTWARE = "Software"
K_NOTE = "Note"

_lock = threading.Lock()


# -- the unit label -------------------------------------------------------------------------------------------------
def _new_label(taken: Iterable[str]) -> str:
    taken = set(taken)
    while True:
        label = LABEL_PREFIX + "".join(secrets.choice(LABEL_ALPHABET) for _ in range(LABEL_LENGTH))
        if label not in taken:
            return label


def _label_form(label: Any) -> bool:
    """Whether label has the form _new_label gives: LABEL_PREFIX, then LABEL_LENGTH characters of LABEL_ALPHABET."""
    return (isinstance(label, str) and len(label) == len(LABEL_PREFIX) + LABEL_LENGTH and label.startswith(LABEL_PREFIX)
            and all(c in LABEL_ALPHABET for c in label[len(LABEL_PREFIX):]))


def _set_aside(path: Path) -> Path:
    """Move an unreadable units.json out of the way under a name of its own (units.unreadable.json, then
    units.unreadable-2.json ...), never over another file. OSError when it can't be moved."""
    for i in range(1, 1000):
        to = path.with_name(UNREADABLE_STEM + ("" if i == 1 else f"-{i}") + ".json")
        if os.path.lexists(to):
            continue
        try:
            os.link(path, to)              # fails rather than replace a file that appeared meanwhile
        except FileExistsError:
            continue
        except OSError:                    # a disk without hard links: a plain rename to the name just found free
            os.rename(path, to)
            return to
        os.unlink(path)
        return to
    raise OSError(f"no free name to set {path.name} aside under")


def _read_labels(store, said: Optional[List[str]] = None) -> Dict[str, str]:
    """The labels kept so far. A units.json that is there but can't be read as the table (damaged, or not this
    program's) is never taken as empty and written over, which would lose every earlier label: it is set aside under
    another name first (_set_aside), and `said` gains a sentence naming it. OSError when it can be neither read nor
    set aside (nothing may then be written)."""
    folder = getattr(store, "config_dir", None)
    if folder is None:
        return dict(getattr(store, "_unit_labels", None) or {})
    path = Path(folder) / UNITS_FILE
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except FileNotFoundError:
        return {}
    try:
        got = json.loads(data.decode("utf-8"))
        labels = got.get("labels") if isinstance(got, dict) else None
        if not isinstance(labels, dict) or not all(isinstance(k, str) and _label_form(v) and v not in labels
                                                   for k, v in labels.items()):
            # a label not of the program's own form (a serial kept as its own label, say) would go out as the unit's
            # label, so such a table is not the program's [design F10 step 1, 5]
            raise ValueError("not the table of labels")
        return dict(labels)
    except ValueError:
        to = _set_aside(path)
        if said is not None:
            said.append(f"The table of analyzer labels ({UNITS_FILE}) could not be read: it was set aside as {to.name}, "
                        "where its earlier labels remain, and a new table was started.")
        return {}


def _write_labels(store, labels: Dict[str, str]) -> None:
    folder = getattr(store, "config_dir", None)
    if folder is None:
        store._unit_labels = dict(labels)                  # in memory, as the Store keeps everything without a folder
        return
    from .store import _dump                              # written whole and moved into place, as the Store's files are
    folder.mkdir(parents=True, exist_ok=True)
    _dump(folder / UNITS_FILE, {"labels": labels})


def unit_label(store, serial: Optional[str], said: Optional[List[str]] = None) -> Optional[str]:
    """The label of the unit with this serial: the one given it before, else a new random one, kept from now on. None
    when the serial is not known (nothing to pair a label with). A table that can't be read is set aside first, and
    `said` (when given) gains a sentence saying so. OSError when the label can't be kept (the table can't be read
    or set aside, or can't be written): see export_label for an export, which never fails for it."""
    serial = str(serial or "").strip()
    if not serial:
        return None
    with _lock:
        labels = _read_labels(store, said)
        if serial not in labels:
            labels[serial] = _new_label(labels.values())
            _write_labels(store, labels)
        return labels[serial]


def export_label(store, serial: Optional[str]) -> Tuple[Optional[str], bool, List[str]]:
    """(label, kept, sentences) for one export: the unit's own label (unit_label), or, when it can't be kept (the
    table of labels can't be read or written), a label made for this export alone, kept nowhere, never the serial's.
    An export never fails for want of its label; the sentences say what happened to the table."""
    said: List[str] = []
    try:
        return unit_label(store, serial, said), True, said
    except OSError as e:
        if not str(serial or "").strip():
            return None, True, said
        said.append(f"The analyzer's label could not be saved ({e.strerror or e}): this export carries a label made "
                    "for it alone, which names no unit.")
        return _new_label(()), False, said


# -- the scale ------------------------------------------------------------------------------------------------------
# Two forms [design F10 step 1, 5]: 1.0 = 1 V at the device, or 1.0 = the input range's full scale, for outside tools
# that clip at 1.0. The range form's 1.0 is the most a range can record: the ADC's full count in volts by the unit's
# calibration, which each run records (analyzer.adcPeakV, adc_peaks below). A sample is that count's volts, kept as
# float32 and divided by the gain before the inputs, so it can stand a float32 rounding above the figure: FLOAT32_SPARE
# keeps it at or under 1.0 (it moves 1.0 by about 0.00001 dB).
FLOAT32_SPARE = 1.0 + 2.0 ** -20
# A run kept without the calibration's figures (kept before they were recorded, or by an analyzer without its
# calibration) has only the range's clip point (dac.capture.clip_point_dbv: the unit's own [design 7.6, 7.2 item 1], or
# the range's name plus the starting value of [design 15.2]), which stands near the ADC's full count but not above it
# for certain; this much over it holds a full count that far above the clip point.
RANGE_FORM_SPARE_DB = 1.0


def adc_peaks(cal) -> Dict[str, List[float]]:
    """{range (dBV, as text): [IN L, IN R]}: the volts at the analyzer's input of the ADC's full count on each range,
    by a qa403 Calibration (as the driver turns counts into volts). Recorded with each run (analyzer.adcPeakV)."""
    from qa403 import protocol as P
    top = np.array([float(P.FULL_SCALE)])
    return {str(r): [float(P.adc_to_volts(top, r, cal.adc_db[r][i])[0]) for i in (0, 1)] for r in P.INPUT_RANGES_DBV}


def range_peaks(rng: int, adc: Optional[Mapping[str, Any]] = None, ch=None) -> Tuple[List[float], str]:
    """([IN L, IN R] volts at the analyzer's input that the range form's 1.0 stands for on this range, and where the
    figure comes from in words): the ADC's full count by the unit's calibration when the run recorded it (adc, the
    run's analyzer.adcPeakV), else the peak of a sine at the range's clip point (ch: the unit's characterisation
    [design 7.6], when the run kept one) with RANGE_FORM_SPARE_DB to spare (a margin of the program's choosing)."""
    r = int(rng)
    got = (adc or {}).get(str(r)) if isinstance(adc, Mapping) else None
    if isinstance(got, (list, tuple)) and len(got) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0
                                                                for v in got):
        return [float(v) * FLOAT32_SPARE for v in got], "the ADC's full count, by the unit's calibration"
    from dac.capture import clip_point_dbv
    try:
        clip = clip_point_dbv(r, ch)
    except Exception:                                     # a characterisation that doesn't read: the starting value
        clip = clip_point_dbv(r)
    v = math.sqrt(2.0) * 10 ** ((clip + RANGE_FORM_SPARE_DB) / 20.0)
    return [v, v], (f"the range's clip point ({clip:+.3g} dBV) with {RANGE_FORM_SPARE_DB:g} dB to spare: "
                    "the unit's calibration was not recorded with this run")


def range_peak_v(rng: int, adc: Optional[Mapping[str, Any]] = None, ch=None) -> float:
    """The range form's full scale of an input range at the analyzer's input, volts: the larger channel's of
    range_peaks."""
    return max(range_peaks(rng, adc, ch)[0])


def _ints(xs: Iterable[Any]) -> List[int]:
    out = []
    for x in xs:
        if isinstance(x, (int, float, np.integer, np.floating)) and not isinstance(x, bool) and math.isfinite(float(x)):
            out.append(int(x))
    return out


def run_ranges(meta: Mapping[str, Any], results: Optional[Mapping[str, Any]] = None, part: Optional[str] = None) -> List[int]:
    """The input ranges (dBV) a run's recording was taken on, as its Raw's meta records them: a DAC run's parts (the
    part's own when it is named, else every part's), a Noise run's floor on another range (part F<range> or S<range>:
    that range), a one-shot measurement's input_range, a sweep's steps and its
    floor's ranges; else the result's inputRange. Sorted, each once; [] when none is recorded."""
    rows = [r for r in (meta.get("parts") or []) if isinstance(r, dict)]
    if rows:
        name = str(part or "").rstrip(":")
        tag = None
        if "@" in name:
            name, tag = name.split("@", 1)
        mine = [r for r in rows if r.get("name") == name] if name and name != "main" else rows[:1]
        if mine:
            r = mine[0]
            got = _ints([r.get(f"{tag}Range") if tag else r.get("range")])
            if got:
                return sorted(set(got))
        got = _ints([r.get(k) for r in rows for k in ("range", "upRange", "againRange")])
        if got:
            return sorted(set(got))
    # a Noise run's floors on other ranges (F<range>, and S<range> where the settling was timed) are each recorded on
    # the range their name gives, not the run's own (the program's own naming, app.engine); runs kept before are the same
    name = str(part or "")
    if len(name) > 1 and name[0] in "FS" and name[1:].isdigit():
        return [int(name[1:])]
    got = _ints([meta.get("input_range")])
    got += _ints(st.get("input_range") for st in (meta.get("steps") or []) if isinstance(st, dict))
    got += _ints(meta.get("floor_ranges") or [])
    if not got and results:
        got = _ints([results.get("inputRange")])
    return sorted(set(got))


def range_scale_v(ranges: Sequence[int], ext_db: Sequence[float], adc: Optional[Mapping[str, Any]] = None,
                  ch=None) -> Optional[float]:
    """Volts at the device for 1.0 in the range form: the highest range's full scale (range_peaks), each channel's
    taken back through the gain before its input (behind a -20 dB divider the device's side reaches ten times as far)
    and the larger of the two kept, so neither channel's full scale goes past 1.0. None when no range is known."""
    if not ranges:
        return None
    tops = range_peaks(max(ranges), adc, ch)[0]
    gains = [float(g) for g in (list(ext_db) or [0.0, 0.0])]
    gains = (gains + gains)[:2]
    return max(t / 10 ** (g / 20.0) for t, g in zip(tops, gains))


# -- the notes ------------------------------------------------------------------------------------------------------
def exact(x: float) -> str:
    """A float written so that reading it back gives the same float, without an exponent."""
    return np.format_float_positional(float(x), unique=True, trim="-")


def _dbv(r: int) -> str:
    return f"{int(r):+d} dBV"


def notes(*, run_id: str, measurement: str, title: str, part: str, rate: int, volts_at_one: float, scale: str,
          ranges: Sequence[int], ext_db: Sequence[float], label: Optional[str], normalised: bool = False,
          serial: Optional[str] = None, adc: Optional[Mapping[str, Any]] = None, ch=None,
          label_kept: bool = True) -> List[Tuple[str, str]]:
    """The export's notes as (key, text) pairs, in the order written [design F10 step 1, 5]: the volts at 1.0, the
    input range and the rate, the measurement and run, the unit's label. serial: given only when asked for in this
    export. adc, ch: the run's analyzer.adcPeakV and characterisation, for the range's full scale
    (range_peaks). label_kept False: the label was made for this export alone (export_label), and the Unit line says
    so. Nothing here names a host, a user or a path."""
    if scale == "range":
        how = "1.0 is the input range's full-scale peak at the device"
    elif normalised:
        how = "1.0 is the recording's peak (normalised)"
    else:
        how = "1.0 is 1 V at the device"
    out = [(K_VOLTS, exact(volts_at_one) + " V"), (K_SCALE, how)]
    if ranges:
        out.append((K_RANGE, _dbv(ranges[0]) if len(ranges) == 1 else
                    f"{_dbv(ranges[0])} to {_dbv(ranges[-1])} (it changed during the run)"))
        tops, how = range_peaks(max(ranges), adc, ch)
        out.append((K_RANGE_PEAK, f"{max(tops):.4g} V peak at the analyzer's input ({how})"))
    else:
        out.append((K_RANGE, "not recorded with this run"))
    gains = [float(g) for g in (list(ext_db) or [0.0, 0.0])]
    if any(g != 0.0 for g in gains):
        out.append((K_GAIN, f"IN L {gains[0]:+.3g} dB, IN R {gains[-1]:+.3g} dB (taken out of the samples)"))
    out += [(K_RATE, f"{int(rate)} Hz"), (K_MEAS, f"{title} ({measurement})"), (K_RUN, run_id), (K_PART, part),
            (K_UNIT, (label or "not known") if label_kept or not label else f"{label} ({LABEL_NOT_KEPT})")]
    if serial:
        out.append((K_SERIAL, str(serial)))
    out += [(K_SOFTWARE, SOFTWARE), (K_NOTE, WAV_NOT_RECORD)]
    return out


def notes_text(pairs: Sequence[Tuple[str, str]]) -> str:
    """The notes as lines of "Key: text", the form of both the WAV's comment and the text file beside it."""
    return "".join(f"{k}: {v}\n" for k, v in pairs)


def parse_notes(text: str) -> Dict[str, str]:
    """notes_text read back: {key: text}."""
    out = {}
    for line in text.splitlines():
        k, sep, v = line.partition(": ")
        if sep:
            out[k] = v
    return out


_KEYS = (K_VOLTS, K_SCALE, K_RANGE, K_RANGE_PEAK, K_GAIN, K_RATE, K_MEAS, K_RUN, K_PART, K_UNIT, K_SERIAL, K_SOFTWARE,
         K_NOTE)


def _notes_form(text: str) -> bool:
    """Whether text has the form notes_text gives: every line "Key: text" with a key of the notes, the scale's first
    and the note's last."""
    lines = text.split("\n")
    if len(lines) < 2 or lines[-1] != "":
        return False
    keys = [ln.partition(": ")[0] if ln.partition(": ")[1] else None for ln in lines[:-1]]
    return keys[0] == K_VOLTS and keys[-1] == K_NOTE and K_SOFTWARE in keys and all(k in _KEYS for k in keys)


def wav_notes(path) -> Optional[str]:
    """The notes an export's WAV at path carries (its INFO chunk's ICMT, with ISFT naming the program), or None when
    the file is not an export's WAV: not a plain file (a link is not one), not RIFF WAVE, or no such notes. Reads the
    chunk headers and the INFO chunk only, not the samples."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        return None
    try:
        with open(p, "rb") as fh:
            head = fh.read(12)
            if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return None
            while True:
                h = fh.read(8)
                if len(h) < 8:
                    return None
                cid, n = h[:4], struct.unpack("<I", h[4:8])[0]
                if cid == b"LIST" and n <= 1 << 20:
                    body = fh.read(n)
                    if body[:4] == b"INFO":
                        info, j = {}, 4
                        while j + 8 <= len(body):
                            sid, m = body[j:j + 4], struct.unpack("<I", body[j + 4:j + 8])[0]
                            info[sid] = body[j + 8:j + 8 + m].rstrip(b"\0").decode("utf-8")
                            j += 8 + m + (m % 2)
                        text = info.get(b"ICMT")
                        if info.get(b"ISFT", "").startswith(SOFTWARE.rsplit(" ", 1)[0] + " ") and text and _notes_form(text):
                            return text
                        return None
                    fh.seek(n % 2, os.SEEK_CUR)
                else:
                    fh.seek(n + (n % 2), os.SEEK_CUR)
    except (OSError, UnicodeDecodeError, struct.error):
        return None


def is_notes(path, wav=None) -> bool:
    """Whether the file at path is an export's own notes, so one export may write over another's and never over a text
    file of someone's own: a plain file (not a link) of the notes' form, and, with wav, word for word the notes the
    export's WAV there carries (a notes file edited by hand, or left without its WAV, is someone's own now)."""
    p = Path(path)
    if p.is_symlink() or not p.is_file():
        return False
    try:
        text = p.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    if not _notes_form(text):
        return False
    return wav is None or wav_notes(wav) == text


def volts_at_one(text: str) -> float:
    """The scale a note text records: the volts 1.0 stands for."""
    return float(parse_notes(text)[K_VOLTS].split()[0])


# -- the WAV --------------------------------------------------------------------------------------------------------
def _sub(cid: bytes, text: str) -> bytes:
    data = text.encode("utf-8") + b"\0"
    return cid + struct.pack("<I", len(data)) + data + (b"\0" if len(data) % 2 else b"")


def info_chunk(pairs: Sequence[Tuple[str, str]], name: str) -> bytes:
    """A LIST/INFO chunk of the RIFF format: INAM the export's name, ICMT the notes (where common audio tools show a
    comment), ISFT the software; each sub-chunk's text ends in a NUL and is padded to an even length."""
    body = b"INFO" + _sub(b"INAM", name) + _sub(b"ICMT", notes_text(pairs)) + _sub(b"ISFT", SOFTWARE)
    return b"LIST" + struct.pack("<I", len(body)) + body


def wav_riff_size(frames: int, list_len: int) -> int:
    """The RIFF chunk's size field of a 2-channel 32-bit float WAV of this many frames with a LIST chunk list_len bytes
    long: WAVE, fmt (24), the data chunk (8 + 8 a frame), the LIST. ValueError when it is past what the RIFF format's
    32-bit sizes hold."""
    size = 4 + 24 + 8 + 8 * int(frames) + int(list_len)
    if size > 0xFFFFFFFF:
        raise ValueError(f"The recording is too long for one WAV file: {int(frames)} frames of 2 channels in 32-bit "
                         f"float with its notes take {size + 8} bytes, and a WAV file holds at most 4 GiB.")
    return size


def wav_bytes(left: np.ndarray, right: np.ndarray, fs: int, scale_v: float, pairs: Sequence[Tuple[str, str]],
              name: str) -> bytes:
    """2-channel 32-bit float WAV (format tag 3, IEEE float), the samples divided by scale_v (the volts 1.0 stands for),
    the header and data laid out as before the notes (data at byte 44, so a reader that assumes it still finds it), the
    LIST/INFO chunk after the data, where a reader that skips unknown chunks passes over it. ValueError, before any
    sample is packed, for a recording too long for the format's 32-bit sizes (wav_riff_size)."""
    lst = info_chunk(pairs, name)
    wav_riff_size(max(np.size(left), np.size(right)), len(lst))
    data = (np.stack([np.asarray(left, dtype=np.float64), np.asarray(right, dtype=np.float64)], axis=1)
            * (1.0 / float(scale_v))).astype("<f4").tobytes()
    return (b"RIFF" + struct.pack("<I", 4 + 24 + 8 + len(data) + len(lst)) + b"WAVE"
            + b"fmt " + struct.pack("<IHHIIHH", 16, 3, 2, int(fs), int(fs) * 8, 8, 32)
            + b"data" + struct.pack("<I", len(data)) + data + lst)


def read_wav(wav: bytes) -> Tuple[int, np.ndarray, Dict[str, str]]:
    """(rate, samples as frames x channels float32, the INFO fields by id) of a WAV, walking its chunks and skipping
    any it doesn't know, as a careful reader does. Only the chunks within the RIFF chunk's declared size are read, each
    whole and padded to an even length within it (and within the bytes given), and only IEEE float data (format tag 3):
    ValueError otherwise."""
    if len(wav) < 12 or wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise ValueError("not a WAVE file")
    end = 8 + struct.unpack("<I", wav[4:8])[0]
    if end > len(wav):
        raise ValueError("the file is shorter than its RIFF chunk says")
    i, tag, fs, chans, bits, data, info = 12, None, None, None, None, None, {}
    while i < end:
        if i + 8 > end:
            raise ValueError("a chunk's header runs past the RIFF chunk")
        cid, n = wav[i:i + 4], struct.unpack("<I", wav[i + 4:i + 8])[0]
        if i + 8 + n + (n % 2) > end:
            raise ValueError(f"the {cid!r} chunk runs past the RIFF chunk")
        body = wav[i + 8:i + 8 + n]
        if cid == b"fmt ":
            if n < 16:
                raise ValueError("a fmt chunk too short")
            tag, chans, fs, _, _, bits = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            data = body
        elif cid == b"LIST" and body[:4] == b"INFO":
            j = 4
            while j + 8 <= len(body):
                sid, m = body[j:j + 4], struct.unpack("<I", body[j + 4:j + 8])[0]
                if j + 8 + m > len(body):
                    raise ValueError(f"the INFO {sid!r} chunk runs past its LIST chunk")
                info[sid.decode("ascii", "replace")] = body[j + 8:j + 8 + m].rstrip(b"\0").decode("utf-8", "replace")
                j += 8 + m + (m % 2)
        i += 8 + n + (n % 2)
    if fs is None or data is None or tag != 3 or bits != 32 or not chans or len(data) % (4 * int(chans)):
        raise ValueError("no 32-bit float data")
    return int(fs), np.frombuffer(data, dtype="<f4").reshape(-1, int(chans)), info
