"""Build the disk image: Timbrescope-<version>-arm64.dmg, which holds a Timbrescope.app that needs nothing else on the
Mac (no Homebrew, no Python, no checkout, no compiler) and a link to Applications to drag it to.

    <environment>/bin/python scripts/make_installer.py --libusb <libusb-1.0.dylib>       # dist/, or --out <folder>

The environment is a Python 3.13 and a libusb that were built for the oldest macOS the app is to run on, with the wheels
of the packages for it. docs/testing.md, "The installer", makes it step by step. This script downloads nothing.

The app holds the Python that runs this script, the installed packages it needs, the libusb library, the packages app,
dac and qa403 with their files, and the DAC measurements' compiled library, built here (dac/native). It is built for
Apple silicon only. It carries an ad-hoc signature, which every program on Apple silicon needs; it is not signed by a
developer and not notarized, so macOS asks before the first start (README, Install).

The oldest macOS it runs on is worked out from what went in: each program file says which macOS it was built for, and the
newest of them counts. The figure is written into the app and printed at the end. The build fails, naming the files, when
one needs a newer macOS than --min-macos (13.3 unless given). A Python or a libusb from Homebrew does: it is built for
the macOS of the Mac it is installed on.

It refuses to build on anything but an Apple silicon Mac, with another Python than 3.13 or another version of the
packaging tool, into a folder of the repository that git would take, and from files that differ from the commit
(--as-is builds from them all the same). At the end it checks every program file in the app, and once more in the app
that is in the image; scripts/check_installer.py then starts it. Beside the image it writes the build record: what went
in, with checksums, and which tools made it. The binaries are never committed."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.metadata
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

PYTHON = (3, 13)
OLDEST_MACOS = "13.3"       # what the window needs (scripts/make_app.py): the app never says less, whatever its libraries say
LIBUSB = "libusb-1.0.dylib"
LIBUSB_AT = ("/opt/homebrew/opt/libusb/lib/" + LIBUSB, "/opt/local/lib/" + LIBUSB)
PINS = ROOT / "scripts" / "installer_requirements.txt"
CC = "/usr/bin/cc"          # Apple's compiler
SYSTEM = ("/usr/lib/", "/System/")
INSIDE = ("@rpath/", "@loader_path/", "@executable_path/")
LOADS = r"cmd LC_(?:LOAD|LOAD_WEAK|REEXPORT|LAZY_LOAD|LOAD_UPWARD)_DYLIB\n.*\n\s+name (.+?) \(offset"

SOURCES = "sources.json"

# what only builds packages in the environment, by the names it is imported by. fontTools takes Cython along where it finds it
BUILD_ONLY = ["setuptools", "pip", "Cython", "cython", "pyximport", "mesonpy", "mesonbuild", "ninja", "pyproject_metadata"]

ENTRY = """import os, sys
from app.installed import main
code = main()
for stream in (sys.stdout, sys.stderr):
    if stream is not None:
        stream.flush()
os._exit(code)          # as app/__main__.py ends: a request still in flight can't keep the app open
"""

SPEC = """import json
a = Analysis([{entry!r}], pathex=[{root!r}], binaries={binaries!r}, datas={datas!r}, hiddenimports={modules!r},
             hooksconfig={{"matplotlib": {{"backends": ["agg", "pdf"]}}}},
             excludes=["tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "IPython", "pytest", *{left_out!r}])
# matplotlib keeps its list of the Mac's fonts in the app's own folder (app/installed.py): the packaging tool's own hook
# would give it a new temporary folder at every start, and it would list them again each time.
a.scripts = [s for s in a.scripts if s[0] != "pyi_rth_mplconfig"]
with open({sources!r}, "w", encoding="utf-8") as f:         # where each file came from: whose licences go in
    json.dump(sorted({{str(x[1]) for x in [*a.pure, *a.binaries, *a.datas] if x[1]}}), f)
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name="Timbrescope", console=False, upx=False,
          target_arch="arm64", icon={icon!r})
app = BUNDLE(COLLECT(exe, a.binaries, a.datas, name="Timbrescope", upx=False), name="Timbrescope.app", icon={icon!r},
             bundle_identifier="com.btfosco.timbrescope", version={version!r}, info_plist={info!r})
"""


class CannotBuild(Exception):
    """Why there is no disk image, in words."""


# --- what it refuses -------------------------------------------------------------------------------------------------

def tool_wanted() -> tuple:
    """(name, version) of the packaging tool: the extra `installer` of pyproject.toml, the one place that says it."""
    p = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    name, version = p["project"]["optional-dependencies"]["installer"][0].split("==")
    return name, version


def check_machine(system: str = sys.platform, machine: str = "", python: tuple = sys.version_info[:2]) -> None:
    machine = machine or platform.machine()
    if system != "darwin":
        raise CannotBuild("Timbrescope.app can be built only on a Mac.")
    if machine != "arm64":
        raise CannotBuild(f"The disk image can be built only on an Apple silicon Mac with an arm64 Python. This Python runs as "
                          f"{machine}.")
    if tuple(python) != PYTHON:
        raise CannotBuild(f"Run this script with Python {PYTHON[0]}.{PYTHON[1]}, which is packaged into the app. This is Python "
                          f"{python[0]}.{python[1]}.")


def pins() -> dict:
    """{package: version} of the build environment, as scripts/installer_requirements.txt has them."""
    lines = [x.split()[0].split("==") for x in PINS.read_text(encoding="utf-8").splitlines() if x.strip() and x[0] != "#"]
    return {name: version for name, version in lines}


def _installed(dist: str):
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return None


def check_packages(installed=_installed) -> None:
    """Every package of the build environment in its exact version, the packaging tool among them."""
    name, version = tool_wanted()
    wrong = [f"{dist} {want} is needed, and {installed(dist) or 'none'} is installed" for dist, want in {**pins(), name: version}.items()
             if installed(dist) != want]
    if wrong:
        raise CannotBuild("; ".join(wrong) + '. docs/testing.md, "The installer", says how the environment is made.')


def check_numpy(library=None) -> None:
    """NumPy calculates with Apple's Accelerate, as it does in a checkout on macOS 14 and later. Its own finished file for an
    older macOS has OpenBLAS: slower here, and other last digits, on which a result near a limit can turn."""
    if library is None:
        import numpy
        library = numpy.show_config(mode="dicts")["Build Dependencies"]["blas"]["name"]
    if library != "accelerate":
        raise CannotBuild(f"This NumPy uses {library} instead of Apple's Accelerate, so the app's results would differ from a "
                          f"checkout's. docs/testing.md, \"The installer\", says how it is built.")


def check_out(out: Path) -> None:
    """Outside the repository, or its dist/ folder, which .gitignore names."""
    out, dist = out.resolve(), (ROOT / "dist").resolve()
    if out == dist or dist in out.parents:
        return
    if out == ROOT or ROOT in out.parents:
        raise CannotBuild(f"{out} is inside the repository, and built files must stay out of it. Choose a folder outside it, or "
                          f"omit --out to use dist/, which git ignores.")


def changed_files() -> list:
    """What differs from the commit, as `git status --porcelain` says it."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        raise CannotBuild(f"git could not check for uncommitted changes ({e}). To build anyway, use --as-is.") from None
    if r.returncode:
        raise CannotBuild(f"This is not a git checkout ({r.stderr.strip()}). To build anyway, use --as-is.")
    return r.stdout.splitlines()


def check_clean(changed) -> None:
    if changed:
        more = f" and {len(changed) - 5} more" if len(changed) > 5 else ""
        raise CannotBuild(f"These files differ from the commit: {', '.join(x[3:] for x in changed[:5])}{more}. Commit them "
                          f"first, or use --as-is to build with the uncommitted changes.")


def find_libusb(asked=None) -> Path:
    for p in (asked,) if asked else LIBUSB_AT:
        if Path(p).is_file():
            return Path(p)
    raise CannotBuild(f"No libusb at {asked}." if asked else
                      "No libusb library was found. Give its path with --libusb <file>. docs/testing.md, \"The installer\", says how one is made.")


# --- what goes in ----------------------------------------------------------------------------------------------------

def modules() -> list:
    """Every module of the program by name: some are imported by a name made at run time, which no search finds."""
    out = []
    for top in ("app", "dac", "qa403"):
        for p in sorted((ROOT / top).rglob("*.py")):
            parts = p.relative_to(ROOT).with_suffix("").parts
            out.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return out


def data_files() -> list:
    """(file, folder in the app) of the package data that pyproject.toml names, but for the C source: the app holds the
    library compiled from it."""
    p = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    out = []
    for package, patterns in p["tool"]["setuptools"]["package-data"].items():
        folder = ROOT.joinpath(*package.split("."))
        for pattern in patterns:
            out += [(str(f), str(f.parent.relative_to(ROOT))) for f in sorted(folder.glob(pattern)) if f.suffix != ".c"]
    return out


def tool_env(work: Path, macos: str) -> dict:
    """All that the compiler hears from outside: nothing of the caller's environment."""
    return {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(work), "TMPDIR": str(work), "LC_ALL": "C", "MACOSX_DEPLOYMENT_TARGET": macos}


def compile_native(work: Path, macos: str) -> Path:
    """The DAC measurements' compiled library, built for `macos` and held to its known-answer check before it goes in. A call
    of something that only a newer macOS has is an error."""
    from dac import native
    out = work / native.BUILT_IN.name
    cc, *rest = native.compile_command(CC, out)
    try:
        r = subprocess.run([cc, "-arch", "arm64", "-Werror=unguarded-availability-new", *rest], capture_output=True, text=True, env=tool_env(work, macos))
    except OSError as e:
        raise CannotBuild(f"The DAC measurements' library can't be compiled: {e}.") from None
    if r.returncode:
        raise CannotBuild(f"The DAC measurements' library can't be compiled: {r.stderr.strip()[-600:]}")
    native._known_answer(native._load(out))
    return out


def info_plist(version: str) -> dict:
    return {"CFBundleName": "Timbrescope", "CFBundleDisplayName": "Timbrescope", "CFBundleVersion": version, "NSHighResolutionCapable": True,
            # the window's page comes from the app itself, over http on this Mac: macOS allows an app that only if it says so
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True}}


def package(work: Path, libusb: Path, version: str, macos: str) -> Path:
    """Run the packaging tool; the app it made, in the work folder."""
    from make_app import ICON_PNG, make_icns
    icon, entry, spec = work / "Timbrescope.icns", work / "Timbrescope.py", work / "Timbrescope.spec"
    make_icns(ICON_PNG, icon)
    entry.write_text(ENTRY, encoding="utf-8")
    usb = work / LIBUSB
    shutil.copyfile(libusb.resolve(), usb)
    # (usb1 looks for the library beside itself first)
    binaries = [(str(compile_native(work, macos)), "dac/native"), (str(usb), "usb1")]
    spec.write_text(SPEC.format(entry=str(entry), root=str(ROOT), binaries=binaries, datas=data_files(), modules=modules(),
                                icon=str(icon), version=version, info=info_plist(version), sources=str(work / SOURCES),
                                left_out=BUILD_ONLY), encoding="utf-8")
    # The checkout and the installed packages only, never what the caller's PYTHONPATH adds; nothing in the home folder.
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1", "PYINSTALLER_CONFIG_DIR": str(work / "tool"),
           "MPLCONFIGDIR": str(work / "mpl"), "TIMBRESCOPE_AUDIO_LAYER": "off"}
    r = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--log-level", "WARN", "--distpath", str(work / "made"),
                        "--workpath", str(work / "build"), str(spec)], cwd=work, env=env)
    app = work / "made" / "Timbrescope.app"
    if r.returncode or not app.is_dir():
        raise CannotBuild(f"The packaging tool failed (exit {r.returncode}); what it said is above.")
    return app


def add_licences(app: Path, sources, libusb: Path) -> list:
    """The licence of everything that went in, in Contents/Resources/licences: of each installed package that a source
    file belongs to, of Python and what is built into it, of libusb, and of any other Homebrew package that a library came
    from. Their names. CannotBuild where Python's or libusb's isn't to be found: neither may be passed on without it."""
    dest = app / "Contents" / "Resources" / "licences"
    real = {Path(s).resolve() for s in sources}
    names = set()

    def take(name, files):
        for f in files:
            if re.match(r"LICEN[SC]E|COPYING|COPYRIGHT|NOTICE", f.name) and f.is_file():
                # (a package may hold those of several others, all of one name: their folders tell them apart)
                inner = f.parts[f.parts.index("licenses") + 1:] if "licenses" in f.parts else (f.name,)
                to = dest / name / "-".join(inner)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, to)
                names.add(name)

    for dist in importlib.metadata.distributions():
        files = [Path(dist.locate_file(f)) for f in dist.files or []]
        if any(f.suffix in (".py", ".so") and f.resolve() in real for f in files):
            take(dist.metadata["Name"], files)
    for p in {*real, libusb.resolve(), Path(sys.base_prefix).resolve()}:
        m = re.match(r"(.*/Cellar/([^/]+)/[^/]+)", str(p))
        if m and m.group(2) not in names:
            take(m.group(2), Path(m.group(1)).iterdir())
    base, usb = Path(sys.base_prefix).resolve(), libusb.resolve().parents[1]
    # (a standalone Python: licenses/, a file for each library built into it; else the one that every Python has)
    texts = sorted((base / "licenses").glob("*")) or list((base / "lib" / "python{}.{}".format(*PYTHON)).glob("LICENSE*"))
    for name, files, where in (("Python", texts, base / "licenses"), ("libusb", list(usb.iterdir()), usb)):
        if name.lower() not in {n.lower().split("@")[0] for n in names}:
            take(name, files)
            if name not in names:
                raise CannotBuild(f"No licence text for {name} was found in {where}. The app can't be distributed without it. "
                                  f"docs/testing.md, \"The installer\", says where it comes from.")
    return sorted(names, key=str.lower)


# --- what came out ---------------------------------------------------------------------------------------------------

def _say(*cmd) -> str:
    """What a tool says. A tool that fails has looked at nothing, so its silence is never taken for a good answer."""
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise CannotBuild(f"{' '.join(map(str, cmd))} failed (exit {r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout + r.stderr


def load_commands(p: Path) -> str:
    return _say("otool", "-l", str(p))


def program_files(app: Path) -> list:
    """Every Mach-O file in the app (a link is not a second one)."""
    out = []
    for p in sorted(app.rglob("*")):
        if p.is_file() and not p.is_symlink():
            with open(p, "rb") as f:
                if f.read(4) in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf", b"\xce\xfa\xed\xfe"):
                    out.append(p)
    return out


def _version(text: str) -> tuple:
    """As three numbers: 13.3 is 13.3.0."""
    return (*(int(x) for x in text.split(".")), 0, 0)[:3]


def built_for(said: str) -> list:
    """The macOS versions that `otool -l` says a file was built for (one for each processor in it)."""
    out = []
    for c in said.split("Load command")[1:]:
        m = re.search(r"cmd LC_BUILD_VERSION\n(?:.*\n)*?\s+minos (\S+)", c) or re.search(r"cmd LC_VERSION_MIN_MACOSX\n.*\n\s+version (\S+)", c)
        out += [m.group(1)] if m else []
    return out


def macos_needed(files) -> str:
    """The newest macOS that one of these files was built for, and never older than what the window needs."""
    found = [OLDEST_MACOS]
    for p in files:
        found += built_for(load_commands(p))
    return max(found, key=_version)


def too_new(files, limit: str, said=load_commands) -> list:
    """[(file, the macOS it was built for)] of those that need a newer macOS than `limit`, and of those that don't say
    ("no figure")."""
    out = []
    for p in files:
        found = built_for(said(p))
        most = max(found, key=_version) if found else None
        if most is None or _version(most) > _version(limit):
            out.append((p, most or "no figure"))
    return out


def outside(libraries, rpaths=()) -> list:
    """The paths among a file's libraries and search paths that are neither in the app nor macOS's own."""
    bad = [x for x in libraries if not x.startswith(SYSTEM + INSIDE)]
    return bad + [x for x in rpaths if not (x + "/").startswith(SYSTEM + INSIDE)]


def rpaths_of(said: str) -> list:
    return re.findall(r"cmd LC_RPATH\n.*\n\s+path (.+?) \(offset", said)


def unresolved(p: Path, app: Path, said: str, main_rpaths=()) -> list:
    """The references of a program file to libraries of the app that lead to no file in it. `@rpath` is looked up in the
    file's own search paths and then in the main program's, as macOS does it: the first that leads to a file counts, and that
    file must be the app's."""
    program, real = app / "Contents" / "MacOS", app.resolve()

    def place(ref: str, loader: Path) -> Path:
        for word, at in (("@loader_path", loader), ("@executable_path", program)):
            if ref.startswith(word):
                return at / ref[len(word):].lstrip("/")
        return Path(ref)

    def there(at: Path) -> bool:
        return at.is_file() and real in at.resolve().parents
    bad = []
    for ref in re.findall(LOADS, said):
        if ref.startswith("@rpath/"):
            folders = [place(x, p.parent) for x in rpaths_of(said)] + [place(x, program) for x in main_rpaths]
            found = [at for at in (folder / ref[len("@rpath/"):] for folder in folders) if at.is_file()]
            ok = bool(found) and there(found[0])
        else:
            ok = not ref.startswith(INSIDE) or there(place(ref, p.parent))
        if not ok:
            bad.append(ref)
    return bad


ALGEBRA = (("_core", "_multiarray_umath", True), ("linalg", "_umath_linalg", True), ("linalg", "lapack_lite", False))


def wrong_algebra(app: Path, said=load_commands) -> list:
    """What is wrong with NumPy's modules for linear algebra in the finished app: each must load Apple's Accelerate and no other
    library of that kind (check_numpy asks only what NumPy says of itself). The last of ALGEBRA may be missing. As NumPy is
    built for the app they load macOS's own libraries alone, so one from anywhere else is wrong, whatever its name."""
    out = []
    for folder, name, needed in ALGEBRA:
        files = sorted((app / "Contents" / "Frameworks" / "numpy" / folder).glob(f"{name}.*so"))
        if needed and not files:
            out.append(f"numpy/{folder}/{name} is not in the app")
        for p in files:
            refs = re.findall(LOADS, said(p))
            other = [x for x in refs if not x.startswith(SYSTEM) or re.search(r"blas|lapack|mkl|flame", Path(x).name, re.I)]
            if other or not any(x.startswith("/System/Library/Frameworks/Accelerate.framework/") for x in refs):
                out.append(f"{p.relative_to(app)}: uses {', '.join(other) or 'a library of its own'} instead of only Apple's Accelerate")
    return out


def bad_links(app: Path) -> list:
    """The links in the app that lead nowhere, or out of it."""
    real = app.resolve()
    return [p for p in sorted(app.rglob("*")) if p.is_symlink() and not (p.exists() and real in p.resolve().parents)]


def check_app(app: Path) -> list:
    """What is wrong with the app's program files, a line each: one not for arm64 alone, one without a valid ad-hoc
    signature, one that loads a library from outside the app and macOS, or one that is not there; a link that leads
    out of the app; and a NumPy that calculates with another library than Accelerate. CannotBuild where a tool could not look."""
    wrong = [f"{p.relative_to(app)}: a link that leads to nothing in the app" for p in bad_links(app)] + wrong_algebra(app)
    main_rpaths = rpaths_of(load_commands(app / "Contents" / "MacOS" / "Timbrescope"))
    for p in program_files(app):
        name = p.relative_to(app)
        arch = _say("lipo", "-archs", str(p)).split()
        if arch != ["arm64"]:
            wrong.append(f"{name}: for {' '.join(arch)}, not arm64")
        r = subprocess.run(["codesign", "-v", str(p)], capture_output=True, text=True)
        if r.returncode:
            wrong.append(f"{name}: its signature is not valid: {r.stderr.strip()}")
        elif "Signature=adhoc" not in _say("codesign", "-d", "-vv", str(p)):
            wrong.append(f"{name}: not signed ad hoc")
        said = load_commands(p)
        libraries = re.findall(r"^\t(.+?) \(compatibility", _say("otool", "-L", str(p)), re.M)
        wrong += [f"{name}: loads from {x}" for x in outside(libraries, rpaths_of(said))]
        wrong += [f"{name}: {x} is not in the app" for x in unresolved(p, app, said, main_rpaths)]
    r = subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], capture_output=True, text=True)
    if r.returncode:
        wrong.append(f"the app's signature is not valid: {r.stderr.strip()}")
    return wrong


def refuse_newer(app: Path, macos: str) -> None:
    """CannotBuild naming the program files that need a newer macOS than `macos`."""
    new = too_new(program_files(app), macos)
    if new:
        raise CannotBuild(f"These files need a newer macOS than {macos}:\n  " + "\n  ".join(f"{p.relative_to(app)}: {figure}" for p, figure in new)
                          + "\ndocs/testing.md, \"The installer\", explains how to make an environment that works on that version.")


def check_built(app: Path, macos: str) -> int:
    """How many program files the app has, once each is right and runs on `macos`; CannotBuild naming those that don't."""
    refuse_newer(app, macos)
    wrong = check_app(app)
    if wrong:
        raise CannotBuild("The app failed these checks:\n  " + "\n  ".join(wrong))
    return len(program_files(app))


def finish(app: Path, sources, libusb: Path) -> tuple:
    """The licences and the oldest macOS go in, and the app is sealed again: (macOS, licences)."""
    licences = add_licences(app, sources, libusb)
    plist = app / "Contents" / "Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info["LSMinimumSystemVersion"] = macos = macos_needed(program_files(app))
    plist.write_bytes(plistlib.dumps(info))
    subprocess.run(["codesign", "--force", "-s", "-", str(app)], check=True, capture_output=True)
    return macos, licences


def make_image(app: Path, image: Path, work: Path, version: str) -> None:
    stage = work / "image"
    stage.mkdir()
    subprocess.run(["ditto", str(app), str(stage / app.name)], check=True)
    (stage / "Applications").symlink_to("/Applications")
    subprocess.run(["hdiutil", "create", "-quiet", "-ov", "-volname", f"Timbrescope {version}", "-srcfolder", str(stage),
                    "-fs", "HFS+", "-format", "UDZO", str(image)], check=True)


@contextlib.contextmanager
def attached(image: Path, at: Path):
    """The image's folder, read-only and out of the Finder's sight."""
    at.mkdir()
    subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", str(at), str(image)], check=True)
    try:
        yield at
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", str(at)], check=False)


def _sha256(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_archives(p) -> dict:
    """{file: checksum} of the list that docs/testing.md has checked with shasum."""
    if p is None:
        return {}
    try:
        lines = Path(p).read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise CannotBuild(f"The list of archives can't be read: {e}.") from None
    found = [re.fullmatch(r"([0-9a-f]{64})  (\S+)", x) for x in lines if x.strip()]
    if not found or None in found:
        raise CannotBuild(f"{p} is not a checksum list in the format of shasum -a 256.")
    return {m.group(2): m.group(1) for m in found}


def build_record(image: Path, version: str, macos: str, libusb: Path, archives: dict, changed: list) -> dict:
    """What went into this image and what made it. It stands beside the image, never in the app."""
    sums = {x.split("==")[0]: re.search(r"sha256:(\w+)", x).group(1) for x in PINS.read_text(encoding="utf-8").splitlines() if "--hash" in x}
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    return {"image": image.name, "sha256": _sha256(image), "version": version, "needsMacOS": macos,
            "commit": commit.stdout.strip() or None, "changedFiles": [x[3:] for x in changed],
            "archives": archives, "libusb": {"file": libusb.name, "sha256": _sha256(libusb)},
            "packages": {dist: {"version": _installed(dist), "archiveSha256": sums.get(dist)} for dist in pins()},
            "python": sys.version, "compiler": _say(CC, "--version").splitlines()[0],
            "sdk": _say("/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-version").strip(),
            "builtOn": f"macOS {platform.mac_ver()[0]}, {platform.machine()}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=str(ROOT / "dist"), help="the folder for the app and the disk image, outside the repository (default: its dist/, which git ignores). An existing app and disk image there are replaced.")
    ap.add_argument("--libusb", help=f"the {LIBUSB} to put in (default: Homebrew's, which is built for this Mac's own macOS)")
    ap.add_argument("--min-macos", default=OLDEST_MACOS, metavar="VERSION", help=f"the oldest macOS that the app must support; the build fails and lists any files that need a newer one (default {OLDEST_MACOS}, the oldest the window works on)")
    ap.add_argument("--archives", metavar="FILE", help="the checksum list of the archives used for the environment (see docs/testing.md), to include in the build record")
    ap.add_argument("--as-is", action="store_true", help="build although files differ from the commit")
    args = ap.parse_args(argv)
    if not re.fullmatch(r"\d+(\.\d+){0,2}", args.min_macos) or _version(args.min_macos) < _version(OLDEST_MACOS):
        ap.error(f"--min-macos is a macOS version, {OLDEST_MACOS} or later")
    out = Path(args.out).expanduser()
    try:
        check_machine()
        check_packages()
        check_numpy()
        check_out(out)
        if not args.as_is:
            check_clean(changed_files())
        libusb, archives = find_libusb(args.libusb), read_archives(args.archives)
        from app import APP_VERSION as version
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="timbrescope-installer-") as tmp:
            work = Path(tmp).resolve()
            made = package(work, libusb, version, args.min_macos)
            refuse_newer(made, args.min_macos)
            macos, licences = finish(made, json.loads((work / SOURCES).read_text(encoding="utf-8")), libusb)
            check_built(made, args.min_macos)
            app, image = out / "Timbrescope.app", out / f"Timbrescope-{version}-arm64.dmg"
            if app.exists():
                shutil.rmtree(app)
            subprocess.run(["ditto", str(made), str(app)], check=True)
            finished = work / image.name                    # (nothing of the name of a finished image before it is found right)
            make_image(made, finished, work, version)
            with attached(finished, work / "attached") as at:
                count = check_built(at / app.name, args.min_macos)
            record = out / (image.stem + ".build.json")
            shutil.copyfile(finished, image)
            record.write_text(json.dumps(build_record(image, version, macos, libusb, archives, changed_files()), indent=1) + "\n", encoding="utf-8")
    except CannotBuild as e:
        print(e, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"{e.cmd[0]} failed (exit {e.returncode}): {' '.join(map(str, e.cmd))}", file=sys.stderr)
        return 1
    print(f"Built {app}\n      {image} ({image.stat().st_size / 1e6:.0f} MB)")
    print(f"      {record}")
    print(f"{count} program files checked in the disk image: arm64 only, ad-hoc signed, and using only libraries from the app or macOS")
    print(f"Needs macOS {macos} or later")
    print("Licences:", ", ".join(licences))
    return 0


if __name__ == "__main__":
    sys.exit(main())
