"""The guard process: `python -m dac.sink.guard RECORD GENERATION` [design 4.1]. The program's own safeguard: the
design asks for a process that puts a device's settings back however the measuring process ends, since exit and signal
handlers alone are not enough [design 4.1]; there is no published source.

It runs in a session of its own (Guard.start) and ignores the terminal's signals, so an interrupt from the keyboard,
which goes to every process of the foreground group, can't take it down with the measuring process. Once they are
ignored it says "ready" on its standard output (Guard.start waits for that). Then it reads its standard input until
the pipe closes. If what came down the pipe was "clean", the measuring process put the settings back itself and
nothing is touched. Otherwise (a kill, a crash, a pipe closed with nothing said) it applies the record, trying again
while the dying process may still hold sole use, removes it once the device reads back right, and keeps it when it
can't, for the next start to apply. It acts only on the record it was started for, known by the generation the
writer read from it and passed on the command line (never read here, where the record may already be a later
session's): a record of the same device published since by a later session is that session's, and is left alone.
Exit status 0 when nothing is left to restore, 1 when the record is kept, 2 when called wrongly (without both the
record and its generation, in which case it never says "ready"). Run it only as its own process: it points its
standard output at nothing once it is ready."""
from __future__ import annotations

import os
import signal
import sys
from pathlib import Path
from typing import List, Optional

# The terminal's signals: an interrupt, a hang-up, a quit and a stop from the keyboard. An interrupt goes to every
# process of the foreground group, so a guard that did not ignore them would die with its parent [design 4.1].
IGNORED_SIGNALS = ("SIGINT", "SIGHUP", "SIGQUIT", "SIGTSTP")


def ignore_terminal_signals() -> None:
    for name in IGNORED_SIGNALS:
        sig = getattr(signal, name, None)
        if sig is not None:
            signal.signal(sig, signal.SIG_IGN)


def _say_ready() -> None:
    # Guard.start waits for this line, so nothing on the device changes before the signals above are ignored. Then
    # standard output goes to nowhere: the starting process has stopped reading it.
    try:
        sys.stdout.buffer.write(b"ready\n")
        sys.stdout.buffer.flush()
    except (OSError, ValueError):
        pass
    try:
        fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(fd, 1)
        os.close(fd)
    except OSError:
        pass


def main(argv: Optional[List[str]] = None) -> int:
    ignore_terminal_signals()       # first, before anything slow: the signal may come at once
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or not args[1]:
        sys.stderr.write("usage: python -m dac.sink.guard RECORD GENERATION\n")
        return 2
    path, generation = Path(args[0]), args[1]      # the record this guard is for, as its writer read it
    from dac.sink import restore
    restore.CONTEXT = "guard"
    _say_ready()
    data = b""
    try:
        data = sys.stdin.buffer.read()      # until the measuring process closes the pipe, or dies
    except (OSError, ValueError):
        pass
    if data.strip() == restore.CLEAN:
        return 0
    try:
        ok = restore.apply_file(path, tries=restore.GUARD_TRIES, wait_s=restore.GUARD_WAIT_S, generation=generation)
    except Exception as e:     # a damaged record or an unknown applier: keep the file for the next start
        sys.stderr.write(f"the restore record {path} was not applied: {e}\n")
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
