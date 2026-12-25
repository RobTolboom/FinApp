"""Gedeelde opzet voor tests die functies uit app/static/app.js draaien
(#105, #78, #80). Laadt app.js met node in een afgeschermde vm-context, met
een nep-document en een fetch die nooit antwoordt. Per geval zet de driver
S.data en S.period en voert hij een uitdrukking uit; de uitkomst komt als
JSON terug. __el(selector) geeft de HTML die een render-functie in dat
element zette, __fire(type, eigenschappen) stuurt een gebeurtenis naar de
handlers van de app en __fetches bevat de verzoeken aan de server (pad,
koppen en body). Zonder node slaan de tests zichzelf over (zie JSTestCase).

Voor asynchrone stappen (#65): de gevallen lopen na elkaar, en geeft een
uitdrukking een belofte, dan wacht de driver erop. __fire geeft een belofte
die klaar is als alle handlers klaar zijn. __replies[pad] is een lijst
antwoorden ({status, body}, of een belofte daarvan) die fetch voor dat pad
een voor een gebruikt; zonder antwoord blijft fetch wachten, zoals altijd.

Op GitHub draaien deze tests in de job JavaScript (.github/workflows/
controle.yml); de Python-containers hebben geen node. Een nieuw testbestand
dat deze opzet gebruikt, moet daar ook bij.
"""
import json
import os
import shutil
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP_JS = os.path.join(HERE, "..", "app", "static", "app.js")
NODE = shutil.which("node")

DRIVER = r"""
const fs = require("fs"), vm = require("vm");
const els = {}, listeners = {}, fetches = [], replies = {};
const ctx = vm.createContext({
  console, Intl, Date, Math, JSON, Set, Map, Object, Array, String, Number, Blob, Promise,
  // querySelector geeft per selector een nep-element, zodat render-functies
  // hun HTML ergens kwijt kunnen; de test leest die terug via __el.
  // addEventListener bewaart de handlers, zodat __fire ze kan aanroepen.
  document: { addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
              querySelectorAll() { return []; },
              querySelector(sel) { return (els[sel] = els[sel] || { innerHTML: "", value: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {} },
                                                                  querySelector() { return null; }, querySelectorAll() { return []; } }); } },
  // fetch onthoudt elk verzoek (__fetches) en antwoordt alleen met een
  // antwoord uit __replies; anders wacht reload() voor altijd, en dat is goed
  fetch: (path, opt) => {
    const body = opt && opt.body;
    fetches.push({ path, headers: (opt && opt.headers) || {},
                   body: typeof body === "string" ? JSON.parse(body) : body ? "(bestand)" : null });
    const next = (replies[path] || []).shift();
    if (!next) return new Promise(() => {});
    return Promise.resolve(next).then((r) => ({ ok: r.status < 400, status: r.status, json: async () => r.body,
                                               headers: { get() { return null; } } }));
  },
  // timers van de app (zoals een melding van 10 seconden) houden het proces
  // niet op; een onafgehandelde fout laat node nog steeds falen
  setTimeout: (fn, ms, ...a) => { const t = setTimeout(fn, ms, ...a); if (t.unref) t.unref(); return t; },
  clearTimeout,
});
vm.runInContext(fs.readFileSync(process.env.FINAPP_APP_JS, "utf8"), ctx, { filename: "app.js" });
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const out = [];
  for (const c of cases) {
    ctx.__case = c; ctx.__el = (sel) => (els[sel] || {}).innerHTML || "";
    ctx.__fetches = fetches; ctx.__replies = replies;
    // een gebeurtenis op een nep-element: id, value, checked en dataset zoals
    // de handlers ze lezen; closest() geeft het element zelf (een knop)
    ctx.__fire = (type, props) => {
      const target = Object.assign({ id: "", value: "", checked: false, dataset: {} }, props);
      target.closest = () => target;
      return Promise.all((listeners[type] || []).map((fn) => fn({ target, preventDefault() {} })));
    };
    let res = vm.runInContext("S.data = __case.data; S.period = __case.period || '12';" + c.expr, ctx);
    if (res && typeof res.then === "function") res = await res;
    out.push(res);
  }
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exitCode = 1; });
"""


@unittest.skipUnless(NODE, "node is niet geïnstalleerd")
class JSTestCase(unittest.TestCase):
    def run_js(self, cases):
        """Draait de gevallen ({"data", "period", "expr"}) in één node-proces
        en geeft per geval de uitkomst."""
        res = subprocess.run([NODE, "-e", DRIVER], input=json.dumps(cases), capture_output=True, text=True,
                             timeout=60, env=dict(os.environ, FINAPP_APP_JS=APP_JS))
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)
