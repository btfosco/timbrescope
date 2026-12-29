"""pyproject.toml agrees with the program: the package list with the folders under dac/ (setuptools refuses a listed
package whose folder is missing, and leaves out of the install a folder that is not listed), the package data with the
files the program reads from its own folders, and what it says of the Python needed; and it names no licence.

Nothing here comes from a publication: these are the program's own packaging checks [design 14]."""
import fnmatch

from tests.pyproject_reader import ROOT, pyproject, setuptools_tables as _setuptools


def test_every_listed_package_is_a_folder_with_an_init():
    for name in _setuptools()["packages"]:
        d = ROOT.joinpath(*name.split("."))
        assert d.is_dir(), f"pyproject lists {name}, but {d.relative_to(ROOT)} is not a folder"
        assert (d / "__init__.py").is_file(), f"pyproject lists {name}, but it has no __init__.py"


def test_every_package_under_dac_is_listed():
    listed = set(_setuptools()["packages"])
    found = {".".join(p.parent.relative_to(ROOT).parts) for p in (ROOT / "dac").rglob("__init__.py")
             if "__pycache__" not in p.parts}
    assert "dac" in found and "dac.dsd" in found
    missing = sorted(found - listed)
    assert not missing, f"packages under dac/ that pyproject does not list (they would not be installed): {missing}"


def test_package_data_names_listed_packages():
    st = _setuptools()
    for name in st.get("package-data", {}):
        assert name in st["packages"], f"package data given for {name}, which pyproject does not list"


def test_every_file_the_packages_hold_beside_their_code_is_package_data():
    """The window's pages, scripts and icon, the recipes and the C source are read from beside the code (app/server.py,
    app/canned.py, app/terms.py, app/report.py, app/__main__.py, dac/native): each must be installed with it."""
    st = _setuptools()
    packages = {n: ROOT.joinpath(*n.split(".")) for n in st["packages"]}
    held = []
    for top in ("app", "dac", "qa403"):
        for p in sorted((ROOT / top).rglob("*")):
            rel = p.relative_to(ROOT)
            if p.is_dir() or p.suffix in (".py", ".pyc") or any(x.startswith(".") or x == "__pycache__" for x in rel.parts):
                continue
            name, d = max(((n, d) for n, d in packages.items() if d in p.parents), key=lambda x: len(x[1].parts))
            parts = p.relative_to(d).parts                      # (a pattern's * stops at a folder, as setuptools' does)
            if not any(len(g.split("/")) == len(parts) and all(map(fnmatch.fnmatchcase, parts, g.split("/")))
                       for g in st["package-data"].get(name, ())):
                held.append(str(rel))
    assert (ROOT / "app" / "ui" / "icon.png").is_file()
    assert not held, f"files the package data patterns in pyproject.toml leave out of an install: {held}"


def test_what_pyproject_says_of_the_program():
    """The Python the app's code needs (app/controller.py holds an f-string only 3.12 on can read), and the program
    described, not its driver alone."""
    p = pyproject()["project"]
    assert p["requires-python"] == ">=3.12"
    assert "Mac app" in p["description"] and "QA403" in p["description"]


def test_the_program_names_no_licence():
    """The maintainer's decision of 28 December 2026: the program has no licence, all rights are reserved."""
    p = pyproject()["project"]
    assert "license" not in p and "license-files" not in p
    assert not [c for c in p.get("classifiers", ()) if c.startswith("License")]
    assert not (ROOT / "LICENSE").exists()


def test_a_test_run_keeps_the_compiled_library_out_of_the_home_folder():
    """tests/conftest.py points the library's cache at a temporary folder before any test imports dac.native."""
    import os
    from pathlib import Path
    from dac import native
    where = Path(native.cache_dir()).resolve()
    assert os.environ.get("TIMBRESCOPE_NATIVE_DIR", "").strip()
    assert Path.home().resolve() / "Library" not in where.parents
    assert Path.home().resolve() / ".cache" not in where.parents
