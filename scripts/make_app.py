"""Build a double-clickable Timbrescope.app: a small launcher bundle that runs this checkout's app (python -m app) with its
virtual environment, so it always runs the latest code and needs no rebuild after a change.

    python scripts/make_app.py                       # ~/Applications/Timbrescope.app
    python scripts/make_app.py --dest /Applications  # elsewhere

What it means: the app runs the code in this folder, so moving or deleting the folder (or its .venv) breaks it until it
is built again. It replaces a Timbrescope.app that this script made, and never another one, such as the installed app from the
disk image: it then changes nothing and says so. There is no Terminal: what the app prints goes to ~/.timbrescope/app.log, between a start line and an exit line
with the exit code, and a failed start shows an alert. Opening it while Timbrescope runs brings the window of the one
that runs to the front, and nothing else starts (the launcher starts the app with --front-if-running).
It isn't signed: fine on this Mac, where it was built; another Mac would need it notarized (an Apple developer
account) or allowed once under System Settings > Privacy & Security (Open Anyway). The icon is drawn here (app/ui/icon.png), and the window uses it too."""
from __future__ import annotations

import argparse
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICON_PNG = ROOT / "app" / "ui" / "icon.png"


def draw_icon(path: Path, size: int = 1024) -> None:
    """The window's brand mark: a blue rounded square with a white trace."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    fig = plt.figure(figsize=(1, 1), dpi=size)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 28)
    ax.set_ylim(0, 28)
    ax.set_aspect("equal")
    ax.axis("off")
    m = 2.2                                                    # macOS icons leave a margin round the square
    ax.add_patch(FancyBboxPatch((m, m), 28 - 2 * m, 28 - 2 * m, boxstyle="round,pad=0,rounding_size=5.5",
                                facecolor="#1B64D8", edgecolor="none"))
    pts = [(5, 18), (7.4, 18), (9.2, 10.5), (11.6, 22), (14.2, 6), (16.6, 20), (18.6, 14.5), (23, 14.5)]
    s = 0.86                                                   # the trace (drawn y-down in the SVG), into the square
    xs = [14 + (x - 14) * s for x, _ in pts]
    ys = [14 - (y - 14) * s for _, y in pts]
    ax.plot(xs, ys, color="white", linewidth=4.6, solid_joinstyle="round", solid_capstyle="round")
    fig.savefig(path, transparent=True)
    plt.close(fig)


def make_icns(png: Path, icns: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Timbrescope.iconset"
        iconset.mkdir()
        for px in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                out = iconset / (f"icon_{px}x{px}" + ("@2x" if scale == 2 else "") + ".png")
                subprocess.run(["sips", "-z", str(px * scale), str(px * scale), str(png), "--out", str(out)],
                               check=True, capture_output=True)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)], check=True)


LAUNCHER = """#!/bin/bash
# Timbrescope.app: run the app from its checkout (built by scripts/make_app.py; build it again if the checkout moves).
REPO={repo}
LOG="$HOME/.timbrescope/app.log"
mkdir -p "$HOME/.timbrescope"
if [ ! -x "$REPO/.venv/bin/python" ]; then
  osascript -e "display alert \\"Timbrescope can't start\\" message \\"There is no app at $REPO (or its .venv is missing). Build Timbrescope.app again with scripts/make_app.py.\\"" >/dev/null 2>&1
  exit 1
fi
cd "$REPO"
echo "=== $(date '+%Y-%m-%d %H:%M:%S') start" >>"$LOG"
"$REPO/.venv/bin/python" -m app --front-if-running "$@" >>"$LOG" 2>&1     # (already running: its window comes to the front, exit 0)
code=$?
echo "=== $(date '+%Y-%m-%d %H:%M:%S') exit $code" >>"$LOG"
if [ $code -ne 0 ] && [ $code -ne 3 ]; then     # (3: another Timbrescope runs; the app has said so in an alert of its own)
  osascript -e "display alert \\"Timbrescope stopped because of an error (code $code)\\" message \\"For details, see the end of ~/.timbrescope/app.log.\\"" >/dev/null 2>&1
fi
exit $code
"""


def is_launcher(app: Path) -> bool:
    """Whether `app` is one that this script made: its program is this launcher, a script, and no part of it is a link."""
    exe = app / "Contents" / "MacOS" / "Timbrescope"
    if not exe.is_file() or any(p.is_symlink() for p in (exe, *exe.parents[:3])):
        return False
    own = LAUNCHER[:LAUNCHER.index(" (built by")].encode()
    with open(exe, "rb") as f:
        return f.read(len(own)) == own


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dest", default=str(Path.home() / "Applications"), help="folder to put Timbrescope.app in")
    args = ap.parse_args()
    if not (ROOT / ".venv" / "bin" / "python").exists():
        print("No .venv in", ROOT, file=sys.stderr)
        return 1
    if not ICON_PNG.exists():
        draw_icon(ICON_PNG)
    dest = Path(args.dest).expanduser()
    app = dest / "Timbrescope.app"
    if os.path.lexists(app):
        if not is_launcher(app):
            print(f"{app} was not made by this script. It may be the app installed from the disk image. Nothing was changed. "
                  "Move it to another folder, or use --dest to choose another folder for the new app.", file=sys.stderr)
            return 1
        shutil.rmtree(app)
    dest.mkdir(parents=True, exist_ok=True)
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    make_icns(ICON_PNG, app / "Contents" / "Resources" / "Timbrescope.icns")
    exe = app / "Contents" / "MacOS" / "Timbrescope"
    exe.write_text(LAUNCHER.format(repo="'" + str(ROOT).replace("'", "'\\''") + "'"))
    exe.chmod(0o755)
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({"CFBundleName": "Timbrescope", "CFBundleDisplayName": "Timbrescope", "CFBundleExecutable": "Timbrescope",
                       "CFBundleIdentifier": "com.btfosco.timbrescope", "CFBundleIconFile": "Timbrescope",
                       "CFBundlePackageType": "APPL", "CFBundleShortVersionString": _version(),
                       "CFBundleVersion": _version(), "LSMinimumSystemVersion": "13.3",      # (the window's scripts need the WebKit of Safari 16.4, which macOS 13.3 brings)
                       "NSHighResolutionCapable": True}, f)
    subprocess.run(["touch", str(app)])                  # so the Finder and Launchpad pick up the icon
    print("Built", app)
    return 0


def _version() -> str:
    sys.path.insert(0, str(ROOT))
    from app import APP_VERSION
    return APP_VERSION


if __name__ == "__main__":
    sys.exit(main())
