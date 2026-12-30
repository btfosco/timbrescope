"""The installed app (Timbrescope.app from the disk image) as far as it can be tested without building it: which compiled
library it loads, its way in (app/installed.py), what scripts/make_installer.py puts in, and what that script refuses.
The build itself, and the start of the app it makes, are not part of the suite (docs/testing.md, "The installer")."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import dac.native as N
from app import installed as I
from conftest import need_native
from tests.pyproject_reader import ROOT, pyproject

sys.path.insert(0, str(ROOT / "scripts"))
import make_installer as MI  # noqa: E402


# ---- the compiled library -------------------------------------------------------------------------------------------

@pytest.fixture
def in_the_app(monkeypatch, tmp_path):
    """dac.native as in the installed app, with an empty cache and any compiler a failure."""
    cache = tmp_path / "cache"
    monkeypatch.setenv(N.ENV_DIR, str(cache))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(N, "find_compiler", lambda cc=None: pytest.fail("a compiler was looked for"))
    N.reset()
    yield cache
    N.reset()


def test_the_installed_app_loads_the_library_built_into_it_and_compiles_nothing(monkeypatch, tmp_path, request):
    need_native()
    built = tmp_path / "app" / N.BUILT_IN.name
    built.parent.mkdir()
    built.write_bytes(N.build(tmp_path / "made").read_bytes())
    cache = request.getfixturevalue("in_the_app")
    monkeypatch.setattr(N, "BUILT_IN", built)
    assert N.available() and N.library_path() == built and N.unavailable_reason() is None
    assert N.splitmix(7, 4).shape == (4,)
    assert not cache.exists()                                        # nothing written, not even a record
    monkeypatch.setenv(N.ENV_SWITCH, "off")
    assert not N.available() and "turned off" in N.unavailable_reason()


def test_the_installed_app_without_its_library_says_so_and_compiles_nothing(in_the_app, monkeypatch, tmp_path):
    monkeypatch.setattr(N, "BUILT_IN", tmp_path / "none.dylib")
    assert not N.available() and N.library_path() is None
    assert N.unavailable_reason().startswith("the compiled library in the app could not be used: ")
    with pytest.raises(N.BuildFailed, match="built in and compiles nothing"):
        N.build(tmp_path / "made")
    assert not in_the_app.exists() and not (tmp_path / "made").exists()


def test_a_checkout_has_no_built_in_library():
    assert not N.installed_app() and not N.BUILT_IN.exists() and N.BUILT_IN.parent == N.SOURCE.parent


# ---- the way in -----------------------------------------------------------------------------------------------------

def opened(tmp_path, body, *args):
    """The app opened as from the Finder in a process of its own, app.__main__.main replaced by `body`: (exit code, the
    log, the alerts)."""
    code = ("import json, sys\nfrom app import installed as I\nalerts = []\n"
            f"def run(argv):\n    print('given', argv, flush=True)\n    {body}\n"
            "code = I.open_app(sys.argv[2:], run=run, alert=lambda *a: alerts.append(a))\n"
            "open(sys.argv[1], 'w').write(json.dumps(alerts))\nsys.exit(code)\n")
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path / "alerts.json"), *args], env=env, cwd=tmp_path,
                       capture_output=True, text=True, timeout=120)
    assert r.stdout == "" and r.stderr == ""                         # everything goes to the log
    return r.returncode, (tmp_path / ".timbrescope" / "app.log").read_text(encoding="utf-8"), json.loads((tmp_path / "alerts.json").read_text())


def test_the_app_opened_starts_as_its_launcher_starts_it_and_logs_where_it_does(tmp_path):
    code, log, alerts = opened(tmp_path, "return 0", "--demo")
    assert code == 0 and alerts == []
    lines = log.splitlines()
    assert re.fullmatch(r"=== \d{4}-\d\d-\d\d \d\d:\d\d:\d\d start", lines[0])
    assert lines[1] == "given ['--front-if-running', '--demo']"
    assert re.fullmatch(r"=== \d{4}-\d\d-\d\d \d\d:\d\d:\d\d exit 0", lines[2]) and len(lines) == 3


@pytest.mark.parametrize("body,code,cause", [
    ("raise RuntimeError('no window: “reason”')", 1, "RuntimeError: no window: “reason”"),
    ("print('Could not open the project X.', file=sys.stderr); return 2", 2, "Could not open the project X."),
    ("sys.exit('stopped here')", 1, "stopped here")])
def test_a_start_that_fails_shows_an_alert_with_the_cause(tmp_path, body, code, cause):
    got, log, alerts = opened(tmp_path, body)
    assert got == code and cause in log and log.splitlines()[-1].endswith(f"exit {code}")
    assert alerts == [[f"Timbrescope stopped with an error ({code})", cause + "\n\nWhat it said is at the end of ~/.timbrescope/app.log."]]


def test_the_app_keeps_matplotlib_s_font_list_with_its_own_files(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path)}
    env.pop("MPLCONFIGDIR", None)
    code = "import os\nfrom app import installed as I\nI.open_app = lambda args: print(os.environ['MPLCONFIGDIR']) or 0\nI.main([])"
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip() == str(tmp_path / ".timbrescope" / "matplotlib"), r.stderr


def test_no_alert_without_a_window_or_when_another_timbrescope_runs(tmp_path):
    from app import __main__ as M
    assert I.ALREADY_RUNNING == M.ALREADY_RUNNING
    assert opened(tmp_path, "return 2", "--headless")[2] == []
    assert opened(tmp_path, "return 3")[2] == []                     # (that start has shown its own)


def test_every_module_the_program_starts_as_a_process_can_be_started_from_the_app():
    started = set()
    for top in ("app", "dac", "qa403"):
        for p in (ROOT / top).rglob("*.py"):
            started |= set(re.findall(r'sys\.executable, "-m", "([\w.]+)"', p.read_text(encoding="utf-8")))
    assert {"app", "dac.sink.guard"} <= started <= set(I.MODULES)
    r = subprocess.run([sys.executable, "-c", "import sys; from app.installed import main; sys.exit(main())", "-m", "dac.sink.guard"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 2 and "usage: python -m dac.sink.guard RECORD GENERATION" in r.stderr
    r = subprocess.run([sys.executable, "-c", "import sys; from app.installed import main; sys.exit(main())", "-m", "http.server"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 2 and "app, app.client, dac.sink.guard; not http.server" in r.stderr


def test_the_server_starts_without_asking_the_network_for_a_name(monkeypatch):
    """In the installed app the question for the name of 127.0.0.1 went unanswered: every start waited 35 s for it."""
    import socket
    from app.server import Handler, _Server
    for ask in ("getfqdn", "gethostbyaddr"):
        monkeypatch.setattr(socket, ask, lambda *a: pytest.fail("a name was looked up"))
    srv = _Server(("127.0.0.1", 0), Handler)
    try:
        assert srv.server_address[1] == srv.server_port > 0 and srv.server_name == "127.0.0.1"
    finally:
        srv.server_close()


# ---- what goes in ---------------------------------------------------------------------------------------------------

def test_every_module_and_every_file_the_program_reads_goes_in_where_it_looks_for_it():
    mods = set(MI.modules())
    assert {"app", "app.__main__", "app.installed", "dac.sink.guard", "dac.sink.coreaudio", "dac.meas.aes17", "qa403.transport"} <= mods
    placed = {(ROOT / folder / Path(f).name) for f, folder in MI.data_files()}
    assert placed == {Path(f) for f, _ in MI.data_files()}           # (in the app the same folders lie beside the modules)
    held = {p for top in ("app", "dac", "qa403") for p in (ROOT / top).rglob("*") if p.is_file()
            and p.suffix not in (".py", ".pyc") and not any(x.startswith(".") or x == "__pycache__" for x in p.relative_to(ROOT).parts)}
    assert held - placed == {N.SOURCE}                               # the library compiled from it goes in instead


def test_the_packaging_tool_is_named_once_with_an_exact_version():
    name, version = MI.tool_wanted()
    assert re.fullmatch(r"\d+(\.\d+)+", version)
    assert pyproject()["project"]["optional-dependencies"]["installer"] == [f"{name}=={version}"]
    assert re.search(rf"{name} {re.escape(version)}\b", (ROOT / "scripts" / "README.md").read_text(encoding="utf-8"), re.I)


# ---- what the script refuses ----------------------------------------------------------------------------------------

def test_it_builds_only_on_apple_silicon_with_python_3_13():
    MI.check_machine("darwin", "arm64", (3, 13))
    for args, why in ((("linux", "x86_64", (3, 13)), "only on a Mac"),
                      (("darwin", "x86_64", (3, 13)), "Apple silicon only, and this Python runs as x86_64"),
                      (("darwin", "arm64", (3, 12)), "must be 3.13: this one is 3.12")):
        with pytest.raises(MI.CannotBuild, match=why):
            MI.check_machine(*args)


def test_it_wants_the_exact_tool_and_every_package():
    name, version = MI.tool_wanted()
    have = {name: version, **{d: "1" for d in MI.NEEDED}}
    MI.check_packages(have.get)
    with pytest.raises(MI.CannotBuild, match=f"{name} {version} is needed, and 1.0 is installed"):
        MI.check_packages({**have, name: "1.0"}.get)
    with pytest.raises(MI.CannotBuild, match="Not installed: pywebview"):
        MI.check_packages({**have, "pywebview": None}.get)


def test_no_binary_goes_where_git_would_take_it(tmp_path):
    MI.check_out(tmp_path)
    MI.check_out(ROOT / "dist")
    MI.check_out(ROOT / "dist" / "x")
    assert "dist/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for bad in (ROOT, ROOT / "app", ROOT / "docs" / "dist"):
        with pytest.raises(MI.CannotBuild, match="inside the repository"):
            MI.check_out(bad)


def test_it_builds_from_the_commit_and_names_what_differs():
    MI.check_clean([])
    with pytest.raises(MI.CannotBuild, match=r"differ from the commit: app/x.py, new.txt\. .*--as-is"):
        MI.check_clean([" M app/x.py", "?? new.txt"])
    with pytest.raises(MI.CannotBuild, match="and 2 more"):
        MI.check_clean([f" M f{i}" for i in range(7)])


def test_a_missing_libusb_is_said(tmp_path, monkeypatch):
    with pytest.raises(MI.CannotBuild, match="No libusb at"):
        MI.find_libusb(tmp_path / "libusb-1.0.dylib")
    monkeypatch.setattr(MI, "LIBUSB_AT", ())
    with pytest.raises(MI.CannotBuild, match="--libusb <file>"):
        MI.find_libusb()
    (tmp_path / "libusb-1.0.dylib").write_bytes(b"x")
    assert MI.find_libusb(tmp_path / "libusb-1.0.dylib").is_file()


# ---- what it reads of the program files -----------------------------------------------------------------------------

def test_the_oldest_macos_is_read_from_the_load_commands():
    said = ("x:\nLoad command 8\n      cmd LC_BUILD_VERSION\n  cmdsize 32\n platform 1\n    minos 14.0\n      sdk 15.5\n   ntools 1\n     tool 3\n"
            "  version 1115.7.3\nLoad command 9\n      cmd LC_SOURCE_VERSION\n  cmdsize 16\n  version 99.0\n"
            "Load command 10\n      cmd LC_VERSION_MIN_MACOSX\n  cmdsize 16\n  version 10.9\n      sdk 11.0\n")
    assert MI.built_for(said) == ["14.0", "10.9"]
    assert MI.macos_needed([]) == MI.OLDEST_MACOS == "13.3"


def test_a_file_that_needs_a_newer_macos_fails_the_build_by_name(monkeypatch, tmp_path, capsys):
    build = "Load command 8\n      cmd LC_BUILD_VERSION\n  cmdsize 32\n platform 1\n    minos {}\n      sdk 15.5\n"
    said = {"a.so": build.format("11.0"), "b.so": build.format("13.3"), "numpy.so": build.format("14.0"), "none.so": "Load command 1\n",
            "both.so": build.format("11.0") + build.format("13.4")}
    assert MI.too_new(said, "13.3", said.get) == [("numpy.so", "14.0"), ("none.so", "no figure"), ("both.so", "13.4")]
    assert MI.too_new(["numpy.so", "both.so"], "14.0", said.get) == [] and MI.too_new(["a.so"], "9.10", said.get) == [("a.so", "11.0")]

    # the build as a whole, up to that check: no image, and the file named with its figure
    def packaged(work, libusb, version, macos):
        assert macos == "13.3"
        app = work / "Timbrescope.app"
        app.mkdir()
        return app
    for name in ("check_machine", "check_packages"):
        monkeypatch.setattr(MI, name, lambda: None)
    (tmp_path / MI.LIBUSB).write_bytes(b"x")
    monkeypatch.setattr(MI, "package", packaged)
    monkeypatch.setattr(MI, "program_files", lambda app: [app / "numpy.so"])
    monkeypatch.setattr(MI, "load_commands", lambda p: said[p.name])
    monkeypatch.setattr(MI.too_new, "__defaults__", (lambda p: said[p.name],))
    monkeypatch.setattr(MI, "finish", lambda *a: pytest.fail("it went on"))
    out = tmp_path / "out"
    assert MI.main(["--as-is", "--out", str(out), "--libusb", str(tmp_path / MI.LIBUSB)]) == 1
    err = capsys.readouterr().err
    assert "need a newer macOS than 13.3" in err and "numpy.so: 14.0" in err and list(out.iterdir()) == []
    for bad in ("13.2", "x", "13.3-beta"):
        with pytest.raises(SystemExit):
            MI.main(["--min-macos", bad])


def test_python_and_libusb_go_in_only_with_their_licences(monkeypatch, tmp_path):
    base, usb = tmp_path / "python", tmp_path / "libusb"
    for p, text in ((base / "licenses" / "LICENSE.openssl-3.txt", "O"), (base / "lib" / "python3.13" / "LICENSE.txt", "P"), (usb / "COPYING", "U"), (usb / "lib" / MI.LIBUSB, "x")):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    monkeypatch.setattr(MI.sys, "base_prefix", str(base))
    monkeypatch.setattr(MI.importlib.metadata, "distributions", lambda: [])
    at = lambda app: {str(p.relative_to(app / "Contents" / "Resources" / "licences")) for p in app.rglob("*") if p.is_file()}      # noqa: E731
    assert MI.add_licences(tmp_path / "1.app", [], usb / "lib" / MI.LIBUSB) == ["libusb", "Python"]
    assert at(tmp_path / "1.app") == {"Python/LICENSE.openssl-3.txt", "libusb/COPYING"}
    (base / "licenses" / "LICENSE.openssl-3.txt").unlink()
    MI.add_licences(tmp_path / "2.app", [], usb / "lib" / MI.LIBUSB)
    assert at(tmp_path / "2.app") == {"Python/LICENSE.txt", "libusb/COPYING"}
    (usb / "COPYING").unlink()
    with pytest.raises(MI.CannotBuild, match="No licence of libusb"):
        MI.add_licences(tmp_path / "3.app", [], usb / "lib" / MI.LIBUSB)


def test_a_library_from_elsewhere_on_the_mac_is_found():
    good = ["@rpath/libssl.3.dylib", "@loader_path/../x.dylib", "/usr/lib/libSystem.B.dylib", "/System/Library/Frameworks/IOKit.framework/IOKit"]
    assert MI.outside(good, ["@loader_path/..", "@executable_path"]) == []
    bad = ["/opt/homebrew/opt/libusb/lib/libusb-1.0.0.dylib", "/usr/local/lib/x.dylib", "libx.dylib"]
    assert MI.outside(good + bad, ["/opt/homebrew/lib"]) == [*bad, "/opt/homebrew/lib"]
