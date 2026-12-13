"""The window's answer to 409 dac_hookup_not_confirmed [design 12.3, 12.6]: a DAC plays only with its own hookup
confirmed, so a refusal for it must leave the person a way on, as the analogue refusal does.

- The page's DAC hookup lapsed between the window's read of it and the run's start: the sheet opens with the checks as
  they now are, and its confirmation starts the run again.
- A recipe whose step plays to the DAC through another hookup than the page's (the DSD recipe started with PCM confirmed
  on the DAC page): the sheet would only confirm PCM again, which the app refuses once more. The window says which step
  and which of the DAC page's settings it needs instead (the program's own rule)."""
import json

import pytest

pytest.importorskip("matplotlib")                    # the app's server pulls in the plots

from test_window_js import window_js_async  # noqa: E402  (skips off macOS)

import dac.native as N  # noqa: E402
from app.client import Client, ClientError  # noqa: E402
from app.controller import Controller  # noqa: E402
from app.server import AppServer  # noqa: E402
from app.store import Store  # noqa: E402

# the run is started without being awaited (main.js go): the promise jobs it queues are let run before the answer
SETTLE = "var settle = async function () { for (var k = 0; k < 50; k++) await Promise.resolve(); };\n"
QUICK_DAC = {"source": "Audio device", "checks": "Rate, level and continuity", "acquisitionS": 0.25}


@pytest.fixture(autouse=True)
def _native_dir(monkeypatch, tmp_path_factory):
    monkeypatch.setenv(N.ENV_DIR, str(tmp_path_factory.getbasetemp() / "native"))
    N.reset()
    yield
    N.reset()


@pytest.fixture
def app(tmp_path):
    ctl = Controller(Store(tmp_path / "data", config_dir=tmp_path / "cfg"), demo=True, fake_realtime=False)
    srv = AppServer(ctl, port=0, api_file=tmp_path / "api.json").start()
    c = Client(api_file=tmp_path / "api.json")
    c.new_project("DAC hookup", dut="device", device="A DAC")
    c.connect()
    c.set(analyzer={"settle": 0.1}, dac=QUICK_DAC)
    yield c, ctl, tmp_path
    ctl.shutdown()
    srv.stop()


def _refusal(fn):
    with pytest.raises(ClientError) as e:
        fn()
    err = e.value
    return {"status": getattr(err, "status", None), "code": getattr(err, "code", None), "message": str(getattr(err, "message", err)),
            "detail": getattr(err, "body", None) or getattr(err, "detail", None) or {}}


def test_a_dac_hookup_that_lapsed_before_the_run_started_opens_the_sheet_and_its_confirmation_runs(app):
    c, ctl, tmp = app
    c.confirm_hookup(key=c.hookup()["key"], by="the fix test")
    confirmed = c.hookup()
    st = ctl.state()
    assert confirmed["confirmed"] and confirmed.get("dac")
    c.revoke_hookup()
    lapsed = c.hookup()
    assert not lapsed["confirmed"]
    ans = window_js_async(tmp, SETTLE + """
      var reads = 0, sent = [], H = [%s, %s];
      QA.S.server.view.page = 'thd';
      QA.get = function (p) { reads += 1; return Promise.resolve(JSON.parse(JSON.stringify(H[reads > 1 ? 1 : 0]))); };
      QA.post = function (p, b) {
        sent.push(p);
        if (p === '/api/v1/run' && sent.length === 1) { var e = new Error('Confirm the DAC hookup before anything plays to the DAC.'); e.code = 'dac_hookup_not_confirmed'; e.detail = { code: e.code }; return Promise.reject(e); }
        if (p === '/api/v1/hookup/confirm') return Promise.resolve(Object.assign({}, H[1], { confirmed: true }));
        return Promise.resolve({ id: 'job' });
      };
      await QA.actions['single'](); await settle();
      var sh = QA.S.ui.sheet, opened = sh ? { key: sh.key, n: sh.checks.length, action: sh.action } : null;
      if (sh) { sh.checks = sh.checks.map(function () { return true; }); await QA.actions['hookup-confirm'](); await settle(); }
      done({ opened: opened, sent: sent, toast: QA.S.ui.toast && QA.S.ui.toast.text });""" % (json.dumps(confirmed), json.dumps(lapsed)),
        st, c.schema())
    assert ans["opened"] == {"key": lapsed["key"], "n": len(lapsed["checks"]), "action": "run"}, ans
    assert ans["sent"] == ["/api/v1/run", "/api/v1/hookup/confirm", "/api/v1/run"], ans


def test_the_dsd_recipe_from_a_confirmed_pcm_hookup_names_the_setting_it_needs_not_the_pcm_sheet(app):
    c, ctl, tmp = app
    c.confirm_hookup(key=c.hookup()["key"], by="the fix test")
    pcm = c.hookup()
    assert pcm["confirmed"] and "|PCM|" in pcm["key"]
    no = _refusal(lambda: c.run_recipe("dac-dsd"))
    assert no["code"] == "dac_hookup_not_confirmed", no
    detail = no["detail"] if isinstance(no["detail"], dict) else {}
    detail = detail.get("error", detail)
    assert detail.get("step") == 0, no
    st = ctl.state()
    ans = window_js_async(tmp, SETTLE + """
      var sent = [], H = %s, D = %s;
      QA.get = function (p) { return Promise.resolve(JSON.parse(JSON.stringify(H))); };
      QA.post = function (p, b) {
        sent.push(p);
        if (p.indexOf('/api/v1/recipes/') === 0) { var e = new Error(D.message); e.code = D.code; e.detail = D; return Promise.reject(e); }
        return Promise.resolve({});
      };
      await QA.actions['recipe-run']({ dataset: { id: 'dac-dsd' } }); await settle();
      // the sequence's own `before` (the warm-up, the volume) is asked first, on its own: the confirmed PCM hookup is not
      // shown again; ticked, Run sends the run
      var first = QA.S.ui.sheet ? { before: !!QA.S.ui.sheet.before, held: !!QA.S.ui.sheet.hookupHeld, checks: QA.S.ui.sheet.checks.length } : null;
      if (QA.S.ui.sheet) { QA.S.ui.sheet.beforeOk = true; await QA.actions['hookup-confirm'](); await settle(); }
      done({ first: first, sheet: !!QA.S.ui.sheet, sent: sent, toast: QA.S.ui.toast && QA.S.ui.toast.text });""" % (json.dumps(pcm), json.dumps(dict(detail, code=no["code"], message=no["message"]))),
        st, c.schema())
    assert ans["first"] == {"before": True, "held": True, "checks": 0}, ans   # what to set first, the PCM checks not again
    assert ans["sent"] == ["/api/v1/recipes/dac-dsd/run"], ans
    assert not ans["sheet"], ans                           # the PCM sheet again would be refused again
    toast = ans["toast"] or ""
    assert "Step 1" in toast and "Set Format to DSD on the DAC: device and path page" in toast, toast
    assert "GET /api/v1/hookup" not in toast, toast        # not the API's own way, which would confirm PCM again
