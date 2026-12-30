"""The installed app (Timbrescope.app from the disk image) as far as it can be tested without building it: which compiled
library it loads, its way in (app/installed.py), what scripts/make_installer.py puts in, and what that script refuses.
The build itself, and the start of the app it makes, are not part of the suite (docs/testing.md, "The installer")."""
import hashlib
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
    assert N.unavailable_reason().startswith("the app’s compiled library could not be used (")
    with pytest.raises(N.BuildFailed, match="built in and compiles nothing"):
        N.build(tmp_path / "made")
    assert not in_the_app.exists() and not (tmp_path / "made").exists()


@pytest.mark.parametrize("order", [1, 3])
def test_a_library_that_is_wrong_in_one_order_of_interpolation_is_not_used(monkeypatch, order):
    need_native()
    lib, real = N._load(N.library_path()), N._resample_rows
    N._known_answer(lib)

    def wrong(lib, xs, pos, table, n_frac, reach, o):
        return real(lib, xs, pos, table, n_frac, reach, o) + (1e-6 if o == order else 0.0)
    monkeypatch.setattr(N, "_resample_rows", wrong)
    with pytest.raises(N.BuildFailed, match="resampler"):
        N._known_answer(lib)


def test_the_installed_app_without_its_library_says_so_in_the_log_and_the_window(monkeypatch, tmp_path, capfd):
    from app import controller as C
    from app.store import Store
    # (a checkout says nothing here, whatever it has)
    c = C.Controller(Store(tmp_path / "a", config_dir=tmp_path / "ac"), demo=True)
    assert c.state()["app"]["slow"] is None
    c.shutdown()
    monkeypatch.setattr(C, "installed_app", lambda: True)
    monkeypatch.setattr(N, "unavailable_reason", lambda: "the compiled library in the app could not be used: no such file")
    c = C.Controller(Store(tmp_path / "b", config_dir=tmp_path / "bc"), demo=True)
    said = c.state()["app"]["slow"]
    c.shutdown()
    assert "much longer" in said and "no such file" in said and said in (tmp_path / "bc" / "events.log").read_text(encoding="utf-8") and said in capfd.readouterr().out
    page = (ROOT / "app" / "ui" / "js" / "pages.js").read_text(encoding="utf-8")
    assert "(st.app || {}).slow) out.push(`<div class=\"banner warn\"" in page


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
    assert alerts == [[f"Timbrescope stopped because of an error (code {code})", cause + "\n\nFor details, see the end of ~/.timbrescope/app.log."]]


def test_the_app_keeps_matplotlib_s_font_list_with_its_own_files(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path)}
    env.pop("MPLCONFIGDIR", None)
    code = "import os\nfrom app import installed as I\nI.open_app = lambda args: print(os.environ['MPLCONFIGDIR']) or 0\nI.main([])"
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip() == str(tmp_path / ".timbrescope" / "matplotlib"), r.stderr


@pytest.mark.parametrize("which", ["not made", "not read"])
def test_a_documents_folder_that_macos_refuses_is_an_alert_with_the_cause(tmp_path, which):
    """As where the answer to macOS's question was no: the folder can't be made there, or not be read."""
    at = tmp_path / "Documents" / ("" if which == "not made" else "Timbrescope")
    at.mkdir(parents=True)
    at.chmod(0o500 if which == "not made" else 0o000)
    try:
        code, log, alerts = opened(tmp_path, "from app.__main__ import main; return main(argv)", "--demo", "--no-connect", "--port", "0")
    finally:
        at.chmod(0o755)
    (title, text), = alerts
    root = tmp_path / "Documents" / "Timbrescope"
    assert code == 2 and "Traceback" not in log
    assert text.startswith(f"Timbrescope can’t use its projects folder {root}: Permission denied. In System Settings, under Privacy & Security, allow Timbrescope to use the Documents folder.")


def test_a_helper_process_is_sent_on_before_anything_else(monkeypatch):
    did = []
    monkeypatch.setattr(I.multiprocessing, "freeze_support", lambda: did.append("freeze_support"))
    monkeypatch.setattr(I.platform, "mac_ver", lambda: did.append("macOS") or ("26.0", ("", "", ""), "arm64"))
    monkeypatch.setattr(I.uninstall, "remember_start", lambda: did.append("start"))
    monkeypatch.setattr(I, "_own_font_list", lambda: None)
    monkeypatch.setattr(I, "open_app", lambda args: did.append("open") or 0)
    assert I.main([]) == 0 and did == ["freeze_support", "macOS", "start", "open"]


def test_an_older_macos_is_told_why_before_anything_is_loaded(tmp_path):
    assert I.too_old("13.2.1") and I.too_old("12") and not I.too_old("13.3") and not I.too_old("13.3.0") and not I.too_old("14") and not I.too_old("")
    code = ("import sys, json\nfrom app import installed as I\nbefore = {'numpy', 'app.controller', 'webview'} & set(sys.modules)\nsaid = []\n"
            "I.platform.mac_ver = lambda: ('12.7.6', ('', '', ''), 'arm64')\nI._alert = lambda *a: said.append(a)\nI.open_app = I.run_module = lambda *a: 99\n"
            "codes = [I.main(a) for a in ([], ['--headless'], ['-m', 'app'])]\n"
            "print(json.dumps([codes, said, sorted(before | {'numpy', 'app.controller', 'webview'} & set(sys.modules))]))")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=60)
    text = "Timbrescope needs macOS 13.3 or later. This Mac has macOS 12.7.6."
    assert json.loads(r.stdout) == [[1, 1, 1], [["Timbrescope can’t open on this Mac", text]], []], r.stderr
    assert r.stderr.count(text) == 3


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
    assert r.returncode == 2 and "http.server can't be run with -m. Available modules: app, app.client, dac.sink.guard." in r.stderr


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
                      (("darwin", "x86_64", (3, 13)), "only on an Apple silicon Mac with an arm64 Python. This Python runs as x86_64"),
                      (("darwin", "arm64", (3, 12)), "with Python 3.13, .* This is Python 3.12")):
        with pytest.raises(MI.CannotBuild, match=why):
            MI.check_machine(*args)


def test_it_wants_every_package_in_its_exact_version():
    name, version = MI.tool_wanted()
    have = MI.pins()
    assert len(have) > 20 and have[name] == version
    MI.check_packages(have.get)
    with pytest.raises(MI.CannotBuild, match=f"{name} {version} is needed, and 1.0 is installed"):
        MI.check_packages({**have, name: "1.0"}.get)
    for dist, want in have.items():                                  # each one, and what the tool itself needs
        with pytest.raises(MI.CannotBuild, match=re.escape(f"{dist} {want} is needed, and none is installed")):
            MI.check_packages({**have, dist: None}.get)
    with pytest.raises(MI.CannotBuild, match=re.escape(f"numpy {have['numpy']} is needed, and 1.26.0 is installed")):
        MI.check_packages({**have, "numpy": "1.26.0"}.get)


def test_the_pins_agree_with_pyproject_and_the_steps():
    pins, project = MI.pins(), pyproject()["project"]
    asked = [*project["dependencies"], *project["optional-dependencies"]["app"], *project["optional-dependencies"]["installer"]]
    for line in asked:
        name, how, version = re.fullmatch(r"([\w.-]+)(>=|==)([\d.]+)", line).groups()
        have = [int(x) for x in pins[name].split(".")]
        least = [int(x) for x in version.split(".")]
        assert have == least if how == "==" else have >= least, line
    assert all(re.fullmatch(r"\S+==\S+ --hash=sha256:[0-9a-f]{64}( --config-settings \"[^\"]+\")*", x) for x in MI.PINS.read_text(encoding="utf-8").splitlines() if x and x[0] != "#")
    doc = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    part = doc[doc.index("## The installer"):doc.index("## Checks on a real analyzer")]
    named = dict(re.findall(r"`([\w.-]+)==([\d.]+)`", part))
    assert set(named) >= {"pyinstaller", "numpy", "matplotlib", "pywebview", "pyobjc-core", "libusb1"}
    assert {k: pins[k] for k in named} == named
    # libusb is compiled as the app's own library is: for arm64 and this macOS alone, in an environment of its own
    assert f"MACOSX_DEPLOYMENT_TARGET={MI.OLDEST_MACOS}" in part and "env -i " in part and "-arch arm64" in part and "-Werror=unguarded-availability-new" in part


def test_the_app_calculates_with_the_same_library_as_a_checkout():
    """NumPy's file for macOS 11 to 13 brings OpenBLAS: slower here, and other last digits than a checkout's. A check on a DSD
    loop then said "failed" where it is confirmed. Its own source, built for this macOS, uses Apple's Accelerate as the file
    for macOS 14 and later does."""
    MI.check_numpy("accelerate")
    for other in ("scipy-openblas", "none"):
        with pytest.raises(MI.CannotBuild, match=f"This NumPy uses {other} instead of Apple's Accelerate"):
            MI.check_numpy(other)
    line = next(x for x in MI.PINS.read_text(encoding="utf-8").splitlines() if x.startswith("numpy=="))
    assert {"setup-args=-Dblas=accelerate", "setup-args=-Duse-ilp64=true", "setup-args=-Dallow-noblas=false"} <= set(re.findall(r'--config-settings "([^"]+)"', line))
    # what builds it is there before it, and the steps take its source, never a finished file
    doc = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    first = re.search(r'grep -E "\^\((.+?)\)=="', doc).group(1).split("|")
    assert set(first) >= {"setuptools", "cython", "meson", "meson-python", "ninja"} and set(first) <= set(MI.pins())
    assert "--no-binary numpy" in doc and "CXX=/usr/bin/c++" in doc
    # and none of it goes into the app: fontTools takes Cython along where it finds it
    assert set(MI.BUILD_ONLY) >= {"setuptools", "Cython", "mesonpy", "mesonbuild", "ninja", "pyproject_metadata"}
    spec = MI.SPEC.format(entry="", root="", binaries=[], datas=[], modules=[], icon="", version="", info={}, sources="", left_out=MI.BUILD_ONLY)
    assert all(repr(x) in spec[spec.index("excludes="):spec.index("a.scripts")] for x in MI.BUILD_ONLY)


@pytest.mark.parametrize("shell", ["/bin/sh", "/bin/bash", "/bin/zsh"])
def test_the_steps_start_in_new_folders_and_stop_at_the_first_failure(tmp_path, shell):
    if not os.path.exists(shell):
        pytest.skip(f"no {shell} here")
    doc = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    part = doc[doc.index("## The installer"):doc.index("## Checks on a real analyzer")]
    blocks = re.findall(r"```sh\n(.*?)```", part, re.S)
    assert len(blocks) == 3 and not re.findall(r"/tmp/(?!timbrescope-\w+\.XXXXXX)\S*", part) and "mktemp -d" in blocks[0] and "mktemp -d" in blocks[2]
    assert not [x for b in blocks for x in b.splitlines() if re.search(r"\s#\s", x)]        # (zsh at the keyboard takes a comment for words)
    bin, temp, calls = tmp_path / "bin", tmp_path / "temp", tmp_path / "calls"
    bin.mkdir()
    temp.mkdir()
    for name in ("curl", "tar", "mktemp"):
        (bin / name).write_text(f'#!/bin/sh\necho {name} "$@" >> "{calls}"\n' + ('exec /usr/bin/mktemp "$@"\n' if name == "mktemp" else "exit 1\n"))
        (bin / name).chmod(0o755)

    def run(text):
        calls.write_text("")
        r = subprocess.run([shell], input=text.replace("/tmp/", f"{temp}/"), env={"PATH": f"{bin}:/usr/bin:/bin", "HOME": str(tmp_path)}, cwd=tmp_path,
                           capture_output=True, text=True, timeout=60)
        return [x.split()[0] for x in calls.read_text().splitlines()], r.stdout + r.stderr
    # a download that fails: nothing after it, and no second block on what is not there
    assert run(blocks[0])[0] == ["mktemp", "curl"], run(blocks[0])[1]
    assert run(blocks[0] + blocks[1])[0] == ["mktemp", "curl"]
    assert all(os.listdir(d) == [] for d in temp.iterdir()) and len(list(temp.iterdir())) == 2       # (a new folder each time)
    # no folder: nothing at all, and nothing in the folder one stands in
    (bin / "mktemp").write_text("#!/bin/sh\nexit 1\n")
    here = set(os.listdir(tmp_path))
    assert run("".join(blocks))[0] == [] and set(os.listdir(tmp_path)) == here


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
    assert MI.macos_needed([]) == MI.OLDEST_MACOS == I.OLDEST_MACOS == "13.3"


def test_a_version_is_three_numbers():
    build = "Load command 8\n      cmd LC_BUILD_VERSION\n  cmdsize 32\n platform 1\n    minos {}\n      sdk 15.5\n"
    assert MI._version("13.3") == MI._version("13.3.0") == (13, 3, 0) and MI._version("14") == MI._version("14.0") == (14, 0, 0)
    for limit, file in (("13.3", "13.3.0"), ("13.3.0", "13.3"), ("14", "14.0"), ("14.0", "14")):
        assert MI.too_new(["x"], limit, lambda p: build.format(file)) == []
    assert MI.too_new(["x"], "13.3", lambda p: build.format("13.3.1")) == [("x", "13.3.1")]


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
    for name in ("check_machine", "check_packages", "check_numpy"):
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
    with pytest.raises(MI.CannotBuild, match="No licence text for libusb"):
        MI.add_licences(tmp_path / "3.app", [], usb / "lib" / MI.LIBUSB)


def test_a_library_from_elsewhere_on_the_mac_is_found():
    good = ["@rpath/libssl.3.dylib", "@loader_path/../x.dylib", "/usr/lib/libSystem.B.dylib", "/System/Library/Frameworks/IOKit.framework/IOKit"]
    assert MI.outside(good, ["@loader_path/..", "@executable_path"]) == []
    bad = ["/opt/homebrew/opt/libusb/lib/libusb-1.0.0.dylib", "/usr/local/lib/x.dylib", "libx.dylib"]
    assert MI.outside(good + bad, ["/opt/homebrew/lib"]) == [*bad, "/opt/homebrew/lib"]


def loads(*refs, rpaths=()):
    return "".join(f"Load command 1\n          cmd LC_LOAD_DYLIB\n      cmdsize 56\n         name {x} (offset 24)\n" for x in refs) + "".join(
        f"Load command 2\n          cmd LC_RPATH\n      cmdsize 32\n         path {x} (offset 12)\n" for x in rpaths)


def test_a_reference_into_the_app_leads_to_a_file_in_it(tmp_path):
    app = tmp_path / "T.app"
    lib = app / "Contents" / "Frameworks" / "numpy" / "x.so"
    for p in (lib, lib.parent / "beside.dylib", lib.parents[1] / "libssl.3.dylib", app / "Contents" / "MacOS" / "Timbrescope", tmp_path / "out.dylib"):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
    good = loads("@loader_path/beside.dylib", "@rpath/libssl.3.dylib", "@executable_path/../Frameworks/libssl.3.dylib", "/usr/lib/libz.1.dylib", rpaths=("@loader_path/..",))
    assert MI.unresolved(lib, app, good) == []
    assert MI.unresolved(lib, app, loads("@rpath/libssl.3.dylib")) == ["@rpath/libssl.3.dylib"]          # (no search path leads to it)
    assert MI.unresolved(lib, app, loads("@rpath/libssl.3.dylib"), ["@executable_path/../Frameworks"]) == []
    bad = ("@loader_path/none.dylib", "@rpath/none.dylib", "@executable_path/none.dylib", "@loader_path/../../../../out.dylib")
    assert MI.unresolved(lib, app, loads(*bad, rpaths=("@loader_path/..",))) == list(bad)
    # of several search paths the first that leads to a file counts, as macOS takes it: the file's own before the main program's
    (tmp_path / "libssl.3.dylib").write_text("x")
    out, within = "@loader_path/../../../..", "@loader_path/.."
    ssl = "@rpath/libssl.3.dylib"
    assert MI.unresolved(lib, app, loads(ssl, rpaths=(out, within))) == [ssl] and MI.unresolved(lib, app, loads(ssl, rpaths=(within, out))) == []
    assert MI.unresolved(lib, app, loads(ssl, rpaths=(out,)), ["@executable_path/../Frameworks"]) == [ssl]
    assert MI.unresolved(lib, app, loads(ssl, rpaths=("@loader_path/none", within))) == []
    (lib.parent / "link").symlink_to("beside.dylib")
    assert MI.bad_links(app) == []
    (lib.parent / "nothing").symlink_to("gone.dylib")
    (lib.parent / "outside").symlink_to(tmp_path / "out.dylib")
    assert [p.name for p in MI.bad_links(app)] == ["nothing", "outside"]


def test_every_module_of_numpy_s_linear_algebra_uses_accelerate(tmp_path):
    app, numpy = tmp_path, tmp_path / "Contents" / "Frameworks" / "numpy"
    core, linalg, lite = (numpy / x for x in ("_core/_multiarray_umath.cpython-313-darwin.so", "linalg/_umath_linalg.cpython-313-darwin.so", "linalg/lapack_lite.cpython-313-darwin.so"))
    for p in (core, linalg):
        p.parent.mkdir(parents=True)
        p.write_text("x")
    apple = "/System/Library/Frameworks/Accelerate.framework/Versions/A/Accelerate"
    said = {core: loads(apple, "/usr/lib/libc++.1.dylib"), linalg: loads(apple), lite: loads(apple)}
    assert MI.wrong_algebra(app, said.get) == []
    lite.write_text("x")                                             # (NumPy no longer needs it, so it may be missing)
    assert MI.wrong_algebra(app, said.get) == []
    said[linalg], said[lite] = loads("@rpath/libscipy_openblas64_.dylib"), loads("/usr/lib/libSystem.B.dylib")
    assert [x.split(": ")[0] for x in MI.wrong_algebra(app, said.get)] == [str(linalg.relative_to(app)), str(lite.relative_to(app))]
    said[linalg] = loads(apple, "@rpath/liblapack.3.dylib")
    assert "liblapack.3.dylib" in MI.wrong_algebra(app, said.get)[0]
    said[linalg], said[lite] = loads(apple, "@rpath/libblis.dylib"), loads(apple, "/usr/lib/libSystem.B.dylib")      # (under any name)
    assert [x.split(": ")[0] for x in MI.wrong_algebra(app, said.get)] == [str(linalg.relative_to(app))] and "libblis.dylib" in MI.wrong_algebra(app, said.get)[0]
    core.unlink()
    assert MI.wrong_algebra(app, said.get)[0] == "numpy/_core/_multiarray_umath is not in the app"


def test_a_tool_that_fails_is_never_a_good_answer(monkeypatch, tmp_path):
    """otool, lipo or codesign that could not look says nothing, which would read as nothing wrong."""
    p = tmp_path / "x.so"
    p.write_bytes(b"x")
    monkeypatch.setattr(MI.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "no such tool"))
    for look in (MI.load_commands, lambda p: MI.too_new([p], "13.3"), lambda p: MI._say("lipo", "-archs", str(p))):
        with pytest.raises(MI.CannotBuild, match=r"failed \(exit 1\): no such tool"):
            look(p)


def test_the_compiler_hears_nothing_from_outside(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setenv("CFLAGS", "-O0")
    monkeypatch.setenv("CPATH", "/opt/homebrew/include")
    monkeypatch.setenv("SDKROOT", "/x")
    monkeypatch.setattr(MI.subprocess, "run", lambda cmd, **kw: seen.append((cmd, kw["env"])) or subprocess.CompletedProcess(cmd, 0, "", ""))
    monkeypatch.setattr(N, "_load", lambda p: None)
    monkeypatch.setattr(N, "_known_answer", lambda lib: None)
    MI.compile_native(tmp_path, "13.3")
    (cmd, env), = seen
    assert cmd[0] == "/usr/bin/cc" and "-Werror=unguarded-availability-new" in cmd and cmd[cmd.index("-arch") + 1] == "arm64"
    assert env == {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(tmp_path), "TMPDIR": str(tmp_path), "LC_ALL": "C", "MACOSX_DEPLOYMENT_TARGET": "13.3"}


@pytest.mark.skipif(sys.platform != "darwin" or os.uname().machine != "arm64", reason="Apple silicon's own compiler")
def test_the_library_for_the_app_is_built_for_its_oldest_macos(tmp_path):
    need_native()
    out = MI.compile_native(tmp_path.resolve(), MI.OLDEST_MACOS)
    assert MI.built_for(MI.load_commands(out)) == [MI.OLDEST_MACOS] and MI._say("lipo", "-archs", str(out)).split() == ["arm64"]


def test_the_build_record_says_what_went_in(monkeypatch, tmp_path):
    image, usb, sums = tmp_path / "T-1.0-arm64.dmg", tmp_path / MI.LIBUSB, tmp_path / "archives.txt"
    image.write_bytes(b"image")
    usb.write_bytes(b"usb")
    sums.write_text("a" * 64 + "  python.tar.gz\n" + "b" * 64 + "  libusb.tar.bz2\n")
    archives = MI.read_archives(sums)
    assert archives == {"python.tar.gz": "a" * 64, "libusb.tar.bz2": "b" * 64} and MI.read_archives(None) == {}
    monkeypatch.setattr(MI, "_say", lambda *cmd: "Apple clang version 1\nmore" if "--version" in cmd else "15.5\n")
    r = MI.build_record(image, "1.0", "13.3", usb, archives, [" M app/x.py"])
    assert json.loads(json.dumps(r)) == r and r["archives"] == archives and r["changedFiles"] == ["app/x.py"] and r["needsMacOS"] == "13.3"
    assert r["sha256"] == hashlib.sha256(b"image").hexdigest() and r["libusb"]["sha256"] == hashlib.sha256(b"usb").hexdigest()
    assert (r["compiler"], r["sdk"], r["python"]) == ("Apple clang version 1", "15.5", sys.version) and set(r["packages"]) == set(MI.pins())
    assert re.fullmatch(r"[0-9a-f]{64}", r["packages"]["numpy"]["archiveSha256"])
    for text in ("", "nonsense", "a" * 63 + "  x"):
        sums.write_text(text)
        with pytest.raises(MI.CannotBuild, match="not a checksum list"):
            MI.read_archives(sums)
    with pytest.raises(MI.CannotBuild, match="can't be read"):
        MI.read_archives(tmp_path / "none")


# ---- the checkout's own Timbrescope.app, which may stand in the same folder -----------------------------------------------

@pytest.fixture
def make_launcher(monkeypatch, tmp_path):
    """scripts/make_app.py run for a folder: its exit code."""
    import make_app as MA
    (tmp_path / "checkout" / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / "checkout" / ".venv" / "bin" / "python").write_text("x")
    monkeypatch.setattr(MA, "ROOT", tmp_path / "checkout")
    monkeypatch.setattr(MA, "make_icns", lambda png, icns: icns.write_bytes(b"i"))
    monkeypatch.setattr(MA, "_version", lambda: "1.0")

    def run(dest):
        monkeypatch.setattr(sys, "argv", ["make_app.py", "--dest", str(dest)])
        return MA.main()
    return run


def test_the_launcher_replaces_its_own_kind(make_launcher, tmp_path):
    app = tmp_path / "Timbrescope.app"
    assert make_launcher(tmp_path) == 0
    (app / "Contents" / "old").write_text("x")
    assert make_launcher(tmp_path) == 0 and not (app / "Contents" / "old").exists()
    assert (app / "Contents" / "MacOS" / "Timbrescope").read_text().startswith("#!/bin/bash\n# Timbrescope.app: run the app from its checkout")


@pytest.mark.parametrize("what", ["the installed app", "another script", "no program", "a linked program", "a linked app", "a file"])
def test_the_launcher_never_replaces_another_app(make_launcher, tmp_path, capsys, what):
    dest, own = tmp_path / "Applications", tmp_path / "own"
    dest.mkdir()
    assert make_launcher(own) == 0
    app, exe = dest / "Timbrescope.app", dest / "Timbrescope.app" / "Contents" / "MacOS" / "Timbrescope"
    if what == "a linked app":
        app.symlink_to(own / "Timbrescope.app")
    elif what == "a file":
        app.write_text("x")
    else:
        exe.parent.mkdir(parents=True)
        (app / "Contents" / "Info.plist").write_text("mine")
    if what == "the installed app":
        exe.write_bytes(b"\xcf\xfa\xed\xfe\x0c\x00\x00\x01" * 40)
    elif what == "another script":
        exe.write_text("#!/bin/bash\necho hello\n")
    elif what == "a linked program":
        exe.symlink_to(own / "Timbrescope.app" / "Contents" / "MacOS" / "Timbrescope")
    tree = lambda: {str(p.relative_to(tmp_path)): p.read_bytes() if p.is_file() else None for p in [*dest.rglob("*"), *own.rglob("*")]}      # noqa: E731
    before = tree()
    capsys.readouterr()
    assert make_launcher(dest) == 1 and tree() == before
    said = capsys.readouterr().err
    assert str(app) in said and "Nothing was changed" in said and "Move it to another folder" in said and "--dest" in said
