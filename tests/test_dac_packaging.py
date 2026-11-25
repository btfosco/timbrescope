"""The package list in pyproject.toml and the folders under dac/ agree, so that installing the program works: setuptools
refuses a listed package whose folder is missing, and leaves out of the install a folder that is not listed.

pyproject.toml is read by tests/pyproject_reader.py: with tomllib where Python has it (3.11 on) and otherwise by its
small reader, so that the file runs on every Python the program supports (3.9 on).

Nothing here comes from a publication: these are the program's own packaging checks [design 14]."""
from tests.pyproject_reader import ROOT, plain_toml as _plain_toml, setuptools_tables as _setuptools, tomllib


def test_the_reader_without_tomllib_reads_what_tomllib_reads():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    plain = _plain_toml(text)
    assert "dac.dsd" in plain["packages"] and plain["package-data"]["dac.native"] == ["*.c"]
    if tomllib is not None:
        st = tomllib.loads(text)["tool"]["setuptools"]
        assert plain["packages"] == st["packages"] and plain["package-data"] == st["package-data"]


def test_the_reader_takes_true_and_false_and_leaves_out_what_it_cannot_read():
    """Keys setuptools' tables may also hold: a boolean is read, an inline table is left out, and neither stops the
    lists from being read (a boolean made the first reader raise, failing every packaging test)."""
    text = ('[project]\nname = "x"\n[tool.setuptools]\ninclude-package-data = true\nzip-safe = false\n'
            'packages = ["a",\n  "a.b"]  # two\nplatforms = { any = 1 }\n'
            '[tool.setuptools.package-data]\n"a.b" = ["*.c"]\n[tool.other]\npackages = ["no"]\n')
    got = _plain_toml(text)
    assert got == {"include-package-data": True, "zip-safe": False, "packages": ["a", "a.b"],
                   "package-data": {"a.b": ["*.c"]}}
    if tomllib is not None:
        st = tomllib.loads(text)["tool"]["setuptools"]
        assert {k: v for k, v in st.items() if k != "platforms"} == got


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


def test_a_test_run_keeps_the_compiled_library_out_of_the_home_folder():
    """tests/conftest.py points the library's cache at a temporary folder before any test imports dac.native."""
    import os
    from pathlib import Path
    from dac import native
    where = Path(native.cache_dir()).resolve()
    assert os.environ.get("TIMBRESCOPE_NATIVE_DIR", "").strip()
    assert Path.home().resolve() / "Library" not in where.parents
    assert Path.home().resolve() / ".cache" not in where.parents
