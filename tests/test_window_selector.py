"""The window selector's figures over the API [design F4/F5 2, 3]: GET /api/v1/windows gives each window's four
costs at a transform length, the very figures qa403.measure.window_costs works out at that length (never a table, so
the Equiripple's are whatever the window is at the time), in Hz too with a rate, and the word "recommended" for exactly
the four of app.settings.WINDOWS_RECOMMENDED; what it can't take is refused in words; the client and its command give
the same."""
import json

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from app import client as CL  # noqa: E402
from app import settings as ST  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import WINDOW_N_LEAST, WINDOW_N_MOST, AppServer  # noqa: E402
from app.store import Store  # noqa: E402
from qa403 import measure as M  # noqa: E402

COSTS = ("mainLobeBins", "enbwBins", "betweenBinsDb", "worstInBinDb", "highestSideLobeDb", "sideLobeAtBins")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("windows")
    ctl = Controller(Store(tmp / "data", config_dir=tmp / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp / "api.json").start()
    yield Client(api_file=tmp / "api.json"), srv
    ctl.shutdown()
    srv.stop()


def _refused(fn, *a, **k):
    with pytest.raises(ClientError) as e:
        fn(*a, **k)
    return e.value


@pytest.mark.parametrize("n", [4096, 65536])
def test_every_window_s_four_costs_are_the_measurement_library_s_at_that_length(app, n):
    c, _ = app
    rate = 48000
    out = c.windows(n, rate=rate)
    assert (out["n"], out["rate"], out["binHz"]) == (n, rate, pytest.approx(rate / n, rel=1e-12))
    assert [w["name"] for w in out["windows"]] == list(ST.WINDOWS)
    assert out["recommended"] == list(ST.WINDOWS_RECOMMENDED)
    for w in out["windows"]:
        want = M.window_costs(ST.WINDOW_KEYS[w["name"]], n)
        assert w["window"] == ST.WINDOW_KEYS[w["name"]] and w["n"] == n
        assert {k: w[k] for k in COSTS} == {k: want.to_json()[k] for k in COSTS}, w["name"]      # the same figures, exactly
        # the widths in Hz are the bins times the bin's width
        for bins, hz in (("mainLobeBins", "mainLobeHz"), ("enbwBins", "enbwHz"), ("sideLobeAtBins", "sideLobeAtHz")):
            assert w[hz] == pytest.approx(w[bins] * rate / n, rel=1e-12), (w["name"], hz)
        # the word, for exactly the four
        assert w["recommended"] is (w["name"] in ST.WINDOWS_RECOMMENDED), w["name"]
    assert sorted(w["name"] for w in out["windows"] if w["recommended"]) == sorted(["Hann", "Blackman-Harris", "Flat top", "Equiripple"])
    # Hann's are known in closed form [Heinzel 2002, C.4]: a main lobe of 4 bins, a noise bandwidth of 1.5, -1.42 dB
    # half-way, -31.5 dB
    hann = next(w for w in out["windows"] if w["name"] == "Hann")
    assert hann["mainLobeBins"] == pytest.approx(4.0, abs=1e-4) and hann["enbwBins"] == pytest.approx(1.5, abs=1e-9)
    assert hann["betweenBinsDb"] == pytest.approx(-1.4236, abs=1e-3) and hann["highestSideLobeDb"] == pytest.approx(-31.47, abs=0.01)
    assert hann["mainLobeHz"] == pytest.approx(4.0 * rate / n, rel=1e-4)


def test_one_window_by_name_and_no_rate_gives_bins_alone(app):
    c, _ = app
    out = c.windows(8192, name="kaiser 14")                         # a name as typed, in any case
    assert [w["name"] for w in out["windows"]] == ["Kaiser 14"] and out["rate"] is None and out["binHz"] is None
    w = out["windows"][0]
    assert w["recommended"] is False and w["mainLobeHz"] is None and w["enbwHz"] is None and w["sideLobeAtHz"] is None
    assert w["highestSideLobeDb"] == M.window_costs("kaiser14", 8192).highest_side_lobe_db
    eq = c.windows(8192, rate=96000, name="Equiripple")["windows"][0]
    assert eq["recommended"] is True and eq["highestSideLobeDb"] == M.window_costs("equiripple", 8192).highest_side_lobe_db
    # an odd length, as a period-matched record has, is taken
    assert c.windows(4099, name="Hann")["windows"][0]["n"] == 4099


def test_a_length_rate_or_name_it_can_t_take_is_refused_in_words(app):
    c, _ = app
    for q, words in (({"n": WINDOW_N_LEAST - 1}, f"from {WINDOW_N_LEAST:,} to {WINDOW_N_MOST:,}"),
                     ({"n": WINDOW_N_MOST + 1}, "1,048,577 points"),
                     ({"n": "65k"}, "a whole number"), ({"n": 4096.5}, "a whole number"), ({}, "give it as ?n=65536"),
                     # digits alone: Python's int() would take each of these
                     ({"n": "1_024"}, "not '1_024'"), ({"n": " 4096 "}, "not ' 4096 '"), ({"n": "+4096"}, "not '+4096'"),
                     ({"n": 4096, "rate": 0}, "above 0"), ({"n": 4096, "rate": "fast"}, "the sample rate in Hz"),
                     ({"n": 4096, "rate": "nan"}, "above 0"), ({"n": 4096, "rate": 1e9}, "at most"),
                     ({"n": 4096, "name": "Blackman"}, "No window 'Blackman': the windows are Rectangle, Bartlett")):
        e = _refused(c.request, "GET", "/api/v1/windows", query=q)
        assert (e.status, e.code) == (400, "bad_query") and words in e.message, (q, e.message)
    assert _refused(c.windows, 32).status == 400                    # the client's own method, the same
    # an empty name is no name, as every empty query value is: all ten (docs/api.md says so)
    every = c.request("GET", "/api/v1/windows", query={"n": 4096, "name": ""})
    assert [w["name"] for w in every["windows"]] == list(ST.WINDOWS)


def test_the_command_line_prints_them(app, monkeypatch, capsys):
    c, srv = app
    monkeypatch.setattr(CL, "Client", lambda: Client(srv.url, srv.token))
    assert CL.main(["windows", "4096", "--rate", "48000"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == json.loads(json.dumps(c.windows(4096, rate=48000)))
    assert CL.main(["windows", "4096", "--name", "Flat top"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [(w["name"], w["recommended"]) for w in out["windows"]] == [("Flat top", True)]
    assert CL.main(["windows", "10"]) == 1                          # refused: the error, and 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "bad_query"


def test_the_schema_route_carries_the_recommended_windows_on_each_window_field(app):
    c, _ = app
    groups = c.schema()["groups"]
    with_win = sorted(g for g, fields in groups.items() if "win" in fields)
    assert with_win == sorted(["thd", "noise", "tvf", "tvl", "maxout", "trend", "gen"])
    for g in with_win:
        assert groups[g]["win"]["recommended"] == list(ST.WINDOWS_RECOMMENDED), g
