// What the settings warn of, refuse and say before a setting is changed (tests/test_ui_rules_protection.py): each text of
// tests/fixtures/ui_protection.json looked for where it belongs, in the state it belongs to. Loaded after tests/rules_walk.js.
//   PROTECT.look(list) -> [what is missing, in words]
// A probe: {main: the lines of 0.57.0's panels.js it stands for, page, set: the settings of its state, js: anything else of
// that state, key: "group.key", "row:Its label", "card:Its title" or "any", place: "warn" | "bad" | "fact" | "text" (the
// row's own text) | "choice" (the choice shown as made) | "popover" (its paragraphs, before any choice), has: the words}
window.PROTECT = (() => {
  const { clean, clone, draw, shown } = RULES;
  const rowOf = (P, key) => {
    if (key === 'any') return P;
    if (key.indexOf('card:') === 0) return Array.prototype.find.call(P.querySelectorAll('.panel'), (p) => clean((p.querySelector('.panel-fold b') || {}).textContent) === key.slice(5));
    if (key.indexOf('row:') === 0) return Array.prototype.find.call(P.querySelectorAll('.row'), (r) => clean((r.querySelector('.row-label span') || {}).textContent) === key.slice(4));
    // (the Stepped frequency sweep's own source is among the choices of dac.source's row)
    const e = P.querySelector('[data-set="' + key + '"], [data-ck="' + key + '"]');
    return e && e.closest('.row, .row-in');
  };
  const one = (p) => {
    const keep = { server: QA.S.server, resultsOn: QA.resultsOn, place: QA.place, dacPartS: QA.dacPartS, c384: QA.S.c384, fieldErr: QA.S.ui.fieldErr, pName: QA.S.ui.pName, settings: QA.settings };
    QA.S.server = clone(keep.server);
    const S = QA.S.server.settings;
    Object.keys(p.set).forEach((g) => Object.assign(S[g], p.set[g]));
    QA.S.server.view.page = p.page;
    QA.settings = () => S;
    QA.resultsOn = () => null;
    QA.closePop(false);
    try {
      if (p.js) (0, eval)(p.js);
      // (a warning, a refusal and a fact: with Show descriptions off; the popover holds its words either way)
      const P = draw(p.page, S, p.place === 'popover'), row = rowOf(P, p.key);
      if (!row) return 'no row';
      let said;
      if (p.place === 'popover') {
        const b = row.querySelector('.info[data-topic]');
        if (!b) return 'no (i)';
        b.scrollIntoView({ block: 'center' });
        QA.openPop(b, 'click');
        const at = document.querySelector('#infoPop .pop-body');
        said = at ? Array.prototype.filter.call(at.children, (x) => x.tagName === 'P').map((x) => clean(x.textContent)).join(' ') : '';
        const cut = at && at.querySelector('dl') && Array.prototype.indexOf.call(at.children, at.querySelector('dl')) < at.querySelectorAll(':scope > p').length;
        if (cut) return 'its choices come first';
      } else if (p.place === 'text') said = clean((row.querySelector('.text') || {}).textContent);
      else if (p.place === 'choice') { const c = row.querySelector('select'), on = row.querySelector('.segs [aria-checked="true"]'); said = clean(c ? c.options[c.selectedIndex].textContent : on ? on.textContent : ''); } else {
        const all = Array.prototype.filter.call(row.querySelectorAll('.hint.' + p.place), (h) => shown(h) && !h.closest('details.fold'));
        said = all.map((h) => clean(h.textContent)).join(' ');
        const sign = { warn: '⚠', bad: '✗' }[p.place];
        if (sign && all.some((h) => clean(h.textContent).indexOf(sign + ' ') !== 0)) return 'without its sign: ' + said;
      }
      const lost = p.has.filter((x) => said.indexOf(x) < 0);
      return lost.length ? 'not there: ' + lost.map((x) => '“' + x + '”').join(', ') + '; there: “' + said.slice(0, 260) + '”' : '';
    } catch (e) { return 'could not be drawn: ' + e.message; } finally {
      QA.closePop(false);
      QA.S.server = keep.server; QA.resultsOn = keep.resultsOn; QA.place = keep.place; QA.dacPartS = keep.dacPartS; QA.S.c384 = keep.c384; QA.S.ui.fieldErr = keep.fieldErr; QA.S.ui.pName = keep.pName; QA.settings = keep.settings;
    }
  };
  const look = (list) => list.map((p) => { const w = one(p); return w && p.page + ', ' + p.key + ', ' + p.place + ' (main ' + p.main.join(', ') + '), ' + JSON.stringify(p.set[p.page] || {}) + ': ' + w; }).filter(Boolean);
  return { look };
})(); true
