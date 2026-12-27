"use strict";

/* FinApp frontend. Alle berekeningen gebeuren hier of in de lokale server. */

const S = {
  data: null,
  tab: "overview",
  settingsTab: "accounts",
  period: "12",
  txFilter: { q: "", cat: "", source: "", flow: "", fixedOnly: false, label: "", month: "", limit: 300 },
  applyToMerchant: true,
  showInactive: false,
};

const EUR = new Intl.NumberFormat("nl-NL", { style: "currency", currency: "EUR" });
const EUR0 = new Intl.NumberFormat("nl-NL", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const MONTHS = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"];

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const eur = (cents, round) => (round ? EUR0 : EUR).format((cents || 0) / 100);
const fmtDate = (iso) => { if (!iso) return ""; const [y, m, d] = iso.split("-"); return `${+d} ${MONTHS[+m - 1]} ${y}`; };
const monthKey = (iso) => iso.slice(0, 7);
const monthLabel = (k) => { const [y, m] = k.split("-"); return `${MONTHS[+m - 1]} '${y.slice(2)}`; };

function toast(msg, ms = 2600) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove("show"), ms);
}

// Een melding met een foutcode (#65) blijft 10 seconden staan, zodat er tijd
// is om de code over te nemen; "Ververs de pagina" na een terugzetting (#17) ook.
function toastError(err) {
  toast(err.message, err.code || (err.data || {}).reason === "restored_meanwhile" ? 10000 : 2600);
}

// Elke POST draagt het generatietoken van de geladen gegevens (#17): na een
// terugzetting of een herstart weigert de server een wijziging van een oude pagina.
async function api(path, body, headers = {}) {
  const opt = body === undefined ? {} : {
    method: "POST",
    headers: Object.assign({ "X-FinApp": "1" }, S.data && S.data.generation ? { "X-FinApp-Generation": S.data.generation } : {},
                           body instanceof Blob ? {} : { "Content-Type": "application/json" }, headers),
    body: body instanceof Blob ? body : JSON.stringify(body),
  };
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw apiError(r.status, j);
  return j;
}

// Koppen met een vastgelegd token, voor een actie die over meerdere verzoeken
// loopt (#17): wisselt de generatie halverwege, dan krijgt de rest 409.
const withToken = (token, headers) => Object.assign({}, headers, token ? { "X-FinApp-Generation": token } : {});

// Een fout van de server: message zoals altijd, met de status en de hele
// JSON erbij (#17), zodat een scherm op een veld als reason kan reageren.
// Bij een onverwachte fout stuurt de server een foutcode mee (#65).
function apiError(status, j) {
  const err = new Error((j && j.error) || "Er ging iets mis");
  err.status = status;
  err.data = j || {};
  if (j && j.code) err.code = j.code;
  return err;
}

/* Haalt de gegevens op; geeft terug of ze in beeld zijn gezet. */
async function reload() {
  // het volgnummer vóór het wachten vastleggen: komt een ouder antwoord pas
  // na een nieuwer binnen, dan toont applyData het niet meer (#45)
  const seq = (S.reloadSeq = (S.reloadSeq || 0) + 1);
  return applyData(seq, await api("/api/data"));
}

/* Zet de gegevens van aanvraag seq in beeld, tenzij er intussen een nieuwere
   aanvraag is gestart. Alles wat na het ophalen gebeurt, staat hier, zodat de
   test het zonder echte fetch kan nagaan. */
function applyData(seq, data) {
  if (seq !== S.reloadSeq) return false;
  // een ander generatietoken (#17): de database is vervangen; open
  // bewerkingen wijzen naar rijen van de vorige en vervallen
  if (S.data && S.data.generation !== data.generation) {
    S.ruleForm = S.ruleFormShown = S.bulkLabel = S.editAsset = S.editPart = S.partDetail = null;
    S.sel = new Set(); S.mMatchDraft = undefined; S.labelMenu = null;
    S.mSettings = S.mQueue = undefined; S.mPending = 0;      // de wachtrij van saveMortgageSettings
  }
  S.data = data;
  // geen open projecten meer (#174): de selectie en de keuzes vervallen, ook
  // als Transacties niet in beeld is, zodat ze niet terugkomen na Weer openen
  if (!openLabels().length) { S.sel = new Set(); S.bulkLabel = null; S.labelMenu = null; }
  // een testuitslag hoort bij de oude gegevens (#50); de invoer blijft staan
  S.ruleTest = null; S.ruleTestSeq = (S.ruleTestSeq || 0) + 1;
  buildPeriodSelect();
  render();
  return true;
}

/* ------------------------------------------------------------ periode */

function addMonths(key, n) {
  let [y, m] = key.split("-").map(Number);
  m += n;
  while (m < 1) { m += 12; y--; }
  while (m > 12) { m -= 12; y++; }
  return `${y}-${String(m).padStart(2, "0")}`;
}

function monthsBetween(a, b) {
  const out = [];
  for (let k = a; k <= b; k = addMonths(k, 1)) out.push(k);
  return out;
}

function buildPeriodSelect() {
  const sel = $("#period");
  const d = S.data;
  const opts = [["3", "Laatste 3 maanden"], ["6", "Laatste 6 maanden"], ["12", "Laatste 12 maanden"], ["24", "Laatste 24 maanden"], ["all", "Alles"]];
  if (d.end_date) {
    const years = new Set(d.transactions.map((t) => t.date.slice(0, 4)));
    [...years].sort().reverse().forEach((y) => opts.push(["y" + y, "Jaar " + y]));
  }
  sel.innerHTML = opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
  if (!opts.some((o) => o[0] === S.period)) S.period = "12";
  sel.value = S.period;
}

/* Tot en met welke datum zijn de gegevens compleet? De vroegste laatste
   datum van de bronnen die je nog gebruikt (bank, Amex). Een bron telt niet
   mee als al haar rekeningen zijn afgesloten, of als ze meer dan STALE_DAYS
   achterloopt (dan staat er al een melding). Per bron geldt de nieuwste datum
   van haar open rekeningen: een afgesloten rekening telt niet mee, en een
   spaarrekening met weinig boekingen maakt geen maand onvolledig. Zonder
   gegevens per rekening geldt de datum van de bron. Geeft ook de datum per bron. */
function coverageEnd() {
  const d = S.data, end = d.end_date;
  const per = [];
  for (const [src, name] of [["bank", "bank"], ["amex", "Amex"]]) {
    const s = d.sources[src];
    if (!s) continue;
    const accts = (d.accounts || []).filter((a) => a.source === src);
    const open = accts.filter((a) => !a.closed);
    if (accts.length && !open.length) continue;
    const to = open.length ? open.map((a) => a.to).sort().pop() : s.to;
    if (dayDiff(to, end) > STALE_DAYS) continue;
    per.push({ name, to });
  }
  const through = per.length ? per.map((p) => p.to).sort()[0] : end;
  return { through, per };
}

/* De laatste volledige maand bij gegevens tot en met 'through': de maand zelf
   als 'through' hooguit twee dagen voor het einde valt, anders de vorige. */
function lastFullMonth(through) {
  const lastDay = new Date(+through.slice(0, 4), +through.slice(5, 7), 0).getDate();
  return +through.slice(8, 10) >= lastDay - 2 ? monthKey(through) : addMonths(monthKey(through), -1);
}

/* Uitleg in de tooltip bij een onvolledige maand k: tot wanneer elke bron in
   die maand loopt. Een bron die de maand al heeft afgesloten, telt niet mee. */
function partialTip(k, cov) {
  const parts = [];
  for (const p of cov.per) {
    const pk = monthKey(p.to);
    if (pk > k || lastFullMonth(p.to) >= k) continue;
    parts.push(pk < k ? `${p.name} nog zonder gegevens` : `${p.name} t/m ${fmtDate(p.to)}`);
  }
  if (!parts.length) parts.push(`t/m ${fmtDate(cov.through)}`);
  return `onvolledig (${parts.join(", ")}), telt niet mee in de gemiddelden`;
}

/* Bepaalt welke maanden meetellen. Onvolledige maanden aan het eind (de
   lopende maand, of een maand waarin een bron nog achterloopt) tellen niet
   mee in gemiddelden, anders drukken ze het maandgemiddelde; ze staan wel in
   'partial', voor de maandgrafiek (#105). Is er in de periode nog geen
   volledige maand, dan is 'months' leeg en 'to' de maand vóór 'from'. */
function periodRange() {
  const d = S.data;
  if (!d.end_date) return null;
  const allTx = d.transactions;
  const firstKey = monthKey(allTx[allTx.length - 1].date);
  const cov = coverageEnd();
  const endKey = monthKey(d.end_date);
  const lastFull = lastFullMonth(cov.through);
  let from, to;
  if (S.period.startsWith("y")) {
    const y = S.period.slice(1);
    // begint je eerste gegevens later in het jaar, dan begint de periode daar,
    // net als bij Laatste 12 maanden en Alles
    from = `${y}-01` < firstKey ? firstKey : `${y}-01`; to = `${y}-12` < lastFull ? `${y}-12` : lastFull;
  } else if (S.period === "all") {
    from = firstKey; to = lastFull;
  } else {
    to = lastFull; from = addMonths(to, -(+S.period) + 1);
    if (from < firstKey) from = firstKey;
  }
  // Bovengrens voor de transactielijst: de lopende maand hoort daar wel bij,
  // maar een gekozen jaar houdt op in december van dat jaar.
  const yearEnd = S.period.startsWith("y") ? `${S.period.slice(1)}-12` : endKey;
  const txTo = yearEnd < endKey ? yearEnd : endKey;
  // nog geen volledige maand in de periode: alles daarin is onvolledig
  if (to < from) to = addMonths(from, -1);
  // onvolledige maanden na de laatste volledige, tot het einde van de
  // gegevens (of van het gekozen jaar): wel in de grafiek, niet in de cijfers.
  // De transactielijst loopt van 'from' tot 'txTo', net als de grafiek.
  const partStart = to === lastFull ? addMonths(lastFull, 1) : from;
  const partial = to === lastFull || to < from ? monthsBetween(partStart > from ? partStart : from, txTo) : [];
  return { from, to, months: monthsBetween(from, to), endKey, txTo, partial, cov };
}

function inRange(t, r) { const k = monthKey(t.date); return k >= r.from && k <= r.to; }

/* ------------------------------------------------------------ helpers */

function catMeta() {
  const m = Object.create(null);   // categorienamen als sleutel, ook "constructor"
  S.data.categories.forEach((c) => (m[c.name] = c));
  return m;
}

// Een keuze in een filter is een categorie ("c:Naam") of een hele hoofdgroep
// ("g:Naam"); het voorvoegsel voorkomt verwarring met een eigen categorie die
// zo heet als een groep (#95). Ontleden gebeurt alleen hier.
function parsePick(v) {
  const s = String(v || "");
  if (s.startsWith("g:")) return { group: s.slice(2), label: s.slice(2) };
  if (s.startsWith("c:")) return { cat: s.slice(2), label: s.slice(2) };
  return {};
}
function matchesPick(pick, t, meta) {
  if (pick.group) return (meta[t.category] || {}).section === pick.group;
  if (pick.cat) return t.category === pick.cat;
  return true;
}

// Opties per hoofdgroep. Zonder groups: een kop per groep (optgroup), want
// een groep is dan niet te kiezen. Met groups (filters): de groep zelf als
// eerste keuze ("Wonen (hele groep)") en de categorieën ingesprongen eronder,
// zonder aparte kop; alle waarden krijgen een voorvoegsel (#95).
function groupedOptions(cats, selected, { groups = false, only = null } = {}) {
  const by = {};
  cats.forEach((c) => (by[c.section] = by[c.section] || []).push(c));
  const indent = "\u00a0\u00a0\u00a0\u00a0";
  return (S.data.sections || []).filter((g) => by[g.name] && (!only || only(g))).map((g) => {
    const opts = by[g.name].map((c) => {
      const v = groups ? "c:" + c.name : c.name;
      return `<option value="${esc(v)}" ${v === selected ? "selected" : ""}>${groups ? indent : ""}${esc(c.name)}</option>`;
    });
    if (!groups) return `<optgroup label="${esc(g.name)}">${opts.join("")}</optgroup>`;
    return `<option value="${esc("g:" + g.name)}" ${"g:" + g.name === selected ? "selected" : ""}>${esc(g.name)} (hele groep)</option>` + opts.join("");
  }).join("");
}

function coverageText() {
  const s = S.data.sources;
  const parts = [];
  if (s.bank) parts.push(`Bank ${fmtDate(s.bank.from)} t/m ${fmtDate(s.bank.to)}`);
  if (s.amex) parts.push(`Amex ${fmtDate(s.amex.from)} t/m ${fmtDate(s.amex.to)}`);
  return parts.join(" · ") || "Nog geen gegevens geïmporteerd";
}

function coverageWarnings(r) {
  const s = S.data.sources, w = [];
  if (!s.bank || !s.amex) {
    if (s.bank && !s.amex) w.push("Er zijn nog geen Amex-transacties geïmporteerd; creditcarduitgaven ontbreken.");
    if (s.amex && !s.bank) w.push("Er zijn nog geen banktransacties geïmporteerd.");
    return w;
  }
  const f = r.from, t = r.to;
  for (const [name, src] of [["Amex", s.amex], ["Bank", s.bank]]) {
    if (monthKey(src.from) > f) w.push(`${name}-gegevens beginnen pas op ${fmtDate(src.from)}; maanden daarvoor zijn onvolledig.`);
    if (monthKey(src.to) < t) w.push(`${name}-gegevens lopen tot ${fmtDate(src.to)}; latere maanden zijn onvolledig.`);
  }
  return w;
}

/* Zo veel dagen mogen gegevens achterlopen voordat er een melding komt. Het
   advies is maandelijks importeren en een creditcardafschrift kan een maand
   naijlen. */
const STALE_DAYS = 45;
/* Vandaag als JJJJ-MM-DD in de tijd van de gebruiker. toISOString() geeft de
   datum in UTC, en die loopt in Nederland na middernacht een of twee uur achter. */
function localToday() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const dayDiff = (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000);

function accountLabel(a) {
  const kind = a.source === "amex" ? "Amex-kaart" : "Bankrekening";
  return a.account ? `${kind} eindigend op ${a.account.slice(-4)}` : kind;
}

/* Meldingen die aansporen om de gegevens actueel te houden: één als alles oud
   is, en één per open rekening die achterloopt op de nieuwste gegevens. */
function staleNotices() {
  const d = S.data;
  const open = (d.accounts || []).filter((a) => !a.closed);
  if (!d.end_date || !open.length) return "";
  const out = [];
  const toImport = '<button class="link small" data-goto="import">Naar Importeren</button>';
  if (dayDiff(d.end_date, localToday()) > STALE_DAYS) {
    out.push(`Je nieuwste gegevens zijn van ${fmtDate(d.end_date)}. Importeer de laatste periode om je overzicht actueel te houden. ${toImport}`);
  }
  for (const a of open) {
    if (dayDiff(a.to, d.end_date) <= STALE_DAYS) continue;
    out.push(`<strong>${esc(accountLabel(a))}</strong> loopt achter: de laatste boeking is van ${fmtDate(a.to)}.
      Importeer de nieuwe periode, of sluit de rekening af als je hem niet meer gebruikt. ${toImport}
      <button class="link small" data-goto="settings" data-settab="accounts">Rekening afsluiten</button>`);
  }
  return out.map((w) => `<div class="notice">${w}</div>`).join("");
}

/* ------------------------------------------------------------ render */

// Mislukt het tekenen van een scherm (#17), dan vervangt een melding de
// inhoud: er blijven geen oude knoppen met id's van vóór een terugzetting staan.
function guarded(tab, draw) {
  return function () {
    try {
      return draw.apply(this, arguments);
    } catch (err) {
      console.error(err);
      $("#tab-" + tab).innerHTML = `<div class="panel"><div class="notice" role="alert">Dit scherm kon niet
        worden getoond. Ververs de pagina.</div></div>`;
    }
  };
}
renderOverview = guarded("overview", renderOverview); renderTrends = guarded("trends", renderTrends);
renderYear = guarded("year", renderYear); renderProjects = guarded("projects", renderProjects);
renderNetworth = guarded("networth", renderNetworth); renderFixed = guarded("fixed", renderFixed);
renderTx = guarded("tx", renderTx); renderImport = guarded("import", renderImport);
renderSettings = guarded("settings", renderSettings);

function render() {
  $("#coverage").textContent = coverageText();
  // tot de eerste gegevens er zijn, staat de navigatie uit (index.html)
  document.querySelectorAll(".tabs button").forEach((b) => { b.classList.toggle("active", b.dataset.tab === S.tab); b.disabled = false; });
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + S.tab));
  const empty = !S.data.transactions.length;
  $("#period").disabled = empty;
  // de periodekeuze geldt niet voor het Jaaroverzicht (eigen jaarkeuze, #100)
  // en niet voor Trends (eigen horizon, #99)
  const ownCtl = (S.tab === "year" || S.tab === "trends") && !empty;
  $("#period-box").hidden = ownCtl;
  const ctl = $("#tabctl");
  ctl.hidden = !ownCtl;
  ctl.innerHTML = !ownCtl ? "" : S.tab === "year" ? yearPickHtml() : horizonHtml();
  if (empty && !["import", "settings"].includes(S.tab)) {
    $("#tab-" + S.tab).innerHTML = `<div class="panel empty"><strong>Nog geen transacties</strong>
      Importeer eerst je exports van de bank en American Express.<br><br>
      <button class="primary" data-goto="import">Naar importeren</button></div>`;
    return;
  }
  ({ overview: renderOverview, trends: renderTrends, year: renderYear, projects: renderProjects, networth: renderNetworth, fixed: renderFixed, tx: renderTx, import: renderImport, settings: renderSettings })[S.tab]();
}

/* ---------- Overzicht */

function renderOverview() {
  const r = periodRange();
  const meta = catMeta();
  const sections = S.data.sections || [];
  const nMonths = r.months.length;
  const inPeriod = S.data.transactions.filter((t) => inRange(t, r));
  const txs = inPeriod.filter((t) => !t.excluded);
  const excl = inPeriod.filter((t) => t.excluded && t.kind !== "transfer");

  // per maand de uitgaven per hoofdgroep en de inkomsten; per categorie de
  // netto bedragen (terugbetalingen binnen een categorie tellen mee)
  const monthly = {};
  r.months.concat(r.partial).forEach((k) => (monthly[k] = { bySec: Object.create(null), income: 0 }));
  const partialSet = new Set(r.partial);
  for (const t of S.data.transactions) {
    const m = partialSet.has(monthKey(t.date)) && !t.excluded ? monthly[monthKey(t.date)] : null;
    if (!m) continue;
    if (t.kind === "expense") { const sec = sectionOf(t.category, meta); m.bySec[sec] = (m.bySec[sec] || 0) - t.amount; }
    else if (t.kind === "income") m.income += t.amount;
  }
  const byCat = Object.create(null), incCat = Object.create(null);
  let exp = 0, inc = 0;
  for (const t of txs) {
    const m = monthly[monthKey(t.date)];
    if (t.kind === "expense") {
      const v = -t.amount, sec = sectionOf(t.category, meta);
      exp += v;
      if (m) m.bySec[sec] = (m.bySec[sec] || 0) + v;
      byCat[t.category] = (byCat[t.category] || 0) + v;
    } else if (t.kind === "income") {
      inc += t.amount;
      if (m) m.income += t.amount;
      incCat[t.category] = (incCat[t.category] || 0) + t.amount;
    }
  }
  const active = S.data.recurring.filter((x) => x.active);
  const fixedNow = active.reduce((a, x) => a + x.monthly, 0);
  // zonder volledige maand geen gemiddelden (#105)
  const avgExp = nMonths ? exp / nMonths : 0, avgInc = nMonths ? inc / nMonths : 0, avgNet = avgInc - avgExp;
  const kpi = (v) => (nMonths ? eur(v, 1) : "–");

  const warns = coverageWarnings(r);
  // 'de lopende maand' alleen als het de maand van de nieuwste gegevens is
  const partName = r.partial.length === 1
    ? (r.partial[0] === r.endKey ? "De lopende maand staat" : `De maand ${monthLabel(r.partial[0])} is onvolledig en staat`)
    : `De onvolledige maanden (${r.partial.map(monthLabel).join(", ")}) staan`;
  const periodTxt = (nMonths ? `${monthLabel(r.from)} t/m ${monthLabel(r.to)} (${nMonths} ${nMonths === 1 ? "maand" : "maanden"})`
    : "Nog geen volledige maand in deze periode") +
    (r.partial.length ? `. ${partName} licht in de grafiek` +
      ` (gegevens ${r.cov.per.length > 1 ? r.cov.per.map((p) => `${p.name} t/m ${fmtDate(p.to)}`).join(", ") : `t/m ${fmtDate(r.cov.through)}`})` +
      ` en ${r.partial.length === 1 ? "telt" : "tellen"} niet mee in de gemiddelden` : "");
  const expSecs = sections.filter((g) => g.kind === "expense");
  const chartMonths = r.months.concat(r.partial), chartSet = new Set(chartMonths);
  const shownSecs = expSecs.filter((g, j) => chartMonths.some((k) => stackValues(monthly[k], expSecs)[j] > 0));
  // de grafiek staat er ook als alleen de onvolledige maanden gegevens hebben
  const hasData = S.data.transactions.some((t) => !t.excluded && (t.kind === "expense" || t.kind === "income") && chartSet.has(monthKey(t.date)));
  const hasIncome = chartMonths.some((k) => monthly[k].income !== 0);
  const incList = sectionList(sections.filter((g) => g.kind === "income"), incCat, nMonths, meta, true);

  $("#tab-overview").innerHTML = `
    ${staleNotices()}
    ${warns.map((w) => `<div class="notice">${esc(w)}</div>`).join("")}
    ${excl.length ? `<div class="notice info">${excl.length} ${excl.length === 1 ? "post" : "posten"} (${eur(-excl.reduce((a, t) => a + t.amount, 0))}) uitgesloten van deze cijfers.
      <button class="link small" data-showexcluded="1">Bekijken</button></div>` : ""}
    <div class="kpis">
      <div class="kpi"><div class="l">Vaste lasten per maand</div><div class="v">${eur(fixedNow, 1)}</div>
        <div class="h">${active.length} actieve posten, ${eur(active.reduce((a, x) => a + x.yearly, 0), 1)} per jaar</div></div>
      <div class="kpi"><div class="l">Gem. uitgaven per maand</div><div class="v">${kpi(avgExp)}</div>
        <div class="h">${nMonths ? `${eur(avgExp * 12, 1)} per jaar, excl. overboekingen` : "Nog geen volledige maand"}</div></div>
      <div class="kpi"><div class="l">Gem. inkomsten per maand</div><div class="v">${kpi(avgInc)}</div>
        <div class="h">${nMonths ? `${eur(avgInc * 12, 1)} per jaar` : "Nog geen volledige maand"}</div></div>
      <div class="kpi"><div class="l">${isDeficit(avgNet) ? "Gem. tekort per maand" : "Gem. overschot per maand"}</div>
        <div class="v ${nMonths ? (isDeficit(avgNet) ? "deficit" : "surplus") : ""}">${kpi(balanceShown(avgNet))}</div>
        <div class="h">${nMonths ? `${eur(balanceShown(avgNet) * 12, 1)} per jaar` : "Nog geen volledige maand"}</div></div>
    </div>
    <div class="grid2">
      <div class="panel">
        <h2>Uitgaven en inkomsten per maand <span class="muted" style="font-weight:400;font-size:12.5px">per hoofdgroep</span></h2>
        ${hasData ? `<div class="legend wrap">${shownSecs.map((g) => `<span><i style="background:${g.color}"></i>${esc(g.name)}</span>`).join("")}
          ${hasIncome ? `<span><svg class="incsym" width="22" height="10" aria-hidden="true"><line x1="1" y1="5" x2="21" y2="5"/><circle cx="11" cy="5" r="3.5"/></svg>Inkomsten</span>` : ""}
          ${r.partial.length ? `<span><svg class="partsym" width="22" height="10" aria-hidden="true"><rect x="6" y="0.5" width="10" height="9" rx="1.5"/></svg>Onvolledige maand</span>` : ""}</div>
        ${sectionChart(chartMonths, monthly, expSecs, hasIncome, partialSet, r.cov)}
        <p class="muted" style="font-size:12px;margin:8px 0 0">${esc(periodTxt)}.${hasIncome ? " Lijn boven de staaf: geld over; lijn in de staaf: meer uitgegeven dan binnengekomen." : ""}</p>`
        : '<p class="muted">Geen gegevens in deze periode.</p>'}
        ${yearTable()}
      </div>
      <div class="panel">
        <h2>Per hoofdgroep <span class="muted" style="font-weight:400;font-size:12.5px">gemiddeld</span></h2>
        ${!nMonths ? '<p class="muted">Nog geen volledige maand in deze periode; de gemiddelden komen er zodra de eerste maand compleet is.</p>'
          : sectionList(expSecs, byCat, nMonths, meta, false) || '<p class="muted">Geen uitgaven in deze periode.</p>'}
        ${nMonths && incList ? `<h3>Inkomsten</h3>${incList}` : ""}
        <p class="muted" style="font-size:12px;margin:12px 0 0">De balk van een hoofdgroep loopt tot de grootste groep; de tinten zijn de categorieën.
          Uitgeklapt tonen de dunne balkjes het aandeel van een categorie binnen haar groep. Inkomsten hebben een eigen schaal en tellen niet mee in de uitgaven.
          Klik op een hoofdgroep om uit of in te klappen, op een categorie voor de transacties.</p>
      </div>
    </div>`;
}

function sectionOf(category, meta) {
  return (meta[category] || {}).section || "Niet ingedeeld";
}

// Aandeel als tekst: alles onder 1% wordt "<1%".
function pctText(v, total) {
  const p = (100 * v) / total;
  return v > 0 && p < 1 ? "<1%" : Math.round(p) + "%";
}

// Een tekort pas als het bedrag, afgerond op hele euro's zoals de weergave
// (half naar boven), minstens € 1 is; zo verschijnt er nooit een rood "€ 0".
function isDeficit(cents) {
  return cents < 0 && Math.round(-cents / 100) >= 1;
}

// Het bedrag bij een saldo: het tekort als positief bedrag, of het overschot;
// een tekort dat afgerond € 0 is, telt als € 0 overschot.
function balanceShown(cents) {
  return isDeficit(cents) ? -cents : Math.max(0, cents);
}

/* Verdeelt een netto totaal over de positieve delen: negatieve delen tellen
   als 0 en verkleinen de positieve naar verhouding, zodat de delen samen
   precies het netto totaal zijn (of 0 als dat negatief is). */
function scaledParts(values) {
  const pos = values.reduce((a, v) => a + Math.max(0, v), 0);
  const net = values.reduce((a, v) => a + v, 0);
  const f = pos > 0 && net > 0 ? net / pos : 0;
  return values.map((v) => Math.max(0, v) * f);
}

/* De lijst per hoofdgroep: per groep één regel (in- en uit te klappen) met
   een balk in de tinten van de categorieën, en uitgeklapt de categorieën met
   hun aandeel binnen de groep. Netto negatieve categorieën tellen in balken
   en percentages als 0, maar staan wel met hun bedrag in de lijst. */
function sectionList(groups, byCat, nMonths, meta, income) {
  const open = S.openSections || (S.openSections = new Set());
  const rows = groups.map((g) => {
    const items = Object.keys(byCat).filter((c) => sectionOf(c, meta) === g.name && byCat[c] !== 0)
      .map((c) => ({ name: c, v: byCat[c] })).sort((a, b) => b.v - a.v);
    const pos = items.reduce((a, x) => a + Math.max(0, x.v), 0);
    const net = items.reduce((a, x) => a + x.v, 0);
    return { g, items, pos, net };
  }).filter((x) => x.items.length).sort((a, b) => b.net - a.net);
  if (!rows.length) return "";
  // de balk van een groep is het nettobedrag; de schaal is de grootste groep
  const scale = Math.max(1, ...rows.map((x) => x.net));
  const colorOf = (c, i) => (income ? `var(--ink);opacity:${Math.max(0.45, 1 - i * 0.15)}` : (meta[c] || {}).color || "#999");
  return `<div class="grouplist">
    <div class="sectionrow cathdr"><div></div><div></div><div class="catval">per maand</div><div class="catval">per jaar</div></div>
    ${rows.map(({ g, items, pos, net }) => {
      const isOpen = open.has(g.name);
      const parts = scaledParts(items.map((x) => x.v));
      const filled = parts.reduce((a, v) => a + v, 0);
      const segs = filled > 0 ? `<span class="segfill" style="width:${(filled / scale) * 100}%">${items.map((x, i) => parts[i] > 0
        ? `<span style="flex:${parts[i]} 1 0;background:${colorOf(x.name, i)}" title="${esc(x.name)}: ${eur(x.v / nMonths)} per maand"></span>` : "").join("")}</span>` : "";
      return `<button class="grouprow sectionrow" data-section="${esc(g.name)}" aria-expanded="${isOpen}">
          <span class="gname"><svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true"><path d="${isOpen ? "M2.5 4 6 7.5 9.5 4" : "M4 2.5 7.5 6 4 9.5"}"/></svg><span class="dot" style="background:${income ? "var(--ink)" : g.color}"></span>${esc(g.name)}</span>
          <span class="segtrack">${segs}</span>
          <span class="catval num">${eur(net / nMonths, 1)}</span><span class="catval num muted">${eur((net / nMonths) * 12, 1)}</span></button>
        ${isOpen ? `<div class="groupsub">${items.map((x, i) => `<div class="catrow sectionrow subrow" data-cat="${esc("c:" + x.name)}">
            <div class="catname"><span class="dot" style="background:${colorOf(x.name, i)}"></span>${esc(x.name)}</div>
            <div class="subcell"><div class="subtrack">${x.v > 0 ? `<span style="width:${(x.v / pos) * 100}%;background:${colorOf(x.name, i)}"></span>` : ""}</div>
              <span class="subpct">${x.v > 0 ? pctText(x.v, pos) : "–"}</span></div>
            <div class="catval num">${eur(x.v / nMonths, 1)}</div><div class="catval num muted">${eur((x.v / nMonths) * 12, 1)}</div></div>`).join("")}</div>` : ""}`;
    }).join("")}
  </div>`;
}

/* Totalen per kalenderjaar (alle geïmporteerde gegevens, zonder onvolledige
   maanden aan het eind en zonder uitgesloten posten). */
function yearTable() {
  const d = S.data;
  if (!d.end_date) return "";
  const lastFull = lastFullMonth(coverageEnd().through);
  const yrs = {};
  for (const t of d.transactions) {
    const mk = monthKey(t.date);
    if (mk > lastFull || t.excluded) continue;
    const y = (yrs[t.date.slice(0, 4)] = yrs[t.date.slice(0, 4)] || { fixed: 0, var: 0, inc: 0, months: new Set() });
    y.months.add(mk);
    if (t.kind === "expense") { if (t.group) y.fixed -= t.amount; else y.var -= t.amount; }
    else if (t.kind === "income") y.inc += t.amount;
  }
  const rows = Object.keys(yrs).sort().reverse();
  if (!rows.length) return "";
  return `<h3 style="margin-top:22px">Per kalenderjaar</h3>
    <table class="years">
      <tr><th>Jaar</th><th class="num">Vaste lasten</th><th class="num">Variabel</th><th class="num">Uitgaven</th><th class="num">Inkomsten</th><th class="num">Overschot</th></tr>
      ${rows.map((k) => {
        const y = yrs[k], n = y.months.size, exp = y.fixed + y.var, net = y.inc - exp;
        const partial = n < 12 ? ` <span class="muted" style="font-size:12px">(${n} mnd)</span>` : "";
        return `<tr><td>${k}${partial}</td><td class="num">${eur(y.fixed, 1)}</td><td class="num">${eur(y.var, 1)}</td>
          <td class="num"><strong>${eur(exp, 1)}</strong></td><td class="num">${eur(y.inc, 1)}</td>
          <td class="num ${isDeficit(net) ? "deficit" : "surplus"}">${isDeficit(net) ? "−" : ""}${eur(balanceShown(net), 1)}</td></tr>`;
      }).join("")}
    </table>
    <p class="muted" style="font-size:12px;margin:6px 0 0">Werkelijke totalen; onvolledige jaren tellen alleen de maanden met gegevens.</p>`;
}

/* Hoogtes in de gestapelde maandgrafiek: samen precies de netto uitgaven van
   de maand; een groep met meer terugbetalingen dan uitgaven telt als 0 en
   verkleint de andere naar verhouding. */
function stackValues(month, order) {
  return scaledParts(order.map((g) => month.bySec[g.name] || 0));
}

/* Uitgaven per maand gestapeld per hoofdgroep (van onder naar boven in de
   volgorde van de groepen), met de inkomsten als lijn erover. De y-as loopt
   tot het hoogste van uitgaven en inkomsten. */
function sectionChart(months, monthly, order, withIncome = true, partial = new Set(), cov = null) {
  // 'partial': onvolledige maanden (licht, gestippelde omtrek en lijn, #105).
  // Ze staan altijd achteraan in 'months'; de gestippelde lijn rekent daarop.
  const W = 640, H = 240, pl = 52, pb = 26, pt = 10, pr = 8;
  const stacks = months.map((k) => stackValues(monthly[k], order));
  const max = Math.max(1, ...stacks.map((v) => v.reduce((a, b) => a + b, 0)), ...months.map((k) => (withIncome ? monthly[k].income : 0)));
  const { step, top } = axisScale(max);
  const cw = (W - pl - pr) / months.length;
  const bw = Math.max(3, Math.min(34, cw * 0.66));
  const y = (v) => pt + (H - pt - pb) * (1 - v / top);
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Uitgaven per maand per hoofdgroep${withIncome ? ", met de inkomsten als lijn" : ""}${partial.size ? `; onvolledig: ${esc([...partial].map(monthLabel).join(", "))}` : ""}">`;
  for (let v = 0; v <= top; v += step) {
    s += `<line class="gridline" x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}"/>`;
    s += `<text x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${esc(EUR0.format(v / 100))}</text>`;
  }
  const every = Math.ceil(months.length / 12);
  const pts = [];
  months.forEach((k, i) => {
    const x = pl + cw * i + (cw - bw) / 2, m = monthly[k];
    const spent = order.reduce((a, g) => a + (m.bySec[g.name] || 0), 0), net = m.income - spent;
    const parts = order.filter((g) => m.bySec[g.name]).map((g) => `${g.name} ${eur(m.bySec[g.name])}`);
    const part = partial.has(k) ? partialTip(k, cov) : null;
    // bij een onvolledige maand geen tekort of overschot: het salaris komt vaak pas aan het eind
    const tip = `${monthLabel(k)}${part ? `, ${part}` : ""}: uitgaven ${eur(spent)}${parts.length ? ` (${parts.join(", ")})` : ""}, inkomsten ${eur(m.income)}` +
      (part ? "" : net < 0 ? `, tekort ${eur(-net)}` : `, overschot ${eur(net)}`);
    s += `<g class="hover${part ? " partial" : ""}" data-month="${k}"><title>${esc(tip)}</title>`;
    s += `<rect x="${pl + cw * i}" y="${pt}" width="${cw}" height="${H - pt - pb}" fill="transparent"/>`;
    let base = 0;
    stacks[i].forEach((v, j) => {
      const h = y(base) - y(base + v);
      // 1 px naad tussen segmenten; een heel klein segment blijft een dunne streep
      if (h > 1.5) s += `<rect x="${x}" y="${y(base + v) + 0.5}" width="${bw}" height="${h - 1}" rx="1.5" style="fill:${order[j].color}"/>`;
      else if (v > 0) s += `<rect x="${x}" y="${y(base) - Math.max(h, 0.75)}" width="${bw}" height="${Math.max(h, 0.75)}" style="fill:${order[j].color}"/>`;
      base += v;
    });
    s += `</g>`;
    pts.push([x + bw / 2, y(Math.max(0, m.income)), tip, !!part]);   // negatief op de nullijn; de tooltip toont het bedrag
    if (part) {
      // gestippelde omtrek om de hele staaf; tot wanneer de gegevens lopen,
      // staat in de kop, in de tooltip en in de zin onder de grafiek
      const tot = stacks[i].reduce((a, b) => a + b, 0), yt = y(tot);
      s += `<rect class="partframe" x="${x - 1.5}" y="${yt - 1.5}" width="${bw + 3}" height="${y(0) - yt + 1.5}" rx="2.5"/>`;
    }
    if (i % every === 0) s += `<text x="${x + bw / 2}" y="${H - 8}" text-anchor="middle">${monthLabel(k)}</text>`;
  });
  if (withIncome) {
    const full = pts.filter((p) => !p[3]), firstPart = pts.findIndex((p) => p[3]);
    const xy = (list) => list.map(([px, py]) => `${px.toFixed(1)},${py.toFixed(1)}`).join(" ");
    s += `<polyline class="incline" points="${xy(full)}"/>`;
    if (firstPart >= 0) s += `<polyline class="incline partial" points="${xy(pts.slice(Math.max(0, firstPart - 1)))}"/>`;
    s += pts.map(([px, py, tip, part]) => `<g class="hover"><title>${esc(tip)}</title><circle class="incdot${part ? " open" : ""}" cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="4.5"/></g>`).join("");
  }
  return s + "</svg>";
}

function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
  for (const m of [1, 2, 2.5, 5, 10]) if (raw <= m * p) return m * p;
  return 10 * p;
}

/* Schaal voor een as van 0 tot boven max, met een rond getal per stap. */
function axisScale(max) {
  const step = niceStep(Math.max(max, 1) / 4);
  return { step, top: Math.ceil(Math.max(max, 1) / step) * step };
}

/* ---------- Trends (#99) */

const HORIZONS = [["2", "2 jaar", 24], ["5", "5 jaar", 60], ["all", "Alles", Infinity]];
const NUM1 = new Intl.NumberFormat("nl-NL", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const pct1 = (v) => NUM1.format(v) + "%";

/* De horizonkeuze in de kop, op de plek van de periodekeuze. */
function horizonHtml() {
  const h = S.trendHorizon || "all";
  return `<div class="horizon"><span>Trends over</span><div class="subtabs" role="group" aria-label="Horizon">${HORIZONS.map(([v, label]) =>
    `<button data-horizon="${v}" class="${v === h ? "active" : ""}" aria-pressed="${v === h}">${label}</button>`).join("")}</div></div>`;
}

/* Per maand, van de eerste maand met gegevens tot en met de laatste volledige
   maand: uitgaven, inkomsten en uitgaven per hoofdgroep, en het gemiddelde
   per maand over de 12 maanden tot en met die maand (null in de eerste 11).
   Het gemiddelde gebruikt altijd alle gegevens; de horizon bepaalt alleen
   wat er getoond wordt (keuze 10). Uitgesloten posten tellen niet mee. */
function trendSeries() {
  const txs = S.data.transactions, meta = catMeta();
  if (!txs.length) return null;
  const last = lastFullMonth(coverageEnd().through), first = monthKey(txs[txs.length - 1].date);
  const months = first <= last ? monthsBetween(first, last) : [];
  const idx = new Map(months.map((k, i) => [k, i]));
  const zeros = () => months.map(() => 0);
  const exp = zeros(), inc = zeros(), groups = Object.create(null), cats = Object.create(null);
  for (const t of txs) {
    if (t.excluded) continue;
    const i = idx.get(monthKey(t.date));
    if (i == null) continue;
    if (t.kind === "expense") {
      exp[i] -= t.amount;
      const g = sectionOf(t.category, meta);
      (groups[g] = groups[g] || zeros())[i] -= t.amount;
      (cats[t.category] = cats[t.category] || zeros())[i] -= t.amount;
    } else if (t.kind === "income") inc[i] += t.amount;
  }
  return { months, exp, inc, groups, cats, rollExp: rolling(exp), rollInc: rolling(inc), rate: savingsRate(inc, exp) };
}

/* Gemiddelde per maand over 12 maanden tot en met elke maand, met één
   schuivend venster; null zolang er nog geen 12 maanden zijn. */
function rolling(xs) {
  let sum = 0;
  return xs.map((v, i) => {
    sum += v;
    if (i >= 12) sum -= xs[i - 12];
    return i >= 11 ? sum / 12 : null;
  });
}

/* Spaarpercentage over de 12 maanden tot en met elke maand: 100 × (inkomsten
   − uitgaven) / inkomsten; null zonder 12 maanden of bij inkomsten ≤ 0. */
function savingsRate(inc, exp) {
  let si = 0, se = 0;
  return inc.map((v, i) => {
    si += v; se += exp[i];
    if (i >= 12) { si -= inc[i - 12]; se -= exp[i - 12]; }
    return i >= 11 && si > 0 ? (100 * (si - se)) / si : null;
  });
}

const sumRange = (xs, from, to) => { let s = 0; for (let i = Math.max(0, from); i < to; i++) s += xs[i]; return s; };

/* Laatste 12 maanden en de 12 aansluitende maanden daarvoor (die alleen bij
   minstens 24 maanden). */
function trendKpis(ts) {
  const n = ts.months.length;
  if (n < 12) return null;
  const cur = (xs) => sumRange(xs, n - 12, n), prev = (xs) => (n >= 24 ? sumRange(xs, n - 24, n - 12) : null);
  return { exp: cur(ts.exp), inc: cur(ts.inc), prevExp: prev(ts.exp), prevInc: prev(ts.inc),
    from: ts.months[n - 12], to: ts.months[n - 1], prevFrom: n >= 24 ? ts.months[n - 24] : null, prevTo: n >= 24 ? ts.months[n - 13] : null };
}

/* Verandering in procenten: null zonder vorige periode, "nieuw" als de
   vorige periode 0 of minder was en nu uitgaven, "nvt" als beide 0 of minder
   zijn en verschillen (bijvoorbeeld alleen terugbetalingen). */
function changePct(cur, prev) {
  if (prev == null) return null;
  if (prev <= 0) return cur > 0 ? "nieuw" : cur === prev ? 0 : "nvt";
  return ((cur - prev) / prev) * 100;
}

/* Kaartjes per hoofdgroep: bedrag per maand over de laatste 12 maanden, de
   verandering tegenover de 12 maanden ervoor, het aandeel en het verloop. */
function groupCards(ts) {
  const n = ts.months.length, sections = (S.data.sections || []).filter((s) => s.kind === "expense");
  if (n < 12) return [];
  const cards = sections.map((s) => {
    const xs = ts.groups[s.name];
    if (!xs) return null;
    const cur = sumRange(xs, n - 12, n), prev = n >= 24 ? sumRange(xs, n - 24, n - 12) : null;
    if (!cur && !(prev > 0)) return null;
    return { name: s.name, color: s.color, cur, prev, perMonth: cur / 12, change: changePct(cur, prev), roll: rolling(xs) };
  }).filter(Boolean);
  const pos = cards.reduce((a, c) => a + Math.max(0, c.cur), 0);
  cards.forEach((c) => (c.share = pos > 0 ? (Math.max(0, c.cur) / pos) * 100 : null));
  return cards.sort((a, b) => b.cur - a.cur);
}

/* Bronnen die binnen de gebruikte maanden later beginnen of eerder stoppen;
   een bron waarvan alle rekeningen zijn afgesloten, telt niet. */
function trendWarnings(firstK, lastK) {
  const s = S.data.sources || {}, w = [];
  for (const [name, src, key] of [["Bank", s.bank, "bank"], ["Amex", s.amex, "amex"]]) {
    if (!src) continue;
    const accts = (S.data.accounts || []).filter((a) => a.source === key), open = accts.filter((a) => !a.closed);
    if (accts.length && !open.length) continue;
    const to = open.length ? open.map((a) => a.to).sort().pop() : src.to;
    if (monthKey(src.from) > firstK) w.push(`${name}-gegevens beginnen pas op ${fmtDate(src.from)}; de gemiddelden van daarvoor missen die posten.`);
    if (monthKey(to) < lastK) w.push(`${name}-gegevens lopen tot ${fmtDate(to)}; de maanden daarna missen die posten.`);
  }
  return w;
}

/* Tekst en kleur bij een verandering uit changePct; "gelijk" alleen bij
   precies 0, een kleine verandering met één decimaal. */
const chgText = (c) => {
  if (c == null) return { txt: "–", cls: "" };
  if (c === "nieuw") return { txt: "nieuw", cls: "up" };
  if (c === "nvt") return { txt: "niet in % te vergelijken", cls: "" };
  if (c === 0) return { txt: "gelijk", cls: "" };
  const a = Math.abs(c), sign = c > 0 ? "+" : "−";
  const txt = a < 0.05 ? `${sign}<0,1%` : a < 1 ? `${sign}${NUM1.format(a)}%` : `${sign}${Math.round(a)}%`;
  return { txt, cls: c > 0 ? "up" : "down" };
};

/* Lijngrafiek: het gemiddelde over 12 maanden als lijn, de losse maanden als
   lichte punten, en een grijs vlak over de maanden zonder gemiddelde. */
function trendLineChart(ts, from) {
  const W = 1120, H = 300, pl = 64, pr = 16, pt = 14, pb = 34;
  const ks = ts.months.slice(from), n = ks.length;
  const pick = (xs) => xs.slice(from);
  const exp = pick(ts.exp), inc = pick(ts.inc), re = pick(ts.rollExp), ri = pick(ts.rollInc);
  const vals = [...exp, ...inc, ...re.filter((v) => v != null), ...ri.filter((v) => v != null)];
  // de stap komt uit het hele bereik: bij vooral terugbetalingen ligt het
  // grootste deel onder nul
  const hi = Math.max(0, ...vals), lo0 = Math.min(0, ...vals);
  const step = niceStep(Math.max(1, hi - lo0) / 4);
  const top = Math.max(step, Math.ceil(hi / step) * step), lo = Math.floor(lo0 / step) * step;
  const y = (v) => pt + (H - pt - pb) * ((top - v) / (top - lo));
  const cw = (W - pl - pr) / n, x = (i) => pl + cw * i + cw / 2;
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Inkomsten en uitgaven, gemiddeld per maand over de 12 maanden tot en met elke maand">`;
  for (let v = lo; v <= top; v += step) {
    s += `<line class="gridline" x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}"/>`;
    s += `<text x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${esc(EUR0.format(v / 100))}</text>`;
  }
  const noAvg = re.findIndex((v) => v != null);
  const band = noAvg < 0 ? n : noAvg;
  if (band > 0) {
    s += `<rect class="startband" x="${pl}" y="${pt}" width="${cw * band}" height="${H - pt - pb}"/>`;
    if (band >= 4) s += `<text x="${pl + 8}" y="${pt + 16}">${band === n ? "nog geen 12 maanden: nog geen gemiddelde" : `eerste ${band} maanden: nog geen gemiddelde over 12 maanden`}</text>`;
  }
  ks.forEach((k, i) => {
    const tip = `${monthLabel(k)}: uitgaven ${eur(exp[i])}${re[i] != null ? ` (gemiddeld ${eur(Math.round(re[i]))})` : ""}, inkomsten ${eur(inc[i])}${ri[i] != null ? ` (gemiddeld ${eur(Math.round(ri[i]))})` : ""}`;
    s += `<g class="hover"><title>${esc(tip)}</title><rect x="${pl + cw * i}" y="${pt}" width="${cw}" height="${H - pt - pb}" fill="transparent"/>`;
    s += `<circle class="incm" cx="${x(i)}" cy="${y(inc[i])}" r="3"/><circle class="expm" cx="${x(i)}" cy="${y(exp[i])}" r="3"/></g>`;
  });
  const line = (xs, cls) => {
    const pts = xs.map((v, i) => (v == null ? null : [x(i).toFixed(1), y(v).toFixed(1)])).filter(Boolean);
    if (pts.length === 1) return `<circle cx="${pts[0][0]}" cy="${pts[0][1]}" r="4" style="fill:var(${cls === "incl" ? "--ink" : "--exp"})"/>`;
    return pts.length ? `<polyline class="${cls}" points="${pts.map((p) => p.join(",")).join(" ")}"/>` : "";
  };
  s += line(ri, "incl") + line(re, "expl");
  if (re[n - 1] != null) {
    const a = y(ri[n - 1]), b = y(re[n - 1]), up = a <= b;
    s += `<text x="${x(n - 1)}" y="${a + (up ? -9 : 17)}" text-anchor="end" style="font-weight:600;fill:var(--ink)">${esc(EUR0.format(ri[n - 1] / 100))}</text>`;
    s += `<text x="${x(n - 1)}" y="${b + (up ? 17 : -9)}" text-anchor="end" style="font-weight:600;fill:var(--exp)">${esc(EUR0.format(re[n - 1] / 100))}</text>`;
  }
  const every = Math.max(1, Math.ceil(n / 12));
  ks.forEach((k, i) => { if ((n - 1 - i) % every === 0) s += `<text x="${x(i)}" y="${H - 12}" text-anchor="middle">${monthLabel(k)}</text>`; });
  return s + "</svg>";
}

/* Spaarpercentage als lijn; onderbroken waar het niet te berekenen is. */
function rateChart(ts, from) {
  const W = 880, H = 210, pl = 56, pr = 16, pt = 12, pb = 32;
  const ks = ts.months.slice(from), r = ts.rate.slice(from), n = ks.length;
  const vals = r.filter((v) => v != null);
  const hi = Math.max(5, ...vals), lo0 = Math.min(0, ...vals);
  const step = niceStep((hi - lo0) / 4), top = Math.ceil(hi / step) * step, lo = Math.floor(lo0 / step) * step;
  const y = (v) => pt + (H - pt - pb) * ((top - v) / (top - lo));
  const cw = (W - pl - pr) / n, x = (i) => pl + cw * i + cw / 2;
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Spaarpercentage over de 12 maanden tot en met elke maand">`;
  for (let v = lo; v <= top + 1e-9; v += step) {
    s += `<line class="${Math.abs(v) < 1e-9 ? "zero" : "gridline"}" x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}"/>`;
    s += `<text x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${esc(String(Math.round(v * 10) / 10).replace(".", ","))}%</text>`;
  }
  const band = r.findIndex((v) => v != null);
  if (band > 0) s += `<rect class="startband" x="${pl}" y="${pt}" width="${cw * band}" height="${H - pt - pb}"/>`;
  // onderbroken lijn: een nieuw stuk na elke maand zonder percentage
  let seg = [];
  const flush = () => {
    if (seg.length === 1) { const [cx, cy] = seg[0].split(","); s += `<circle cx="${cx}" cy="${cy}" r="3" fill="var(--accent)"/>`; }
    else if (seg.length) s += `<polyline class="rateline" points="${seg.join(" ")}"/>`;
    seg = [];
  };
  r.forEach((v, i) => {
    if (v == null) { flush(); return; }
    seg.push(`${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    s += `<g class="hover"><title>${esc(`${monthLabel(ks[i])}: ${pct1(v)}`)}</title><rect x="${pl + cw * i}" y="${pt}" width="${cw}" height="${H - pt - pb}" fill="transparent"/></g>`;
  });
  flush();
  const ago = n - 13;
  if (ago >= 0 && r[ago] != null) s += `<circle cx="${x(ago)}" cy="${y(r[ago])}" r="4" fill="var(--panel)" stroke="var(--accent)" stroke-width="2"/><text x="${x(ago)}" y="${y(r[ago]) - 10}" text-anchor="middle">${esc(pct1(r[ago]))}</text>`;
  // het label onder de stip als die tegen de bovenrand zit
  if (r[n - 1] != null) s += `<circle cx="${x(n - 1)}" cy="${y(r[n - 1])}" r="4.5" fill="var(--accent)"/><text x="${x(n - 1) - 8}" y="${y(r[n - 1]) < pt + 18 ? y(r[n - 1]) + 18 : y(r[n - 1]) - 9}" text-anchor="end" style="font-weight:600;fill:var(--accent)">${esc(pct1(r[n - 1]))}</text>`;
  const every = Math.max(1, Math.ceil(n / 8));
  ks.forEach((k, i) => { if ((n - 1 - i) % every === 0) s += `<text x="${x(i)}" y="${H - 12}" text-anchor="middle">${monthLabel(k)}</text>`; });
  return s + "</svg>";
}

/* Klein verloop van één groep, op eigen schaal. */
function sparkline(xs, color, label) {
  const W = 196, H = 46, pts = xs.map((v, i) => [i, v]).filter(([, v]) => v != null);
  if (!pts.length) return "";
  const vs = pts.map(([, v]) => v), lo = Math.min(...vs), hi = Math.max(...vs);
  const span = Math.max(1, pts[pts.length - 1][0] - pts[0][0]);
  const x = (i) => 3 + ((W - 6) * (i - pts[0][0])) / span, y = (v) => (hi === lo ? H / 2 : 4 + (H - 8) * ((hi - v) / (hi - lo)));
  const [li, lv] = pts[pts.length - 1];
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="${esc(label)}"><polyline class="spark" stroke="${color}" points="${pts.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}"/><circle cx="${x(li).toFixed(1)}" cy="${y(lv).toFixed(1)}" r="3" fill="${color}"/></svg>`;
}

function renderTrends() {
  const el = $("#tab-trends"), ts = trendSeries();
  const n = ts ? ts.months.length : 0;
  if (!n) {
    el.innerHTML = `<div class="panel"><h2>Uitgaven en inkomsten</h2><p class="muted">Nog geen volledige maand. Trends toont alleen volledige maanden.</p></div>`;
    return;
  }
  const meta = catMeta();
  const hz = HORIZONS.find(([v]) => v === (S.trendHorizon || "all")) || HORIZONS[2];
  const from = Math.max(0, n - hz[2]), shown = n - from;
  // ook de maanden vóór de horizon die het eerste getoonde gemiddelde bepalen
  const warns = trendWarnings(ts.months[Math.max(0, from - 11)], ts.months[n - 1]);
  const k = trendKpis(ts), cards = groupCards(ts);
  const span = `${monthLabel(ts.months[from])} t/m ${monthLabel(ts.months[n - 1])}`;
  const fewer = shown < hz[2] && hz[2] !== Infinity ? ` · er zijn ${shown} maanden gegevens, minder dan ${hz[1]}` : "";
  // colored: hoger in oranje, lager in blauw (alleen bij uitgaven)
  const kpiChange = (cur, prev, colored) => {
    if (prev == null) return `<div class="h">nog geen 12 maanden ervoor om mee te vergelijken</div>`;
    if (prev <= 0) return `<div class="h">de 12 maanden ervoor: ${eur(prev, 1)}</div>`;
    const c = ((cur - prev) / prev) * 100, cls = !colored || Math.abs(c) < 0.05 ? "" : c > 0 ? "up" : "down";
    return `<div class="h ${cls}">${Math.abs(c) < 0.05 ? "gelijk aan" : `${NUM1.format(Math.abs(c))}% ${c > 0 ? "hoger" : "lager"} dan`} de 12 maanden ervoor (${eur(prev, 1)})</div>`;
  };

  // 1. Uitgaven en inkomsten
  let html = warns.map((w) => `<div class="notice">${esc(w)}</div>`).join("") + `
    <div class="panel">
      <div class="row spread">
        <h2 style="margin:0">Uitgaven en inkomsten</h2>
        <span class="muted" style="font-size:13px">${esc(span)} · gemiddeld per maand over de 12 maanden tot en met elke maand${esc(fewer)}</span>
      </div>
      ${k ? `<div class="kpis" style="grid-template-columns:repeat(3,1fr);margin:14px 0 10px">
        <div class="kpi"><div class="l">Uitgaven, laatste 12 maanden</div><div class="v sm">${eur(k.exp, 1)}</div>${kpiChange(k.exp, k.prevExp, true)}</div>
        <div class="kpi"><div class="l">Inkomsten, laatste 12 maanden</div><div class="v sm">${eur(k.inc, 1)}</div>${kpiChange(k.inc, k.prevInc, false)}</div>
        <div class="kpi"><div class="l">${isDeficit(k.inc - k.exp) ? "Tekort" : "Overschot"}, laatste 12 maanden</div><div class="v sm ${isDeficit(k.inc - k.exp) ? "deficit" : "surplus"}">${eur(balanceShown(k.inc - k.exp), 1)}</div>
          <div class="h">${k.prevExp == null ? "nog geen 12 maanden ervoor om mee te vergelijken" : `de 12 maanden ervoor: ${isDeficit(k.prevInc - k.prevExp) ? "tekort " : ""}${eur(balanceShown(k.prevInc - k.prevExp), 1)}`}</div></div>
      </div>` : `<p class="notice info" style="margin:12px 0">Nog geen 12 volledige maanden (${n} ${n === 1 ? "maand" : "maanden"}). Het gemiddelde begint bij de twaalfde maand; tot dan staan alleen de losse maanden in de grafiek.</p>`}
      <div class="legend"><span><i style="background:var(--ink)"></i>Inkomsten</span><span><i style="background:var(--exp)"></i>Uitgaven</span><span><i class="dotkey"></i>losse maanden</span></div>
      <div class="scroll-x">${trendLineChart(ts, from)}</div>
      <p class="muted" style="font-size:12px;margin:8px 0 0">Elk punt op de lijn is het gemiddelde per maand over de 12 maanden tot en met die maand; zo vallen een vakantie of een jaarlast niet op als uitschieter. Uitgesloten posten tellen niet mee.</p>
    </div>`;

  // 2. Spaarpercentage
  const rate = ts.rate[n - 1], ago = n >= 24 ? ts.rate[n - 13] : null;
  html += `
    <div class="panel">
      <div class="row spread">
        <h2 style="margin:0">Spaarpercentage</h2>
        <span class="muted" style="font-size:13px">overschot als deel van de inkomsten, over de 12 maanden tot en met elke maand</span>
      </div>
      ${n < 12 ? '<p class="muted" style="margin:8px 0 0">Komt er na 12 volledige maanden.</p>' : `
      <div class="ratebox">
        <div class="kpi"><div class="l">Laatste 12 maanden</div><div class="v">${rate == null ? "–" : esc(pct1(rate))}</div>
          <div class="h">${rate == null ? "niet te berekenen: de inkomsten in deze maanden zijn netto € 0 of minder" : n < 24 ? "nog geen jaar eerder om mee te vergelijken" : ago == null ? "een jaar eerder niet te berekenen" :
            Math.abs(rate - ago) < 0.05 ? `gelijk aan een jaar eerder (${esc(pct1(ago))})` : `${NUM1.format(Math.abs(rate - ago))} procentpunt ${rate > ago ? "hoger" : "lager"} dan een jaar eerder (${esc(pct1(ago))})`}</div></div>
        <div class="scroll-x">${rateChart(ts, from)}</div>
      </div>`}
    </div>`;

  // 3. Hoofdgroepen door de tijd
  const sel = cards.find((c) => c.name === S.trendGroup);
  let detail = "";
  if (sel) {
    const rows = Object.keys(ts.cats).filter((c) => sectionOf(c, meta) === sel.name).map((c) => {
      const xs = ts.cats[c];
      return { c, cur: sumRange(xs, n - 12, n), prev: n >= 24 ? sumRange(xs, n - 24, n - 12) : null };
    }).filter((r) => r.cur || r.prev).sort((a, b) => b.cur - a.cur);
    const maxD = Math.max(1, ...rows.map((r) => (r.prev == null ? 0 : Math.abs(r.cur - r.prev))));
    detail = `<div class="detail">
      <div class="row spread"><h3 style="margin:0"><span class="dot" style="background:${sel.color}"></span>${esc(sel.name)} per categorie</h3>
        <button class="link small" data-cat="${esc("g:" + sel.name)}" data-period="12">Transacties bekijken (laatste 12 maanden)</button></div>
      <div class="scroll-x"><table class="cmp"><tr><th>Categorie</th><th class="num">12 mnd ervoor</th><th class="num">Laatste 12 mnd</th><th style="width:34%">Verschil</th></tr>
      ${rows.map((r) => {
        const d = r.prev == null ? null : r.cur - r.prev, w = d == null ? 0 : (Math.abs(d) / maxD) * 50;
        const bar = d > 0 ? `<span class="dbar up" style="left:50%;width:${w}%"></span>` : d < 0 ? `<span class="dbar down" style="left:${50 - w}%;width:${w}%"></span>` : "";
        const ch = chgText(changePct(r.cur, r.prev));
        return `<tr><td><span class="dot" style="background:${(meta[r.c] || {}).color || "#999"}"></span><button class="link" data-cat="${esc("c:" + r.c)}" data-period="12" title="Transacties van de laatste 12 maanden">${esc(r.c)}</button></td>
          <td class="num muted">${r.prev == null ? "–" : eur(r.prev, 1)}</td><td class="num">${eur(r.cur, 1)}</td>
          <td>${d == null ? '<span class="muted">–</span>' : `<div class="dtrack"><span class="dmid"></span>${bar}</div><div class="dval ${d > 0 ? "up" : d < 0 ? "down" : ""}">${d ? `${signed(d)} · ${ch.txt}` : "gelijk"}</div>`}</td></tr>`;
      }).join("")}</table></div></div>`;
  }
  html += `
    <div class="panel">
      <div class="row spread">
        <h2 style="margin:0">Hoofdgroepen door de tijd</h2>
        <span class="muted" style="font-size:13px">gemiddeld per maand, 12 maanden voortschrijdend · elke groep op eigen schaal</span>
      </div>
      ${!cards.length ? `<p class="muted" style="margin:8px 0 0">${n < 12 ? "Komt er na 12 volledige maanden." : "Geen uitgaven in de laatste 12 maanden."}</p>` : `
      <p class="muted" style="font-size:12.5px;margin:6px 0 12px">Laatste 12 maanden (${esc(monthLabel(k.from))} t/m ${esc(monthLabel(k.to))})${k.prevFrom ? ` tegenover de 12 maanden ervoor (${esc(monthLabel(k.prevFrom))} t/m ${esc(monthLabel(k.prevTo))})` : "; nog geen 12 maanden ervoor om mee te vergelijken"}. Kies een groep voor de categorieën.</p>
      <div class="minis">${cards.map((c) => {
        const ch = chgText(c.change);
        return `<button class="mini ${c === sel ? "sel" : ""}" data-trendgroup="${esc(c.name)}" aria-pressed="${c === sel}">
          <div class="gn"><span class="dot" style="background:${c.color}"></span>${esc(c.name)}</div>
          <div class="gv">${eur(c.perMonth, 1)} <span class="gs">per maand</span></div>
          <div class="chg ${ch.cls}">${c.change == null ? "nog geen jaar eerder" : c.change === "nvt" ? (c.prev === 0 ? "geen uitgaven een jaar eerder" : "niet in % te vergelijken met een jaar eerder") : `${ch.txt} t.o.v. een jaar eerder`}</div>
          ${sparkline(c.roll.slice(from), c.color, `${c.name}, verloop over de getoonde maanden`)}
          <div class="gs">${c.share == null ? "–" : esc(pct1(c.share))} van de uitgaven</div></button>`;
      }).join("")}</div>${detail}`}
    </div>`;
  el.innerHTML = html;
}


/* ---------- Labels (projecten en reizen) */

function labelMap() {
  const m = {};
  (S.data.labels || []).forEach((l) => (m[l.id] = l));
  return m;
}

/* De open labels (#174): alleen daarmee ken je toe of haal je af. Een
   afgerond label (archived_at gezet) houdt zijn transacties en totaal. */
const openLabels = () => (S.data.labels || []).filter((l) => !l.archived_at);

function labelChips(t) {
  const m = labelMap();
  return (t.labels || []).filter((id) => m[id]).map((id) =>
    `<span class="tag label" style="--lc:${esc(m[id].color)}" data-labelfilter="${id}" title="Toon alle transacties van dit project">${esc(m[id].name)}</span>`).join("");
}

/* Label per regel (#168): de knop "+ project" bij de labelchips klapt in de
   cel een blok uit met de open labels (S.labelMenu is de uid). Een label
   kiezen kent het toe of haalt het eraf, alleen voor die ene transactie.
   Niet op berekende regels en niet zonder open labels; dat bepaalt renderTx. */
const labelMenuName = (t) => `${t.counterparty || "(onbekend)"} op ${fmtDate(t.date)}`;

function labelMenuButton(t, i) {
  const open = S.labelMenu === t.uid;
  return `<button class="link small labeladd" data-labelmenu="${esc(t.uid)}" aria-expanded="${open}"${open ? ` aria-controls="lm-${i}"` : ""}
    aria-label="Project kiezen voor ${esc(labelMenuName(t))}">+ project</button>`;
}

function labelMenuHtml(t, i, labels) {
  if (S.labelMenu !== t.uid) return "";
  const has = new Set(t.labels || []);
  return `<div class="labelmenu" id="lm-${i}" role="group" aria-label="Projecten van ${esc(labelMenuName(t))}">${labels.map((l) =>
    `<button style="--lc:${esc(l.color)}" data-labeltoggle="${l.id}" data-labeltx="${esc(t.uid)}" aria-pressed="${has.has(l.id)}"><span class="check" aria-hidden="true">✓</span>${esc(l.name)}</button>`).join("")}</div>`;
}

const findLabelButton = (uid) => [...document.querySelectorAll("[data-labelmenu]")].find((x) => x.dataset.labelmenu === uid);

/* Sluit het labelblok zonder de tabel opnieuw te tekenen: een klik die het
   sluit (op een vinkje of keuzelijst in een andere rij) moet nog op hetzelfde
   element aankomen. Met focus: terug op de knop. */
function closeLabelMenu(focus) {
  const uid = S.labelMenu;
  if (!uid) return;
  S.labelMenu = null;
  const m = $(".labelmenu");
  if (m && m.remove) m.remove();
  const btn = findLabelButton(uid);
  if (!btn) return;
  btn.setAttribute("aria-expanded", "false");
  btn.removeAttribute("aria-controls");
  if (focus) btn.focus();
}

/* /api/tx_labels; weigert de server (#174: het project is intussen
   afgerond of verwijderd, bijvoorbeeld in een ander tabblad), dan de melding
   en meteen herladen, zodat het menu en de bulkactie weer kloppen. Geeft
   dan null. */
async function postTxLabels(body) {
  try {
    return await api("/api/tx_labels", body);
  } catch (err) {
    if (err.status !== 400) throw err;
    toastError(err);
    try { await reload(); } catch (e) {
      toast(`${err.message} Vernieuwen lukte niet; laad de pagina opnieuw.`, 10000);
    }
    return null;
  }
}

/* Kent een label toe aan of haalt het van één transactie (#168), via
   /api/tx_labels met één uid. Het blok sluit na de keuze. Na het herladen
   gaat de focus terug op de knop, maar alleen als hij daar nog stond en er
   intussen geen ander element de focus kreeg (S.focusSeq): wie tijdens het
   wachten elders verder werkt, wordt niet teruggehaald. Verdwijnt de regel
   (labelfilter, label afgehaald), dan naar de knop op dezelfde plek. */
async function toggleTxLabel(uid, labelId) {
  const list = S.txList || [], t = list.find((x) => x.uid === uid), l = labelMap()[labelId];
  closeLabelMenu(true);
  if (!t || !l) return;
  const remove = (t.labels || []).includes(labelId), idx = list.indexOf(t);
  const r = await postTxLabels({ label_id: labelId, uids: [uid], action: remove ? "remove" : "add" });
  if (!r) return;
  toast(!r.count ? `Niets gewijzigd: deze transactie had project ${l.name} ${remove ? "al niet meer" : "al"}`
    : remove ? `Project ${l.name} van deze transactie gehaald` : `Project ${l.name} toegekend`);
  const a = document.activeElement, btn = findLabelButton(uid), seq = S.focusSeq;
  const refocus = !a || a === document.body || (btn && a === btn);
  if (!(await reload()) || !refocus || S.focusSeq !== seq) return;
  const all = [...document.querySelectorAll("[data-labelmenu]")];
  const again = all.find((x) => x.dataset.labelmenu === uid) || all[Math.min(idx, all.length - 1)] || $("#f-label");
  if (again && again.focus) again.focus();
}

/* Het bedrag waarmee een transactie in een project telt (#81). Een
   gesplitste hypotheektermijn (split_repayment gezet) telt met de hele
   termijn (orig_amount): wie de termijn labelt, bedoelt de hele betaling.
   De berekende aflossingsregel heeft geen labels en geen split_repayment,
   dus de termijn telt nooit dubbel. Ontbreekt orig_amount onverwacht, dan
   telt het bedrag zoals het is. */
function labelAmount(t) {
  return t.split_repayment ? (t.orig_amount != null ? t.orig_amount : t.amount) : t.amount;
}

/* Netto kosten van een label: uitgaven min terugbetalingen, overboekingen
   en inkomsten tellen niet mee. Uitgesloten posten tellen hier wel mee. */
function labelStats(id) {
  const txs = S.data.transactions.filter((t) => (t.labels || []).includes(id));
  const cost = txs.filter((t) => t.kind === "expense").reduce((a, t) => a - labelAmount(t), 0);
  const refunds = txs.filter((t) => t.kind === "income" && t.category === "Terugbetalingen (Tikkie e.d.)").reduce((a, t) => a + labelAmount(t), 0);
  const byCat = Object.create(null);
  txs.filter((t) => t.kind === "expense").forEach((t) => (byCat[t.category] = (byCat[t.category] || 0) - labelAmount(t)));
  const dates = txs.map((t) => t.date).sort();
  return { txs, cost, refunds, net: cost - refunds, byCat, from: dates[0], to: dates[dates.length - 1] };
}

/* Projecten: bovenaan de open projecten, gesorteerd op de laatste
   transactie; daaronder, ingeklapt, de afgeronde (#174), de laatst afgeronde
   eerst. Of dat blok open staat, onthoudt S.openArchivedLabels zolang de
   pagina open is. */
function renderProjects() {
  const st = S.data.settings || {};
  // De zin over gesplitste termijnen alleen als de splitsing echt iets doet:
  // aan én minstens één leningdeel, zoals "Maandtermijn splitsen" op Vermogen (#118)
  const splitOn = st.mortgage_split && ((S.data.mortgage || {}).parts || []).length > 0;
  const labels = S.data.labels || [];
  const meta = catMeta();
  const vacs = S.data.vacations || [];
  const secColor = (g) => ((S.data.sections || []).find((x) => x.name === g) || {}).color || "#999";
  const cards = labels.filter((l) => !l.archived_at).map((l) => ({ l, s: labelStats(l.id) }))
    .sort((a, b) => (b.s.to || "").localeCompare(a.s.to || ""));
  const done = labels.filter((l) => l.archived_at).map((l) => ({ l, s: labelStats(l.id) }))
    .sort((a, b) => b.l.archived_at.localeCompare(a.l.archived_at));
  const card = ({ l, s }) => {
    // per hoofdgroep: tinten van één groep zijn naast elkaar niet te onderscheiden
    const bySec = Object.create(null);
    for (const [c, v] of Object.entries(s.byCat)) bySec[sectionOf(c, meta)] = (bySec[sectionOf(c, meta)] || 0) + v;
    const cats = Object.entries(bySec).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
    const tot = cats.reduce((a, [, v]) => a + v, 0) || 1;
    const archived = !!l.archived_at;
    return `<div class="panel project${archived ? " archived" : ""}">
            <div class="row" style="justify-content:space-between;align-items:baseline">
              <h2 style="margin:0"${archived ? ' class="muted"' : ""}><span class="dot" style="background:${esc(l.color)}"></span>${esc(l.name)}</h2>
              <div class="v num" style="font-size:20px;font-weight:650">${eur(s.net, 1)}</div>
            </div>
            <p class="muted" style="font-size:12.5px;margin:4px 0 ${archived ? 2 : 10}px">${s.txs.length} transacties${s.from ? ` · ${fmtDate(s.from)} t/m ${fmtDate(s.to)}` : ""}${s.refunds ? ` · ${eur(s.refunds)} terugontvangen` : ""}</p>
            ${archived ? `<p class="muted" style="font-size:12.5px;margin:0 0 10px">afgerond op ${esc(fmtDate(l.archived_at))}</p>` : ""}
            ${cats.length ? `<div class="stackbar">${cats.map(([c, v]) => `<span style="width:${(v / tot) * 100}%;background:${secColor(c)}" title="${esc(c)}: ${eur(v)}"></span>`).join("")}</div>
            <div class="stacklegend">${cats.map(([c, v]) => `<span><i style="background:${secColor(c)}"></i>${esc(c)} ${eur(v, 1)}</span>`).join("")}</div>` : '<p class="muted">Nog geen uitgaven met dit project.</p>'}
            <div class="row" style="margin-top:10px;gap:14px">
              <button class="link small" data-labelfilter="${l.id}">Transacties bekijken</button>
              ${archived ? `<button class="link small" data-reopenlabel="${l.id}">Weer openen</button>`
                : `<button class="link small" data-archivelabel="${l.id}">Afronden</button>`}
              <button class="link small" data-renamelabel="${l.id}">Hernoemen</button>
              <button class="link small" data-dellabel="${l.id}">Verwijderen</button>
            </div>
          </div>`;
  };
  const openDone = !!S.openArchivedLabels;
  $("#tab-projects").innerHTML = `
    <div class="grid2">
      <div>
        ${cards.length ? cards.map(card).join("")
          : labels.length ? `<div class="panel empty"><strong>Geen open projecten</strong>Alle projecten zijn afgerond. Maak rechts een nieuw project aan, of open er een weer onder <em>Afgeronde projecten</em>.</div>`
          : `<div class="panel empty"><strong>Nog geen projecten</strong>Maak rechts een project aan, bijvoorbeeld voor een reis of de auto.</div>`}
        ${done.length ? `<div class="panel">
          <button class="grouptoggle" data-archivedlabels="1" aria-expanded="${openDone}"${openDone ? ' aria-controls="archived-projects"' : ""}><span class="caret" aria-hidden="true">${openDone ? "▾" : "▸"}</span><strong>Afgeronde projecten (${done.length})</strong></button>
        </div>
        ${openDone ? `<div id="archived-projects">${done.map(card).join("")}</div>` : ""}` : ""}
      </div>
      <div>
        <div class="panel">
          <h2>Nieuw project</h2>
          <div class="row">
            <input type="text" id="l-name" placeholder="Bijv. Zuid-Afrika 2026" style="flex:1;min-width:160px">
            <button class="primary" data-addlabel="1">Aanmaken</button>
          </div>
          ${vacs.length ? `<label class="muted" style="font-size:12.5px;display:block;margin-top:10px">Meteen vullen met de betalingen ter plaatse uit een vakantieperiode (optioneel)</label>
          <select id="l-vac" style="margin-top:4px"><option value="">Geen</option>${vacs.map((v) => `<option value="${esc(v.name)}">${esc(v.name)} (${esc(fmtDate(v.start))} t/m ${esc(fmtDate(v.end))})</option>`).join("")}</select>` : ""}
        </div>
        <div class="panel">
          <h2>Zo werkt het</h2>
          <ol class="steps">
            <li>Maak een project aan, bijvoorbeeld voor een reis of een verbouwing.</li>
            <li>Ga naar <em>Transacties</em>, zoek bijvoorbeeld op "riksja" of kies <em>Alles</em> als periode, vink de transacties aan en kies <em>Project toekennen</em>. Voor één transactie kan het ook met <em>+ project</em>.</li>
            <li>Een transactie kan bij meerdere projecten horen, en een project staat los van de categorie.</li>
            <li>Is een project klaar, kies dan <em>Afronden</em>: het houdt zijn transacties en totaal en telt mee in het Jaaroverzicht, maar je kunt het pas weer toekennen na <em>Weer openen</em>.</li>
          </ol>
          <p class="muted" style="font-size:12.5px">Het totaal is uitgaven min terugbetalingen (zoals Tikkies). Uitgesloten posten tellen hier wel mee, zodat bijvoorbeeld een project "Auto" ook de aankoop bevat.</p>
          ${splitOn ? `<p class="muted" style="font-size:12.5px">Bij een gesplitste hypotheektermijn telt een project de hele termijn mee, rente en aflossing samen. Bij <em>Transacties</em> zie je op de regel met het project alleen het rentedeel.</p>` : ""}
        </div>
      </div>
    </div>`;
}

/* ---------- Vermogen */

function valueAt(valuations, day) {
  let v = null;
  for (const x of valuations) if (x.date <= day) v = x.value;
  return v;
}

/* Waarde van een zelf ingevoerde post op 'day' voor het verloop (#171).
   Tussen twee waarderingen loopt de waarde lineair, naar rato van de dagen,
   afgerond op hele centen; precies op een waardering geldt die waarde, na
   de laatste waardering blijft die gelden en vóór de eerste is er nog geen
   waarde (null, telt als 0). Waarderingen na 'today' tellen nog niet mee, zodat
   het vermogen van nu gelijk blijft aan de lijst met de laatst ingevoerde
   waarden. De waarderingen staan oplopend op datum (de server sorteert). */
function valueOn(valuations, day, today) {
  let prev = null;
  for (const x of valuations) {
    if (x.date > today) break;
    if (x.date <= day) { prev = x; continue; }
    if (!prev) return null;
    return Math.round(prev.value + ((x.value - prev.value) * dayDiff(prev.date, day)) / dayDiff(prev.date, x.date));
  }
  return prev ? prev.value : null;
}

function monthEnd(k) {
  const [y, m] = k.split("-").map(Number);
  return `${k}-${String(new Date(y, m, 0).getDate()).padStart(2, "0")}`;
}

/* Vermogen aan het eind van maand k (in de lopende maand: vandaag). Per
   rekening het saldo (null als het nog niet bekend is: de reeks begint bij de
   eerste transactie), per post de waarde volgens valueOn (geleidelijk tussen
   twee waarderingen; null als er toen nog geen waarde was), de restschuld
   van de hypotheek (null zonder leningdelen; 0 vóór de start) en de totalen. Onbekende delen tellen in de
   totalen als 0, zoals in de grafiek; 'complete' zegt of alle rekeningen een
   bekend saldo hadden. Gebruikt door Vermogen en het Jaaroverzicht (#100). */
function networthAt(k, today = localToday()) {
  const nw = S.data.networth || { accounts: [], assets: [] };
  const accts = nw.accounts || [], assets = nw.assets || [];
  const mbal = (S.data.mortgage || {}).monthly_balance || {};
  const hasMort = Object.keys(mbal).length > 0;
  const day = k === today.slice(0, 7) ? today : monthEnd(k);
  const accounts = accts.map((a) => ({ account: a.account, value: k in a.monthly ? a.monthly[k] : null }));
  const posts = assets.map((a) => ({ id: a.id, name: a.name, side: a.side, value: valueOn(a.valuations, day, today) }));
  const mortgage = hasMort ? mbal[k] || 0 : null;
  let assetsSum = 0, debt = mortgage || 0;
  accounts.forEach((a) => (assetsSum += a.value || 0));
  posts.forEach((p) => {
    if (p.value == null) return;
    if (p.side === "schuld") debt += p.value; else assetsSum += p.value;
  });
  return { k, accounts, posts, mortgage, assetsSum, debt, net: assetsSum - debt,
    complete: accounts.every((a) => a.value != null) };
}

function renderNetworth() {
  const nw = S.data.networth || { accounts: [], assets: [] };
  const today = localToday();
  const accts = nw.accounts || [], assets = nw.assets || [];
  const mbal = (S.data.mortgage || {}).monthly_balance || {};
  const hasMort = Object.keys(mbal).length > 0;
  // maandreeks: vanaf het eerste bekende punt van een rekening of vermogensonderdeel. Een
  // onderdeel dat later begint, telt mee vanaf zijn eerste waarde.
  const starts = [...accts.map((a) => Object.keys(a.monthly)[0]), ...assets.filter((a) => a.valuations.length && a.valuations[0].date <= today).map((a) => a.valuations[0].date.slice(0, 7))].filter(Boolean).sort();
  const months = starts.length ? monthsBetween(starts[0], today.slice(0, 7)) : [];
  const series = months.map((k) => networthAt(k, today));
  const last = series[series.length - 1];
  const yearAgo = series.find((s) => s.k === addMonths(today.slice(0, 7), -12));
  const nowRows = [
    ...accts.map((a) => ({ name: accountLabel(a), side: "bezit", value: a.monthly[today.slice(0, 7)] ?? Object.values(a.monthly).pop(), date: a.anchor_date, auto: true })),
    ...(hasMort ? [{ name: "Hypotheek (berekend)", side: "schuld", value: mbal[today.slice(0, 7)] ?? Object.values(mbal).pop(), date: today, auto: true }] : []),
    ...assets.map((a) => ({ id: a.id, name: a.name, side: a.side, value: valueAt(a.valuations, today), date: (a.valuations[a.valuations.length - 1] || {}).date, vals: a.valuations })),
  ];
  const needBalances = !accts.length && S.data.sources.bank;

  $("#tab-networth").innerHTML = `
    ${needBalances ? `<div class="notice">Het saldo van je betaalrekening is nog niet bekend. Importeer je laatste CAMT.053-bestand van je bank nog een keer (tabblad Importeren); dubbele transacties worden overgeslagen, maar het eindsaldo wordt dan opgeslagen.</div>` : ""}
    <div class="kpis" style="grid-template-columns:repeat(3,1fr)">
      <div class="kpi accent"><div class="l">Netto vermogen</div><div class="v">${last ? eur(last.net, 1) : "–"}</div>
        <div class="h">${yearAgo && last ? `${last.net - yearAgo.net >= 0 ? "+" : "−"}${eur(Math.abs(last.net - yearAgo.net), 1)} t.o.v. een jaar geleden` : "bezittingen min schulden"}</div></div>
      <div class="kpi"><div class="l">Bezittingen</div><div class="v">${last ? eur(last.assetsSum, 1) : "–"}</div></div>
      <div class="kpi"><div class="l">Schulden</div><div class="v">${last ? eur(last.debt, 1) : "–"}</div></div>
    </div>
    <div class="grid2">
      <div class="panel">
        <h2>Netto vermogen per maand</h2>
        ${series.length > 1 ? lineChart(series) : `<p class="muted">${assets.length
          ? `Er is nog maar één meetpunt. Voer bij <em>bijwerken</em> ook een eerdere waarde in (bijvoorbeeld per 1 januari) voor elke post, dan verschijnt hier het verloop.`
          : "Voeg bezittingen en schulden toe om het verloop te zien."}</p>`}
        <p class="muted" style="font-size:12px;margin:8px 0 0">Tussen twee waarderingen van een post loopt de waarde geleidelijk (naar rato van de dagen) van de ene naar de andere; na de laatste waardering geldt die waarde. De grafiek begint bij de eerste maand waarin een rekening of post een waarde heeft; een post die later begint, telt mee vanaf zijn eerste waarde.
          Het betaalrekeningsaldo is teruggerekend vanaf het laatste eindsaldo in je bankexport.</p>
      </div>
      <div>
        <div class="panel">
          <h2>Bezittingen en schulden</h2>
          <table class="nw">
            <tr><th>Post</th><th class="num">Waarde</th><th>Bijgewerkt</th><th></th></tr>
            ${nowRows.map((r) => `<tr>
              <td>${esc(r.name)} <span class="tag ${r.side === "schuld" ? "warn" : ""}">${esc(r.side)}</span>${r.auto ? '<span class="tag">automatisch</span>' : ""}</td>
              <td class="num">${r.value != null ? (r.side === "schuld" ? "−" : "") + eur(r.value, 1) : "–"}</td>
              <td class="muted" style="font-size:12.5px">${r.date ? esc(fmtDate(r.date)) : ""}</td>
              <td class="num">${r.auto ? "" : `<button class="link small" data-editasset="${r.id}">bijwerken</button>`}</td></tr>
              ${!r.auto && S.editAsset === r.id ? `<tr class="editrow"><td colspan="4">
                <div class="row">
                  <input type="text" id="a-val" placeholder="Waarde, bijv. 125.000" style="width:150px">
                  <input type="date" id="a-date" value="${today}">
                  <button class="primary" data-savevalue="${r.id}">Opslaan</button>
                  <button class="link small" data-delasset="${r.id}">post verwijderen</button>
                </div>
                ${r.vals.length ? `<div class="muted" style="font-size:12px;margin-top:8px">Eerdere waarden: ${r.vals.slice().reverse().map((v) =>
                  `${esc(fmtDate(v.date))} ${eur(v.value, 1)} <button class="link small" data-delvalue="${r.id}" data-date="${esc(v.date)}" title="Verwijderen" aria-label="Waarde van ${esc(fmtDate(v.date))} verwijderen">×</button>`).join(" · ")}</div>` : ""}
              </td></tr>` : ""}`).join("")}
          </table>
        </div>
        <div class="panel">
          <h2>Post toevoegen</h2>
          <div class="row">
            <input type="text" id="n-name" placeholder="Bijv. Beleggingsrekening" style="flex:1;min-width:150px">
            <select id="n-side"><option value="bezit">Bezit</option><option value="schuld">Schuld</option></select>
          </div>
          <div class="row" style="margin-top:8px">
            <input type="text" id="n-val" placeholder="Huidige waarde" style="width:150px">
            <input type="date" id="n-date" value="${today}">
            <button class="primary" data-addasset="1">Toevoegen</button>
          </div>
          <p class="muted" style="font-size:12.5px;margin-bottom:0">Bijvoorbeeld: een beleggingsrekening (bezit), de woning tegen de WOZ- of taxatiewaarde (bezit). De hypotheek voer je hieronder in per leningdeel.
            Ingelezen bankrekeningen staan er al vanzelf bij; voeg ze niet nog eens toe.
            Oudere waarden kun je ook invoeren met een eerdere datum, dan loopt de grafiek verder terug.</p>
        </div>
      </div>
    </div>
    ${mortgagePanel()}`;
}


/* ---------- Hypotheek */

const KIND_LABEL = { annuitair: "Annuïtair", lineair: "Lineair", aflossingsvrij: "Aflossingsvrij" };
const pctFmt = (r) => String(r).replace(".", ",") + "%";

function mortgagePanel() {
  const m = S.data.mortgage || { parts: [] };
  const st = S.data.settings || {};
  const parts = m.parts || [];
  const today = localToday();
  const tot = (f) => parts.reduce((a, p) => a + (p[f] || 0), 0);
  const edit = S.editPart ? parts.find((p) => p.id === S.editPart) : null;
  const form = (p) => `
    <div class="mform">
      <input type="text" id="m-name" placeholder="Naam, bijv. Leningdeel 1" value="${esc(p ? p.name : "")}">
      <input type="text" id="m-principal" placeholder="Hoofdsom, bijv. 250.000" value="${p ? (p.principal / 100).toLocaleString("nl-NL") : ""}">
      <input type="text" id="m-rate" placeholder="Rente %, bijv. 3,85" value="${p ? String(p.rate).replace(".", ",") : ""}">
      <input type="text" id="m-years" placeholder="Looptijd (jaren)" value="${p ? p.term_months / 12 : "30"}">
      <label class="muted" style="font-size:12px">Ingangsdatum <input type="date" id="m-start" value="${p ? esc(p.start) : ""}"></label>
      <select id="m-kind">${Object.entries(KIND_LABEL).map(([k, l]) => `<option value="${k}" ${p && p.kind === k ? "selected" : ""}>${l}</option>`).join("")}</select>
      <button class="primary" data-savepart="${p ? p.id : "new"}">${p ? "Opslaan" : "Leningdeel toevoegen"}</button>
      ${p ? `<button class="link small" data-canceledit="1">annuleren</button>` : ""}
    </div>`;

  return `<div class="panel">
    <div class="row" style="justify-content:space-between;align-items:baseline">
      <h2 style="margin:0">Hypotheek</h2>
      ${parts.length ? `<span class="muted" style="font-size:13px">restschuld nu <strong style="color:var(--ink)">${eur(tot("balance_now"), 1)}</strong></span>` : ""}
    </div>
    ${parts.length ? `
    <div class="kpis" style="grid-template-columns:repeat(4,1fr);margin:14px 0">
      <div class="kpi"><div class="l">Maandlast (bruto)</div><div class="v" style="font-size:20px">${eur(tot("payment_now"), 1)}</div><div class="h">deze maand</div></div>
      <div class="kpi"><div class="l">Waarvan rente</div><div class="v" style="font-size:20px">${eur(tot("interest_now"), 1)}</div><div class="h">${eur(tot("interest_year"), 1)} dit jaar</div></div>
      <div class="kpi"><div class="l">Waarvan aflossing</div><div class="v" style="font-size:20px">${eur(tot("repayment_now"), 1)}</div><div class="h">${eur(tot("repayment_year"), 1)} dit jaar</div></div>
      <div class="kpi"><div class="l">Oorspronkelijk</div><div class="v" style="font-size:20px">${eur(tot("principal"), 1)}</div><div class="h">${eur(tot("principal") - tot("balance_now"), 1)} afgelost</div></div>
    </div>
    <table class="parts">
      <tr><th>Leningdeel</th><th>Vorm</th><th class="num">Rente</th><th class="num">Hoofdsom</th><th class="num">Restschuld</th><th>Looptijd</th><th></th></tr>
      ${parts.map((p) => `<tr>
        <td><strong>${esc(p.name)}</strong></td><td>${KIND_LABEL[p.kind]}</td>
        <td class="num">${pctFmt(p.rate_now)}</td><td class="num">${eur(p.principal, 1)}</td><td class="num">${eur(p.balance_now ?? p.principal, 1)}</td>
        <td class="muted" style="font-size:12.5px">${esc(fmtDate(p.start))} t/m ${p.end_month ? esc(monthLabel(p.end_month)) : "–"}</td>
        <td class="num"><button class="link small" data-partdetail="${p.id}">${S.partDetail === p.id ? "sluiten" : "details"}</button></td></tr>
        ${S.partDetail === p.id ? `<tr class="editrow"><td colspan="7">
          <div class="grid2" style="gap:18px">
            <div>
              <h3 style="margin-top:4px">Renteherzieningen</h3>
              ${p.rates.length ? p.rates.map((r) => `<div>${esc(fmtDate(r.date))}: ${pctFmt(r.rate)} <button class="link small" data-delrate="${p.id}" data-date="${esc(r.date)}" title="Verwijderen" aria-label="Renteherziening van ${esc(fmtDate(r.date))} verwijderen">×</button></div>`).join("") : '<p class="muted" style="font-size:12.5px;margin:0">Nog geen; de rente is sinds de start ' + pctFmt(p.rate) + '.</p>'}
              <div class="row" style="margin-top:8px"><input type="date" id="r-date-${p.id}" aria-label="Ingangsdatum nieuwe rente">
                <input type="text" id="r-rate-${p.id}" placeholder="Nieuwe rente %" style="width:120px"><button data-addrate="${p.id}">Toevoegen</button></div>
            </div>
            <div>
              <h3 style="margin-top:4px">Correcties restschuld</h3>
              ${p.corrections.length ? p.corrections.map((c) => `<div>${esc(fmtDate(c.date))}: ${eur(c.balance, 1)} <button class="link small" data-delcorr="${p.id}" data-date="${esc(c.date)}" title="Verwijderen" aria-label="Correctie van ${esc(fmtDate(c.date))} verwijderen">×</button></div>`).join("") : '<p class="muted" style="font-size:12.5px;margin:0">Bijvoorbeeld de restschuld uit het jaaroverzicht, of na een extra aflossing.</p>'}
              <div class="row" style="margin-top:8px"><input type="date" id="c-date-${p.id}" value="${today}" aria-label="Datum">
                <input type="text" id="c-bal-${p.id}" placeholder="Restschuld" style="width:120px"><button data-addcorr="${p.id}">Toevoegen</button></div>
            </div>
          </div>
          <div class="row" style="margin-top:12px;gap:16px">
            <button class="link small" data-editpart="${p.id}">Gegevens wijzigen</button>
            <button class="link small" data-delpart="${p.id}">Leningdeel verwijderen</button>
          </div>
        </td></tr>` : ""}`).join("")}
    </table>` : `<p class="muted" style="font-size:13px">Voer je hypotheek in per leningdeel. De restschuld wordt per maand berekend en telt mee als schuld in je vermogen.</p>`}
    <h3>${edit ? "Leningdeel wijzigen" : "Leningdeel toevoegen"}</h3>
    ${form(edit)}
    ${parts.length ? `<h3>Maandtermijn splitsen</h3>
    <label style="display:flex;gap:8px;align-items:flex-start;font-size:13px">
      <input type="checkbox" id="m-split" ${(S.mSettings ? S.mSettings.split : st.mortgage_split) ? "checked" : ""} style="margin-top:3px">
      <span>Splits de hypotheekbetaling op je rekening in rente (blijft een uitgave onder <em>Huur &amp; hypotheek</em>) en aflossing (vermogensopbouw, telt niet mee als uitgave).
      Herkend aan de tekst hieronder in de tegenpartij of omschrijving; meerdere zoekteksten scheid je met |, bijvoorbeeld HYPOTHE|LENING.</span>
    </label>
    <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 0 0 28px;font-size:13px">
      <input type="text" id="m-match" value="${esc(S.mMatchDraft ?? (st.mortgage_match || "HYPOTHE"))}" style="width:24ch;max-width:100%;box-sizing:border-box;padding:2px 6px" aria-label="Zoektekst voor de hypotheektermijn">
      <button class="link small" data-savemsettings="1">opslaan</button>
    </div>
    ${mortgageMatchNote(st.mortgage_match) ? `<p class="notice info" style="margin:8px 0 0">Het hypotheekpatroon zoekt nu letterlijk, zonder verschil tussen hoofd- en kleine letters. Tekens als . * ( ) [ ] en \\ zijn gewone tekens; alleen | betekent 'of'. Controleer of je hypotheektermijnen nog worden gesplitst en pas het patroon zo nodig aan.</p>` : ""}` : ""}
  </div>`;
}

// Het hypotheekpatroon zoekt letterlijk (#104); bevat het tekens die in een
// regex iets betekenden, dan legt een melding uit hoe het nu werkt. Alleen |
// (of) en gewone tekens zoals - geven geen melding.
function mortgageMatchNote(pattern) {
  return /[.*+?^${}()[\]\\]/.test(pattern || "");
}

/* Slaat het vinkje of de zoektekst voor de maandtermijn op (#139). Het
   verzoek stuurt beide waarden; S.mSettings onthoudt per waarde de laatste
   keuze, en de verzoeken lopen na elkaar (S.mQueue), zodat een ouder
   verzoek een nieuwere keuze niet overschrijft. Een geslaagd verzoek zet de
   verzonden waarden meteen in S.data.settings, nog vóór de reload: een
   wijziging terwijl die loopt, begint dan bij de laatst opgeslagen stand.
   Zijn alle verzoeken klaar, dan gelden weer de opgeslagen instellingen.
   Elk verzoek gaat met het generatietoken van het moment van klikken (#17):
   na een terugzetting krijgt een wachtend verzoek 409 en verandert er niets. */
function saveMortgageSettings(change) {
  const st = S.data.settings || {};
  const token = S.data.generation, current = () => S.data && S.data.generation === token;
  S.mSettings = Object.assign(S.mSettings || { split: !!st.mortgage_split, match: st.mortgage_match || "" }, change);
  S.mPending = (S.mPending || 0) + 1;
  const run = () => {
    const body = Object.assign({ action: "settings" }, S.mSettings);
    return api("/api/mortgage", body, withToken(token)).then((r) => {
      if (current()) Object.assign(S.data.settings || (S.data.settings = {}), { mortgage_split: body.split, mortgage_match: body.match });
      return r;
    });
  };
  const p = (S.mQueue || Promise.resolve()).then(run).finally(() => { if (current() && !--S.mPending) S.mSettings = undefined; });
  S.mQueue = p.catch(() => {});
  return p;
}

/* Na het opnieuw tekenen de focus terug op het vinkje, maar alleen als hij
   daar nog stond (of nergens, op body); anders niet afpakken. */
function refocusSplit(el) {
  const a = document.activeElement;
  if (a && a !== el && a !== document.body) return;
  const again = $("#m-split"); if (again && again.focus) again.focus();
}

/* De vraag vooraf en de melding achteraf bij het verwijderen van een waarde
   van een post, een renteherziening, een correctie of een vakantie (#138),
   voor de dataset van de knop. Beide noemen wat er weggaat. */
function removalText(ds) {
  const d = fmtDate(ds.date);
  if (ds.delvalue) {
    const a = ((S.data.networth || {}).assets || []).find((x) => x.id === +ds.delvalue) || { name: "", valuations: [] };
    const v = a.valuations.find((x) => x.date === ds.date);
    return [`De waarde van ${a.name} op ${d}${v ? ` (${eur(v.value, 1)})` : ""} verwijderen?`,
      `Waarde van ${a.name} op ${d} verwijderd`];
  }
  if (ds.delrate || ds.delcorr) {
    const p = ((S.data.mortgage || {}).parts || []).find((x) => x.id === +(ds.delrate || ds.delcorr)) || { name: "", rates: [], corrections: [] };
    if (ds.delrate) {
      const r = p.rates.find((x) => x.date === ds.date);
      return [`De renteherziening van ${p.name} per ${d}${r ? ` (${pctFmt(r.rate)})` : ""} verwijderen?`,
        `Renteherziening van ${p.name} per ${d} verwijderd`];
    }
    const c = p.corrections.find((x) => x.date === ds.date);
    return [`De correctie van ${p.name} op ${d}${c ? ` (restschuld ${eur(c.balance, 1)})` : ""} verwijderen?`,
      `Correctie van ${p.name} op ${d} verwijderd`];
  }
  const v = (S.data.vacations || []).find((x) => x.id === +ds.delvacation) || { name: "" };
  return [`De vakantieperiode ${v.name}${v.start ? ` (${fmtDate(v.start)} t/m ${fmtDate(v.end)})` : ""} verwijderen?`,
    `Vakantieperiode ${v.name} verwijderd`];
}

function lineChart(series) {
  // pr: rechts ruimte voor een gecentreerd maandlabel (ongeveer 40 breed)
  // onder het laatste punt, dat anders over de rand valt (#72)
  const W = 640, H = 240, pl = 64, pb = 26, pt = 12, pr = 28;
  const vals = series.map((s) => s.net);
  let lo = Math.min(0, ...vals), hi = Math.max(1, ...vals);
  const step = niceStep((hi - lo) / 4);
  lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const x = (i) => pl + ((W - pl - pr) * i) / Math.max(1, series.length - 1);
  const y = (v) => pt + (H - pt - pb) * (1 - (v - lo) / (hi - lo));
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Netto vermogen per maand">`;
  for (let v = lo; v <= hi; v += step) {
    s += `<line class="gridline" x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}"/>`;
    s += `<text x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${esc(EUR0.format(v / 100))}</text>`;
  }
  s += `<path class="nwline" d="${series.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.net)}`).join("")}"/>`;
  const every = Math.ceil(series.length / 10);
  series.forEach((p, i) => {
    s += `<g class="hover"><title>${monthLabel(p.k)}: ${eur(p.net)} (bezit ${eur(p.assetsSum)}, schuld ${eur(p.debt)})</title>
      <rect x="${x(i) - (W - pl - pr) / series.length / 2}" y="${pt}" width="${(W - pl - pr) / series.length}" height="${H - pt - pb}" fill="transparent"/>
      <circle class="nwdot" cx="${x(i)}" cy="${y(p.net)}" r="${series.length > 24 ? 0 : 3}"/></g>`;
    if (i % every === 0) s += `<text x="${x(i)}" y="${H - 8}" text-anchor="middle">${monthLabel(p.k)}</text>`;
  });
  return s + "</svg>";
}

/* ---------- Jaaroverzicht (#100) */

const MONTHS_FULL = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober", "november", "december"];
const YEAR = {
  gifts: "Schenkingen & giften", decl: "Declaraties werkgever", charity: "Goede doelen",
  care: ["Zorgkosten", "Tandarts", "Brillen & lenzen"], taxIn: "Belastingdienst & toeslagen",
  before: ["Reizen", "Overnachtingen"], there: "Uitgaven op vakantie", refunds: "Terugbetalingen (Tikkie e.d.)",
};
const monthName = (k) => MONTHS_FULL[+k.slice(5, 7) - 1];
const monthsText = (list) => (list.length === 1 ? monthName(list[0]) : `${monthName(list[0])} t/m ${monthName(list[list.length - 1])}`);

/* De jaren met gegevens, nieuwste eerst. */
function yearChoices() {
  return [...new Set(S.data.transactions.map((t) => t.date.slice(0, 4)))].sort().reverse();
}

/* Welke maanden van jaar Y meetellen (keuze 1 in het plan): van januari, of
   de eerste maand met gegevens, tot en met de laatste volledige maand, met
   dezelfde grens als Per kalenderjaar. 'partial' zijn de onvolledige maanden
   van dat jaar, 'common' de maandnummers ("01".."12") die in Y en Y−1 allebei
   volledig zijn: alleen daarover gaat de vergelijking met het vorige jaar.
   'barYears' zijn de tot drie eerdere jaren met transacties, oudste eerst,
   alleen voor de grafiek Maandritme (#164); een jaar zonder transacties
   ertussen valt weg. */
function yearMonths(Y) {
  const d = S.data, txs = d.transactions;
  const firstKey = monthKey(txs[txs.length - 1].date), endKey = monthKey(d.end_date);
  const lastFull = lastFullMonth(coverageEnd().through);
  const span = (y) => {
    const from = `${y}-01` < firstKey ? firstKey : `${y}-01`, to = `${y}-12` < lastFull ? `${y}-12` : lastFull;
    return from <= to ? monthsBetween(from, to) : [];
  };
  const prevY = String(+Y - 1);
  const months = span(Y), prevMonths = span(prevY);
  const prevNums = new Set(prevMonths.map((k) => k.slice(5)));
  const partStart = addMonths(lastFull, 1) > `${Y}-01` ? addMonths(lastFull, 1) : `${Y}-01`;
  const partEnd = `${Y}-12` < endKey ? `${Y}-12` : endKey;
  const partial = partStart <= partEnd ? monthsBetween(partStart, partEnd) : [];
  const txYears = new Set(yearChoices());
  const barYears = [3, 2, 1].map((n) => String(+Y - n)).filter((y) => txYears.has(y))
    .map((y) => ({ y, months: y === prevY ? prevMonths : span(y) })).filter((b) => b.months.length);
  return { Y, prevY, months, prevMonths, partial, lastFull, barYears, common: months.map((k) => k.slice(5)).filter((m) => prevNums.has(m)) };
}

/* Alle bedragen van het Jaaroverzicht in één ronde over de transacties,
   volgens de rekenregels in het plan: uitgaven −Σ amount, inkomsten Σ amount,
   uitgesloten posten en overboekingen tellen niet mee in de gewone cijfers.
   'pastExpByMonth' zijn de uitgaven per maand van de eerdere jaren in de
   grafiek (ym.barYears); de rest vergelijkt alleen met het vorige jaar. */
function yearSums(ym) {
  const { Y, prevY } = ym;
  const pastMonths = ym.barYears.flatMap((b) => b.months);
  const cur = new Set(ym.months), past = new Set(pastMonths);
  const comCur = new Set(ym.common.map((m) => `${Y}-${m}`)), comPrev = new Set(ym.common.map((m) => `${prevY}-${m}`));
  const r = {
    exp: 0, inc: 0, expByMonth: {}, pastExpByMonth: {}, cat: Object.create(null), incCat: Object.create(null),
    excl: { n: 0, total: 0, cats: new Set() }, gifts: 0, decl: { n: 0, total: 0 },
    charity: 0, care: 0, taxIn: 0, merch: {}, oneoff: [], labels: {},
  };
  ym.months.forEach((k) => (r.expByMonth[k] = 0));
  pastMonths.forEach((k) => (r.pastExpByMonth[k] = 0));
  const careSet = new Set(YEAR.care);
  for (const t of S.data.transactions) {
    const k = monthKey(t.date), inCur = cur.has(k), inPast = past.has(k);
    if (!inCur && !inPast) continue;
    // projecten: zoals op het tabblad Projecten tellen uitgesloten posten mee,
    // en een gesplitste hypotheektermijn met de hele termijn (labelAmount, #81)
    if (inCur && t.labels && t.labels.length) {
      for (const id of t.labels) {
        const l = (r.labels[id] = r.labels[id] || { cost: 0, refunds: 0 });
        if (t.kind === "expense") l.cost -= labelAmount(t);
        else if (t.kind === "income" && t.category === YEAR.refunds) l.refunds += labelAmount(t);
      }
    }
    if (inCur && t.category === YEAR.gifts && t.amount > 0) r.gifts += t.amount;
    if (t.excluded) {
      if (inCur && t.kind === "expense") { r.excl.n++; r.excl.total -= t.amount; r.excl.cats.add(t.category); }
      continue;
    }
    const com = comCur.has(k) ? "cur" : comPrev.has(k) ? "prev" : null;
    if (t.kind === "expense") {
      const v = -t.amount;
      if (inPast) r.pastExpByMonth[k] += v;
      if (com) (r.cat[t.category] = r.cat[t.category] || { cur: 0, prev: 0 })[com] += v;
      if (!inCur) continue;
      r.exp += v; r.expByMonth[k] += v;
      if (t.category === YEAR.decl) { r.decl.n++; r.decl.total += v; }
      if (t.category === YEAR.charity) r.charity += v;
      if (careSet.has(t.category)) r.care += v;
      const m = (r.merch[t.merchant_key] = r.merch[t.merchant_key] || { name: t.counterparty, n: 0, s: 0, cat: t.category });
      m.n++; m.s += v;
      if (!t.group && t.amount < 0) r.oneoff.push(t);
    } else if (t.kind === "income") {
      if (com) (r.incCat[t.category] = r.incCat[t.category] || { cur: 0, prev: 0 })[com] += t.amount;
      if (!inCur) continue;
      r.inc += t.amount;
      if (t.category === YEAR.taxIn && t.amount > 0) r.taxIn += t.amount;
    }
  }
  r.oneoff.sort((a, b) => a.amount - b.amount);
  return r;
}

/* Vermogen begin en eind (keuze in het plan): 31 december van het vorige
   jaar en het eind van de laatste meetellende maand. */
function networthYear(ym) {
  const nw = S.data.networth || { accounts: [], assets: [] };
  const hasMort = Object.keys((S.data.mortgage || {}).monthly_balance || {}).length > 0;
  if (!(nw.accounts || []).length && !(nw.assets || []).length && !hasMort) return null;
  const today = localToday(), endK = ym.months[ym.months.length - 1];
  const a = networthAt(`${ym.prevY}-12`, today), b = networthAt(endK, today);
  const sum = (x) => (x.accounts.length && x.accounts.every((r) => r.value != null) ? x.accounts.reduce((s, r) => s + r.value, 0) : null);
  const rows = [];
  if (a.accounts.length && (sum(a) != null || sum(b) != null)) rows.push({ name: "Rekeningen", begin: sum(a), end: sum(b), side: "bezit" });
  // een post die er toen nog niet was, telt als 0; bestond hij op geen van beide momenten, dan valt hij weg
  b.posts.forEach((p, i) => {
    if (p.value != null || a.posts[i].value != null) rows.push({ name: p.name, begin: a.posts[i].value || 0, end: p.value || 0, side: p.side });
  });
  if (b.mortgage != null) rows.push({ name: "Hypotheek (restschuld)", begin: a.mortgage, end: b.mortgage, side: "schuld" });
  if (!rows.length) return null;
  const endDay = endK === today.slice(0, 7) ? today : monthEnd(endK);
  return { rows, begin: a.complete ? a.net : null, end: b.complete ? b.net : null, endDay };
}

/* Rente over het hele kalenderjaar, aflossing (met correcties) van januari
   tot en met de laatste meetellende maand (keuze 3). */
function mortgageYear(ym) {
  const m = S.data.mortgage || {};
  if (!(m.parts || []).length) return null;
  const endK = ym.months[ym.months.length - 1];
  let interest = 0, repaid = 0;
  for (const [k, v] of Object.entries(m.interest_by_month || {})) if (k.slice(0, 4) === ym.Y) interest += v;
  for (const [k, v] of Object.entries(m.repaid_by_month || {})) if (k.slice(0, 4) === ym.Y && k <= endK) repaid += v;
  return { interest, repaid, partial: endK < `${ym.Y}-12` };
}

/* Vaste lasten aan het eind van het jaar tegenover eind vorig jaar (keuzes 7
   en 8). Het jaar van de nieuwste gegevens gebruikt de huidige stand, eerdere
   jaren de stand op 31 december uit de server. Vergeleken wordt alleen als de
   gegevens het hele vorige jaar beslaan. */
function fixedYear(ym) {
  const d = S.data, newest = d.end_date.slice(0, 4);
  const at = (y) => (y === newest ? d.recurring : (d.recurring_year_end || {})[y]);
  const now = at(ym.Y) || [];
  const firstKey = monthKey(d.transactions[d.transactions.length - 1].date);
  // vergelijken vraagt minstens vier maanden in het vorige jaar (september
  // t/m december), genoeg om maandelijkse lasten te herkennen
  const before = firstKey <= `${ym.prevY}-09` ? at(ym.prevY) || null : null;
  // begint de reeks pas in de loop van het vorige jaar, dan kon een jaarlijkse
  // last daar nog niet herkend worden: 'nieuw' alleen met een eerste betaling in Y
  const partPrev = firstKey > `${ym.prevY}-01`;
  const total = (list) => list.filter((x) => x.active).reduce((a, x) => a + x.monthly, 0);
  const out = { total: total(now), peil: ym.Y === newest ? d.end_date : `${ym.Y}-12-31`, before: null, partPrev, since: firstKey, added: [], back: [], stopped: [], dearer: [], cheaper: [] };
  if (!before) return out;
  out.before = total(before);
  const bKey = new Map(before.map((x) => [x.key, x])), bMerch = new Set(before.map((x) => x.merchant_key));
  const yearStart = `${ym.Y}-01-01`;
  for (const x of now) {
    const b = bKey.get(x.key);
    if (!b) {
      // een andere indeling in bedragclusters: geen betrouwbare overeenkomst
      if (x.active && x.last >= yearStart && !bMerch.has(x.merchant_key) && (!partPrev || x.first >= yearStart)) out.added.push(x);
      continue;
    }
    if (x.active && !b.active && x.last >= yearStart) out.back.push(x);
    if (!x.active && b.active) out.stopped.push(x);
    if (x.active && b.active && x.period === b.period && x.amount > b.amount)
      out.dearer.push({ x, old: b.amount, perYear: Math.round((x.amount - b.amount) * x.per_year) });
    // perYear is hier de besparing per jaar, positief
    if (x.active && b.active && x.period === b.period && x.amount < b.amount)
      out.cheaper.push({ x, old: b.amount, perYear: Math.round((b.amount - x.amount) * x.per_year) });
  }
  // actief eind vorig jaar en nu niet meer herkend telt niet als gestopt: een
  // verdwenen sleutel is onzeker (bijvoorbeeld een andere clusterindeling)
  // het hoogste bedrag bovenaan; bij gelijke bedragen op naam, dan op sleutel
  const byName = (a, b) => a.name.localeCompare(b.name, "nl") || a.key.localeCompare(b.key);
  const byMonthly = (a, b) => b.monthly - a.monthly || byName(a, b);
  const byPerYear = (a, b) => b.perYear - a.perYear || byName(a.x, b.x);
  out.added.sort(byMonthly);
  out.back.sort(byMonthly);
  out.stopped.sort(byMonthly);
  out.dearer.sort(byPerYear);
  out.cheaper.sort(byPerYear);
  return out;
}

/* Vakanties die in jaar Y beginnen (keuze 4): vooraf zijn Reizen en
   Overnachtingen strikt vóór de start, bij de eerstvolgende vakantie binnen
   365 dagen; ter plaatse is Uitgaven op vakantie binnen de periode, in
   volledige maanden. Elke transactie telt bij hoogstens één vakantie. */
function vacationsYear(ym) {
  const vacs = (S.data.vacations || []).slice().sort((a, b) => a.start.localeCompare(b.start) || a.id - b.id);
  if (!vacs.length) return [];
  const before = new Set(YEAR.before);
  const costs = new Map(vacs.map((v) => [v, { before: 0, there: 0 }]));
  for (const t of S.data.transactions) {
    if (t.excluded || t.kind !== "expense") continue;
    if (before.has(t.category)) {
      const v = vacs.find((x) => x.start > t.date);
      if (v && dayDiff(t.date, v.start) <= 365) costs.get(v).before -= t.amount;
    } else if (t.category === YEAR.there && monthKey(t.date) <= ym.lastFull) {
      const v = vacs.find((x) => x.start <= t.date && t.date <= x.end);
      if (v) costs.get(v).there -= t.amount;
    }
  }
  return vacs.filter((v) => v.start.slice(0, 4) === ym.Y).map((v) => ({ v, ...costs.get(v) }))
    .filter((x) => x.before || x.there);
}

/* Meldingen bij onvolledige bronnen: een bron die later begint of eerder
   eindigt dan de maanden die meetellen of worden vergeleken. Een bron
   waarvan alle rekeningen zijn afgesloten, mag eerder eindigen. */
function yearWarnings(ym) {
  const s = S.data.sources || {}, w = [];
  if (!ym.months.length) return w;
  const first = ym.months[0], last = ym.months[ym.months.length - 1];
  const cmpFirst = ym.common.length ? `${ym.prevY}-${ym.common[0]}` : null;
  for (const [name, src, key] of [["Bank", s.bank, "bank"], ["Amex", s.amex, "amex"]]) {
    if (!src) continue;
    const accts = (S.data.accounts || []).filter((a) => a.source === key);
    const open = accts.filter((a) => !a.closed), closed = accts.length && !open.length;
    // zoals coverageEnd: de nieuwste open rekening, zodat een afgesloten kaart
    // met recente posten een achterlopende open kaart niet verbergt
    const to = open.length ? open.map((a) => a.to).sort().pop() : src.to;
    if (monthKey(src.from) > first)
      w.push(`${name}-gegevens beginnen pas op ${fmtDate(src.from)}; de maanden daarvoor missen die posten.`);
    else if (cmpFirst && monthKey(src.from) > cmpFirst)
      w.push(`${name}-gegevens beginnen pas op ${fmtDate(src.from)}; de vergelijking met ${ym.prevY} is daardoor vertekend.`);
    // een bron die een paar dagen voor het maandeinde ophoudt, valt al onder
    // de grens van de laatste volledige maand; dit gaat over een stilgevallen bron
    if (!closed && monthKey(to) < last)
      w.push(`${name}-gegevens lopen tot ${fmtDate(to)}; latere maanden missen die posten.`);
  }
  return w;
}

const pctChange = (cur, prev) => (prev > 0 ? `${cur >= prev ? "+" : "−"}${Math.abs(Math.round(((cur - prev) / prev) * 100))}%` : cur > 0 ? "nieuw" : "–");
const money = (v) => (v < 0 ? "−" + eur(-v, 1) : eur(v, 1));
const signed = (v, round = 1) => (v === 0 ? "gelijk" : `${v > 0 ? "+" : "−"}${eur(Math.abs(v), round)}`);

/* Maandritme (#164): per maand een staaf voor het gekozen jaar en voor elk
   van de tot drie eerdere jaren met gegevens, oudste links en het lichtst. */
const barClass = (ym, y) => (y === ym.Y ? "bar-exp" : ["", "bar-prev", "bar-prev2", "bar-prev3"][+ym.Y - +y]);
const barYearsText = (ym) => {
  const ys = ym.barYears.map((b) => b.y);
  return ys.length ? `${ym.Y} naast ${ys.length === 1 ? ys[0] : `${ys.slice(0, -1).join(", ")} en ${ys[ys.length - 1]}`}` : ym.Y;
};

function yearBars(ym, sums) {
  const W = 1120, H = 222, pl = 64, pr = 16, pt = 12, pb = 26, gap = 2;
  const nums = MONTHS.map((_, i) => String(i + 1).padStart(2, "0"));
  const val = (map, k) => (k in map ? map[k] : null);
  const past = ym.barYears.map((b) => b.y), n = past.length + 1;
  const pastVal = (y, m) => val(sums.pastExpByMonth, `${y}-${m}`), curVal = (m) => val(sums.expByMonth, `${ym.Y}-${m}`);
  const all = nums.flatMap((m) => [curVal(m) || 0, ...past.map((y) => pastVal(y, m) || 0)]);
  // de stap volgt de grootste staaf, boven of onder de nullijn: anders wordt
  // hij bij alleen terugbetalingen 1 cent en de as eindeloos lang
  const { step, top } = axisScale(Math.max(1, ...all, -Math.min(0, ...all)));
  // een maand met meer terugbetaald dan uitgegeven krijgt een staaf onder de nullijn
  const bottom = -Math.ceil(-Math.min(0, ...all) / step) * step;
  const y = (v) => pt + (H - pt - pb) * ((top - v) / (top - bottom));
  const cw = (W - pl - pr) / 12, bw = Math.min(28, (cw * 0.8 - gap * (n - 1)) / n);
  const bar = (cls, x, v) => `<rect class="${cls}" x="${x}" y="${Math.min(y(v), y(0))}" width="${bw}" height="${Math.abs(y(0) - y(v))}" rx="2"/>`;
  const part = new Set(ym.partial);
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(`Uitgaven per maand in ${barYearsText(ym)}`)}">`;
  for (let v = bottom; v <= top; v += step) {
    s += `<line class="gridline" x1="${pl}" x2="${W - pr}" y1="${y(v)}" y2="${y(v)}"/>`;
    s += `<text x="${pl - 6}" y="${y(v) + 4}" text-anchor="end">${esc(EUR0.format(v / 100))}</text>`;
  }
  nums.forEach((m, i) => {
    const mid = pl + cw * i + cw / 2, x0 = mid - (n * bw + (n - 1) * gap) / 2;
    const pv = past.map((py) => pastVal(py, m)), b = curVal(m), curK = `${ym.Y}-${m}`;
    const tip = `${MONTHS_FULL[i]}: ${past.map((py, j) => `${py} ${pv[j] == null ? "geen gegevens" : eur(pv[j])}`).join(", ")}${past.length ? ", " : ""}`
      + `${ym.Y} ${b == null ? (part.has(curK) ? "onvolledig" : "nog geen gegevens") : eur(b)}`;
    s += `<g class="hover"><title>${esc(tip)}</title><rect x="${pl + cw * i}" y="${pt}" width="${cw}" height="${H - pt - pb}" fill="transparent"/>`;
    past.forEach((py, j) => { if (pv[j]) s += bar(barClass(ym, py), x0 + j * (bw + gap), pv[j]); });
    if (b) s += bar("bar-exp", x0 + past.length * (bw + gap), b);
    // boven de hoogste staaf van de eerdere jaren, zodat de tekst die niet raakt
    else if (b == null) s += `<text x="${mid}" y="${Math.max(pt, y(Math.max(0, ...pv.map((v) => v || 0))) - 6)}" text-anchor="middle" class="barnote">${part.has(curK) ? "onvolledig" : "nog geen"}</text>`;
    s += `</g><text x="${mid}" y="${H - 8}" text-anchor="middle">${MONTHS[i]}</text>`;
  });
  return s + "</svg>";
}

/* De jaarkeuze in de kop, op de plek van de periodekeuze. */
function yearPickHtml() {
  const years = yearChoices();
  if (!S.year || !years.includes(S.year)) S.year = years[0];
  return `<label for="year-pick">Jaar</label><select id="year-pick">${years.map((y) => `<option value="${esc(y)}" ${y === S.year ? "selected" : ""}>${esc(y)}</option>`).join("")}</select>`;
}

function renderYear() {
  const years = yearChoices();
  if (!S.year || !years.includes(S.year)) S.year = years[0];
  const Y = S.year, ym = yearMonths(Y), el = $("#tab-year");
  if (!ym.months.length) {
    el.innerHTML = `<div class="panel"><h2>Jaaroverzicht ${esc(Y)}</h2>
      <p class="muted">Nog geen volledige maand in ${esc(Y)}. Het overzicht begint zodra de eerste maand compleet is${years.includes(ym.prevY) ? `; kies hierboven eventueel ${esc(ym.prevY)}` : ""}.</p></div>`;
    return;
  }
  const meta = catMeta(), sections = S.data.sections || [];
  const sums = yearSums(ym), per = esc(`y${Y}`);
  const full = ym.months.length === 12;
  const periodTxt = full ? `heel ${Y}` : `${monthsText(ym.months)} ${Y} · gegevens over ${ym.months.length} ${ym.months.length === 1 ? "maand" : "maanden"}`;
  const net = sums.inc - sums.exp;
  const mSorted = ym.months.map((k) => [k, sums.expByMonth[k]]).sort((a, b) => b[1] - a[1]);
  const cmpTxt = ym.common.length ? monthsText(ym.common.map((m) => `${Y}-${m}`)) : "";
  const partCmp = ym.common.length < ym.months.length || ym.common.length < 12;
  const link = (cat, label = "Transacties bekijken") => `<button class="link small" data-cat="${esc(cat)}" data-period="${per}">${esc(label)}</button>`;

  // 3. per hoofdgroep over dezelfde maanden
  const open = S.openYearGroups || (S.openYearGroups = new Set());
  const groups = sections.filter((g) => g.kind === "expense").map((g) => {
    const cats = Object.keys(sums.cat).filter((c) => sectionOf(c, meta) === g.name).map((c) => ({ c, ...sums.cat[c] }))
      .sort((a, b) => b.cur - a.cur || b.prev - a.prev);
    const cur = cats.reduce((a, x) => a + x.cur, 0), prev = cats.reduce((a, x) => a + x.prev, 0);
    return { g, cats, cur, prev, d: cur - prev };
  }).filter((x) => x.cats.some((c) => c.cur || c.prev)).sort((a, b) => Math.abs(b.d) - Math.abs(a.d));
  const totCur = groups.reduce((a, x) => a + x.cur, 0), totPrev = groups.reduce((a, x) => a + x.prev, 0);
  const maxD = Math.max(1, ...groups.map((x) => Math.abs(x.d)));
  const groupRows = groups.map((x) => {
    const w = (Math.abs(x.d) / maxD) * 50, isOpen = open.has(x.g.name);
    const bar = x.d > 0 ? `<span class="dbar up" style="left:50%;width:${w}%"></span>` : x.d < 0 ? `<span class="dbar down" style="left:${50 - w}%;width:${w}%"></span>` : "";
    return `<tr class="${isOpen ? "open" : ""}"><td><button class="grouptoggle" data-yeargroup="${esc(x.g.name)}" aria-expanded="${isOpen}"><span class="caret" aria-hidden="true">${isOpen ? "▾" : "▸"}</span><span class="dot" style="background:${x.g.color}"></span>${esc(x.g.name)}</button></td>
      <td class="num muted">${eur(x.prev, 1)}</td><td class="num">${eur(x.cur, 1)}</td>
      <td><div class="dtrack"><span class="dmid"></span>${bar}</div><div class="dval ${x.d > 0 ? "up" : x.d < 0 ? "down" : ""}">${x.d ? `${signed(x.d)} · ${pctChange(x.cur, x.prev)}` : "gelijk"}</div></td></tr>` +
      (isOpen ? x.cats.map((c) => `<tr class="sub"><td><span class="dot" style="background:${(meta[c.c] || {}).color || "#999"}"></span>${esc(c.c)}</td>
        <td class="num muted">${eur(c.prev, 1)}</td><td class="num">${eur(c.cur, 1)}</td>
        <td class="chg ${c.cur > c.prev ? "up" : c.cur < c.prev ? "down" : ""}">${signed(c.cur - c.prev)}</td></tr>`).join("") +
        `<tr class="sub"><td colspan="4">${link("g:" + x.g.name)}</td></tr>` : "");
  }).join("");

  // 4. inkomsten per bron, in de volgorde van de categorieën
  const incRows = S.data.categories.filter((c) => c.kind === "income" && c.name !== YEAR.gifts && sums.incCat[c.name])
    .map((c) => ({ c: c.name, ...sums.incCat[c.name] })).filter((x) => x.cur || x.prev);

  const nw = networthYear(ym), mort = mortgageYear(ym), fx = fixedYear(ym), vacs = vacationsYear(ym);
  const warns = yearWarnings(ym);
  const projects = (S.data.labels || []).filter((l) => sums.labels[l.id]).map((l) => ({ l, net: sums.labels[l.id].cost - sums.labels[l.id].refunds }));
  const topMerch = Object.values(sums.merch).filter((m) => m.s > 0).sort((a, b) => b.s - a.s).slice(0, 10);
  const topTx = sums.oneoff.slice(0, 8);
  const fixedName = (x) => `${esc(x.name)} <span class="muted" style="font-size:12px">${esc(x.period.toLowerCase())}</span>`;
  // Duurder en Goedkoper geworden: dezelfde tabel, met teken en kleur; de
  // uitleg staat één keer, bij de eerste gevulde tabel
  const fixedChange = (rows, sign, cls, explain, word) => (!rows.length ? `<p class="muted">Geen vaste lasten ${word} geworden.</p>`
    : `${explain ? `<p class="muted" style="font-size:12.5px;margin:-4px 0 10px">Het gebruikelijke bedrag per keer eind ${esc(Y)} tegenover eind ${esc(ym.prevY)}.</p>` : ""}
            <div class="scroll-x"><table class="compact"><tr><th>Vaste last</th><th class="num">${esc(ym.prevY)}</th><th class="num">${esc(Y)}</th><th class="num">Per jaar</th></tr>
              ${rows.map((r) => `<tr><td>${fixedName(r.x)}</td><td class="num muted">${eur(r.old)}</td><td class="num">${eur(r.x.amount)}</td><td class="num ${cls}">${sign}${eur(r.perYear)}</td></tr>`).join("")}
              <tr class="cathead"><td>Samen</td><td></td><td></td><td class="num ${cls}">${sign}${eur(rows.reduce((a, r) => a + r.perYear, 0))}</td></tr></table></div>`);
  const vDates = (v) => {
    const [a, b] = [v.start, v.end];
    return a.slice(0, 7) === b.slice(0, 7) ? `${+a.slice(8)} t/m ${+b.slice(8)} ${monthName(b)}` : `${fmtDate(a)} t/m ${fmtDate(b)}`;
  };

  el.innerHTML = `
    ${warns.map((w) => `<div class="notice">${esc(w)}</div>`).join("")}
    <div class="panel">
      <div class="row spread">
        <h2 style="margin:0">Jaaroverzicht ${esc(Y)}</h2>
        <span class="muted" style="font-size:13px">${esc(periodTxt)} · uitgesloten posten tellen niet mee</span>
      </div>
      <div class="kpis kpis4" style="margin:14px 0 0">
        <div class="kpi"><div class="l">Uitgaven</div><div class="v sm">${eur(sums.exp, 1)}</div></div>
        <div class="kpi"><div class="l">Inkomsten</div><div class="v sm">${eur(sums.inc, 1)}</div></div>
        <div class="kpi"><div class="l">${isDeficit(net) ? "Tekort" : "Overschot"}</div><div class="v sm ${isDeficit(net) ? "deficit" : "surplus"}">${eur(balanceShown(net), 1)}</div>
          <div class="h">${sums.inc > 0 ? Math.round((balanceShown(net) / sums.inc) * 100) + (isDeficit(net) ? "% meer uitgegeven dan binnengekomen" : "% van de inkomsten") : ""}</div></div>
        <div class="kpi"><div class="l">Duurste maand</div><div class="v sm">${esc(monthName(mSorted[0][0]))}</div>
          <div class="h">${eur(mSorted[0][1], 1)}${mSorted.length > 1 ? ` · zuinigste: ${esc(monthName(mSorted[mSorted.length - 1][0]))} ${eur(mSorted[mSorted.length - 1][1], 1)}` : ""}</div></div>
      </div>
    </div>

    <div class="panel">
      <div class="row spread"><h2 style="margin:0">Maandritme</h2>
        <span class="muted" style="font-size:13px">uitgaven per maand, ${esc(barYearsText(ym))}</span></div>
      <div class="legend" style="margin-top:10px">${[...ym.barYears.map((b) => b.y), Y].map((y) => `<span><i class="${barClass(ym, y).replace("bar-", "sw-")}"></i>${esc(y)}</span>`).join("")}</div>
      <div class="scroll-x">${yearBars(ym, sums)}</div>
    </div>

    <div class="panel">
      <div class="row spread"><h2 style="margin:0">Per hoofdgroep ten opzichte van ${esc(ym.prevY)}</h2>
        ${ym.common.length ? `<span class="muted" style="font-size:13px">zelfde maanden: ${esc(cmpTxt)}</span>` : ""}</div>
      ${ym.common.length && !groupRows ? `<p class="muted" style="margin:8px 0 0">Geen uitgaven in ${esc(cmpTxt)} van beide jaren.</p>`
      : ym.common.length ? `<p class="muted" style="font-size:12.5px;margin:6px 0 10px">Totaal ${eur(totCur, 1)} tegenover ${eur(totPrev, 1)} (${pctChange(totCur, totPrev)}). Klik op een groep voor de categorieën.${partCmp ? ` De bedragen gaan over ${esc(cmpTxt)}; <em>Transacties bekijken</em> toont heel ${esc(Y)}.` : ""}</p>
      <div class="legend"><span><i class="sw-exp"></i>Meer uitgegeven</span><span><i class="sw-inc"></i>Minder uitgegeven</span></div>
      <div class="scroll-x"><table class="cmp">
        <tr><th>Hoofdgroep</th><th class="num">${esc(ym.prevY)}</th><th class="num">${esc(Y)}</th><th style="width:34%">Verschil</th></tr>
        ${groupRows}
      </table></div>`
      : `<p class="muted" style="margin:8px 0 0">Geen gegevens over dezelfde maanden in ${esc(ym.prevY)}; er valt nog niets te vergelijken.</p>`}
    </div>

    <div class="grid2">
      <div class="panel">
        <h2>Inkomsten per bron</h2>
        ${ym.common.length && incRows.length ? `<p class="muted" style="font-size:12.5px;margin:-4px 0 10px">Zelfde maanden als hierboven${partCmp ? ` (${esc(cmpTxt)})` : ""}.</p>
        <div class="scroll-x"><table class="compact"><tr><th>Bron</th><th class="num">${esc(ym.prevY)}</th><th class="num">${esc(Y)}</th><th class="num">Verschil</th></tr>
          ${incRows.map((x) => `<tr><td>${esc(x.c)}</td><td class="num muted">${eur(x.prev, 1)}</td><td class="num">${eur(x.cur, 1)}</td><td class="num muted">${signed(x.cur - x.prev)}</td></tr>`).join("")}
          <tr class="cathead"><td>Totaal</td><td class="num muted">${eur(incRows.reduce((a, x) => a + x.prev, 0), 1)}</td><td class="num">${eur(incRows.reduce((a, x) => a + x.cur, 0), 1)}</td>
            <td class="num">${signed(incRows.reduce((a, x) => a + x.cur - x.prev, 0))}</td></tr></table></div>`
        : `<p class="muted">${ym.common.length ? "Geen inkomsten in deze maanden." : `Geen gegevens over dezelfde maanden in ${esc(ym.prevY)}.`}</p>`}
      </div>
      <div class="panel">
        <h2>Vermogen en hypotheek</h2>
        ${nw ? `<p class="muted" style="font-size:12.5px;margin:-4px 0 10px">Op 31 december ${esc(ym.prevY)} en ${full ? `op 31 december ${esc(Y)}` : `aan het eind van de gegevens (${fmtDate(nw.endDay)})`}. Tussen twee waarderingen is de waarde van een post geschat.</p>
        <div class="scroll-x"><table class="compact"><tr><th></th><th class="num">Begin</th><th class="num">Eind</th><th class="num">Verschil</th></tr>
          ${nw.rows.map((r) => {
            const sg = r.side === "schuld" ? -1 : 1, f = (v) => (v == null ? "–" : (sg < 0 && v ? "−" : "") + eur(v, 1));
            return `<tr><td>${esc(r.name)}</td><td class="num muted">${f(r.begin)}</td><td class="num">${f(r.end)}</td>
              <td class="num">${r.begin == null || r.end == null ? "–" : signed(sg * (r.end - r.begin))}</td></tr>`;
          }).join("")}
          <tr class="cathead"><td>Netto vermogen</td><td class="num muted">${nw.begin == null ? "–" : money(nw.begin)}</td><td class="num">${nw.end == null ? "–" : money(nw.end)}</td>
            <td class="num">${nw.begin == null || nw.end == null ? "–" : signed(nw.end - nw.begin)}</td></tr></table></div>
        ${nw.begin == null ? `<p class="muted" style="font-size:12px;margin:6px 0 0">Het saldo van een rekening is aan het begin nog niet bekend: de reeks begint bij de eerste transactie.</p>` : ""}`
        : '<p class="muted">Nog geen rekeningsaldo, bezittingen of hypotheek ingevoerd.</p>'}
        ${mort ? `<p style="font-size:13px;margin:10px 0 0">Afgelost in ${esc(Y)}${mort.partial ? ` (${esc(monthsText([`${Y}-01`, ym.months[ym.months.length - 1]]))})` : ""}: <strong>${mort.repaid < 0 ? "−" : ""}${eur(Math.abs(mort.repaid), 1)}</strong>${mort.repaid < 0 ? ' <span class="muted">(een correctie verhoogde de restschuld)</span>' : ""}
          · rente: <strong>${eur(mort.interest, 1)}</strong> <span class="muted">(berekend over het hele jaar)</span></p>` : ""}
        <p style="margin:8px 0 0"><button class="link small" data-goto="networth">Naar Vermogen</button></p>
      </div>
    </div>

    <div class="panel">
      <div class="grid2 even">
        <div>
          <h2>Vaste lasten</h2>
          ${!fx.total && fx.before == null ? `<p class="muted" style="margin:0 0 10px">Nog geen vaste lasten herkend ${fx.peil.slice(5) === "12-31" ? `aan het eind van ${esc(Y)}` : `op ${fmtDate(fx.peil)}`}.</p>` : `<p style="margin:0 0 10px"><span class="big">${eur(fx.total)}</span> <span class="muted">per maand ${fx.peil.slice(5) === "12-31" ? `aan het eind van ${esc(Y)}` : `op ${fmtDate(fx.peil)}`}</span>
            ${fx.before != null ? `<br><span class="chg ${fx.total > fx.before ? "up" : fx.total < fx.before ? "down" : ""}">${signed(fx.total - fx.before, 0)}</span> <span class="muted">ten opzichte van eind ${esc(ym.prevY)} (${eur(fx.before)})</span>` : ""}</p>`}
          ${fx.before == null ? `<p class="muted" style="font-size:12.5px">Geen vergelijking: er zijn te weinig gegevens over ${esc(ym.prevY)} om de vaste lasten van toen te herkennen.</p>`
            : fx.partPrev ? `<p class="muted" style="font-size:12.5px">De gegevens beginnen pas in ${esc(monthName(fx.since))} ${esc(ym.prevY)}; een last die minder vaak dan elk halfjaar komt, kan eind ${esc(ym.prevY)} nog ontbreken.</p>` : ""}
          ${fx.added.length || fx.back.length || fx.stopped.length ? `<table class="compact">
            ${fx.added.length ? `<tr><th colspan="2">Nieuw in ${esc(Y)}</th></tr>${fx.added.map((x) => `<tr><td>${fixedName(x)} <span class="muted" style="font-size:12px">${x.first.slice(0, 4) === Y ? `sinds ${esc(monthName(x.first))}` : `eerste betaling ${esc(monthName(x.first))} ${esc(x.first.slice(0, 4))}`}</span></td><td class="num up-txt">+${eur(x.monthly)} p/m</td></tr>`).join("")}` : ""}
            ${fx.back.length ? `<tr><th colspan="2">Weer actief in ${esc(Y)}</th></tr>${fx.back.map((x) => `<tr><td>${fixedName(x)}</td><td class="num up-txt">+${eur(x.monthly)} p/m</td></tr>`).join("")}` : ""}
            ${fx.stopped.length ? `<tr><th colspan="2">Gestopt in ${esc(Y)}</th></tr>${fx.stopped.map((x) => `<tr><td>${fixedName(x)} <span class="muted" style="font-size:12px">laatste betaling ${esc(monthName(x.last))}${x.last.slice(0, 4) !== Y ? " " + esc(x.last.slice(0, 4)) : ""}</span></td><td class="num down-txt">−${eur(x.monthly)} p/m</td></tr>`).join("")}` : ""}
          </table>` : fx.before != null ? '<p class="muted" style="font-size:12.5px">Geen vaste lasten bijgekomen of gestopt.</p>' : ""}
          <p style="margin:8px 0 0"><button class="link small" data-goto="fixed">Naar Vaste lasten</button></p>
        </div>
        <div>
          <h2>Duurder geworden</h2>
          ${fx.before == null ? '<p class="muted">Nog geen vorig jaar om mee te vergelijken.</p>'
            : `${fixedChange(fx.dearer, "+", "up-txt", true, "duurder")}
          <h2 style="margin-top:18px">Goedkoper geworden</h2>
          ${fixedChange(fx.cheaper, "−", "down-txt", !fx.dearer.length, "goedkoper")}`}
        </div>
      </div>
    </div>

    <div class="grid2">
      <div class="panel">
        <h2>Vakanties</h2>
        ${vacs.length ? `<div class="scroll-x"><table class="compact"><tr><th>Vakantie</th><th class="num">Vooraf</th><th class="num">Ter plaatse</th><th class="num">Totaal</th></tr>
          ${vacs.map((x) => `<tr><td>${esc(x.v.name)} <span class="muted" style="font-size:12px">${esc(vDates(x.v))}</span></td><td class="num">${eur(x.before, 1)}</td><td class="num">${eur(x.there, 1)}</td><td class="num"><strong>${eur(x.before + x.there, 1)}</strong></td></tr>`).join("")}</table></div>
          <p class="muted" style="font-size:12px;margin:6px 0 14px">Vooraf: Reizen en Overnachtingen in het jaar voor de start, bij de eerstvolgende vakantie; ter plaatse: Uitgaven op vakantie tijdens de vakantie.</p>`
        : `<p class="muted">Geen vakanties met uitgaven in ${esc(Y)}.</p>`}
        <h2 style="margin-top:4px">Declaraties werkgever</h2>
        ${sums.decl.n ? `<p style="margin:0"><span class="big">${eur(sums.decl.total, 1)}</span> <span class="muted">voorgeschoten in ${sums.decl.n} ${sums.decl.n === 1 ? "betaling" : "betalingen"}</span> ${link("c:" + YEAR.decl)}</p>`
          : `<p class="muted" style="margin:0">Geen declaraties in deze maanden.</p>`}
      </div>
      <div class="panel">
        <h2>Niet meegeteld</h2>
        ${sums.excl.n || sums.gifts ? `<p class="muted" style="font-size:12.5px;margin:-4px 0 10px">Staat wel op je afschrift, maar niet in de cijfers hierboven.</p>
        <table class="compact">
          ${sums.excl.n ? `<tr><td>Uitgesloten uitgaven <span class="muted" style="font-size:12px">${sums.excl.n} ${sums.excl.n === 1 ? "post" : "posten"} · ${esc([...sums.excl.cats].join(", "))}</span></td><td class="num">${eur(sums.excl.total, 1)}</td></tr>` : ""}
          ${sums.gifts ? `<tr><td>Ontvangen schenkingen <span class="muted" style="font-size:12px">${esc(YEAR.gifts)} · telt nooit mee</span></td><td class="num">${eur(sums.gifts, 1)}</td></tr>` : ""}
        </table>
        <p style="margin:8px 0 0"><button class="link small" data-showexcluded="1" data-period="${per}">Uitgesloten posten bekijken</button></p>`
        : `<p class="muted">Niets buiten de cijfers gehouden in deze maanden.</p>`}
      </div>
    </div>

    <div class="panel">
      <div class="row spread"><h2 style="margin:0">Voor de aangifte</h2>
        <span class="muted" style="font-size:13px">totalen uit je eigen gegevens · of iets aftrekbaar is, hangt af van de regels van de Belastingdienst</span></div>
      <div class="kpis kpis4" style="margin:14px 0 0">
        <div class="kpi"><div class="l">Berekende hypotheekrente</div><div class="v sm">${mort ? eur(mort.interest, 1) : "–"}</div>
          <div class="h">${mort ? "berekend uit de hypotheekgegevens, heel het jaar" : "geen hypotheek ingevoerd"} · <button class="link small" data-goto="networth">Hypotheek</button></div></div>
        <div class="kpi"><div class="l">Giften</div><div class="v sm">${eur(sums.charity, 1)}</div><div class="h">categorie ${esc(YEAR.charity)} · ${link("c:" + YEAR.charity, "Transacties")}</div></div>
        <div class="kpi"><div class="l">Zorgkosten</div><div class="v sm">${eur(sums.care, 1)}</div><div class="h">${YEAR.care.map((c) => link("c:" + c, c)).join(" ")}</div></div>
        <div class="kpi"><div class="l">Ontvangen van de Belastingdienst</div><div class="v sm">${eur(sums.taxIn, 1)}</div><div class="h">teruggaven en toeslagen · ${link("c:" + YEAR.taxIn, "Transacties")}</div></div>
      </div>
      ${full ? "" : `<p class="muted" style="font-size:12px;margin:8px 0 0">Behalve de rente gaat het over ${esc(monthsText(ym.months))}.</p>`}
    </div>

    <div class="panel">
      <div class="grid3">
        <div><h3 style="margin-top:0">Meeste uitgegeven bij</h3>
          ${topMerch.length ? `<table class="compact">${topMerch.map((m, i) => `<tr><td class="muted num" style="width:22px;text-align:left">${i + 1}</td>
            <td><span class="dot" style="background:${(meta[m.cat] || {}).color || "#999"}"></span>${esc(m.name)} <span class="muted" style="font-size:12px">${m.n}×</span></td>
            <td class="num">${eur(m.s, 1)}</td></tr>`).join("")}</table>` : '<p class="muted">Geen uitgaven.</p>'}</div>
        <div><h3 style="margin-top:0">Grootste eenmalige uitgaven</h3>
          ${topTx.length ? `<table class="compact">${topTx.map((t) => `<tr><td class="muted" style="font-size:12.5px;white-space:nowrap">${fmtDate(t.date)}</td>
            <td>${esc(t.counterparty)}</td><td class="num">${eur(-t.amount, 1)}</td></tr>`).join("")}</table>` : '<p class="muted">Geen eenmalige uitgaven.</p>'}</div>
        <div><h3 style="margin-top:0">Projecten</h3>
          ${projects.length ? `<table class="compact">${projects.map(({ l, net: n }) => `<tr><td><span class="dot" style="background:${esc(l.color)}"></span>${esc(l.name)}${l.archived_at ? ' <span class="muted" style="font-size:12px">afgerond</span>' : ""}</td><td class="num">${eur(n, 1)}</td></tr>`).join("")}</table>
            <p class="muted" style="font-size:12px">Netto in deze maanden; uitgesloten posten tellen hier mee, zoals bij Projecten.</p>` : '<p class="muted">Geen projecten in deze maanden.</p>'}</div>
      </div>
    </div>`;
}

/* ---------- Vaste lasten */

function renderFixed() {
  const meta = catMeta();
  const all = S.data.recurring;
  const active = all.filter((x) => x.active);
  const inactive = all.filter((x) => !x.active);
  const total = active.reduce((a, x) => a + x.monthly, 0);
  const totalYear = active.reduce((a, x) => a + x.yearly, 0);
  const main = mainCardholder();

  const groups = {};
  active.forEach((x) => (groups[x.category] = groups[x.category] || []).push(x));
  const order = Object.keys(groups).sort((a, b) =>
    groups[b].reduce((s, x) => s + x.monthly, 0) - groups[a].reduce((s, x) => s + x.monthly, 0));

  const row = (x) => `<tr class="${x.active ? "" : "inactive"}">
      <td>${esc(x.name)}${x.cardholder && x.source === "amex" && x.cardholder !== main ? `<span class="tag">${esc(x.cardholder)}</span>` : ""}${x.manual ? '<span class="tag">handmatig</span>' : ""}
        <div class="desc">${x.source === "amex" ? "Amex" : "Bank"} · ${x.count}× sinds ${fmtDate(x.first)}</div></td>
      <td>${esc(x.period)}</td>
      <td class="num">${eur(x.amount)}</td>
      <td class="num">${eur(x.monthly)}</td>
      <td class="num">${eur(x.yearly)}</td>
      <td class="num">${fmtDate(x.last)}</td>
      <td class="num"><button class="link small" data-notfixed="${esc(x.key)}" title="Dit is geen vaste last">niet vast</button></td>
    </tr>`;
  const head = `<tr><th>Omschrijving</th><th>Frequentie</th><th class="num">Bedrag</th><th class="num">Per maand</th><th class="num">Per jaar</th><th class="num">Laatst</th><th></th></tr>`;

  const excluded = S.data.excluded_recurring;

  $("#tab-fixed").innerHTML = `
    ${staleNotices()}
    <div class="kpis" style="grid-template-columns:repeat(3,1fr)">
      <div class="kpi accent"><div class="l">Totaal per maand</div><div class="v">${eur(total)}</div></div>
      <div class="kpi"><div class="l">Totaal per jaar</div><div class="v">${eur(totalYear)}</div></div>
      <div class="kpi"><div class="l">Actieve posten</div><div class="v">${active.length}</div><div class="h">${inactive.length} beëindigd</div></div>
    </div>
    <div class="notice info">Automatisch herkend op basis van regelmaat en bedrag. Klopt iets niet, klik dan op <em>niet vast</em>;
      een gemiste vaste last voeg je toe via het tabblad Transacties. Jaarlasten worden pas herkend als ze minstens twee keer voorkomen.</div>
    <div class="panel">
      <div class="row" style="justify-content:space-between;margin-bottom:6px"><h2 style="margin:0">Actieve vaste lasten</h2>
        <button data-export="1">Exporteer als CSV</button></div>
      <table>${head}
        ${order.map((cat) => {
          const items = groups[cat];
          const sum = items.reduce((s, x) => s + x.monthly, 0);
          const sumY = items.reduce((s, x) => s + x.yearly, 0);
          const col = (meta[cat] || {}).color || "#999";
          return `<tr class="cathead"><td colspan="3"><span class="dot" style="background:${col}"></span>${esc(cat)}</td>
            <td class="num">${eur(sum)}</td><td class="num">${eur(sumY)}</td><td colspan="2"></td></tr>` + items.map(row).join("");
        }).join("") || '<tr><td colspan="7" class="muted">Nog geen vaste lasten herkend. Importeer bij voorkeur minstens 3 maanden.</td></tr>'}
      </table>
    </div>
    ${inactive.length ? `<div class="panel"><div class="row" style="justify-content:space-between">
        <h2 style="margin:0">Beëindigd <span class="muted" style="font-weight:400;font-size:12.5px">niet meer gezien in de verwachte termijn</span></h2>
        <button class="link" data-toggleinactive="1">${S.showInactive ? "Verbergen" : "Tonen"}</button></div>
        ${S.showInactive ? `<table>${head}${inactive.map(row).join("")}</table>` : ""}</div>` : ""}
    ${excluded.length ? `<div class="panel"><h2>Handmatig uitgesloten</h2>
        ${excluded.map((k) => `<div class="row" style="margin-bottom:4px"><span class="mono">${esc(prettyKey(k))}</span>
          <button class="link small" data-restore="${esc(k)}">terugzetten</button></div>`).join("")}</div>` : ""}`;
}

function mainCardholder() {
  const c = {};
  S.data.transactions.forEach((t) => { if (t.cardholder) c[t.cardholder] = (c[t.cardholder] || 0) + 1; });
  return Object.keys(c).sort((a, b) => c[b] - c[a])[0] || "";
}

function prettyKey(k) {
  if (k.startsWith("INC|")) {
    const t = S.data.transactions.find((x) => x.merchant_key === k.split("|").slice(0, 3).join("|"));
    return (t ? t.counterparty : "Incasso") + (k.split("|").length > 3 ? " (" + k.split("|")[3] + ")" : "");
  }
  return k.replace("|", " · € ");
}

function exportFixedCsv() {
  const meta = catMeta();
  const rows = [["Omschrijving", "Hoofdgroep", "Categorie", "Frequentie", "Bedrag", "Per maand", "Per jaar", "Laatst", "Bron"]];
  S.data.recurring.filter((x) => x.active).forEach((x) =>
    rows.push([x.name, sectionOf(x.category, meta), x.category, x.period, (x.amount / 100).toFixed(2).replace(".", ","),
      (x.monthly / 100).toFixed(2).replace(".", ","), (x.yearly / 100).toFixed(2).replace(".", ","), x.last, x.source]));
  const csv = rows.map((r) => r.map((c) => `"${String(c).replace(/"/g, '""')}"`).join(";")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" }));
  a.download = `vaste-lasten-${S.data.end_date}.csv`;
  a.click();
}

/* ---------- Transacties */

/* Naar Transacties vanuit een blok elders: alleen de gevraagde categorie of
   hoofdgroep ("c:..." of "g:...") of richting, de andere filters (ook een
   label, dat de periode negeert) gaan eraf. Met 'period' ("y2025", "12")
   komt ook de periodekeuze daarop te staan, zodat de lijst bij het blok past;
   zonder blijft de gekozen periode staan. Het maandfilter gaat terug naar
   Alle maanden (#165). */
function showTx({ cat = "", flow = "", period = "" } = {}) {
  Object.assign(S.txFilter, { cat, q: "", source: "", flow, fixedOnly: false, label: "", month: "", limit: 300 });
  if (period) {
    S.period = period;
    const sel = $("#period");
    if (sel) sel.value = period;
  }
  S.tab = "tx";
  render();
}

/* Het maandfilter bij Transacties (#165) geldt alleen binnen de periode: valt
   de gekozen maand erbuiten (na een periodewissel, of na een import of
   herladen), dan gaat het terug naar Alle maanden, met de gewone limiet. */
function clampTxMonth(r) {
  const f = S.txFilter;
  if (f.month && (!r || f.month < r.from || f.month > r.txTo)) { f.month = ""; f.limit = 300; }
}

/* De maanden voor het maandfilter: dezelfde als de lijst bij Alle maanden
   toont (van het begin van de periode tot het einde van de transactielijst),
   de nieuwste bovenaan. Een onvolledige maand aan het eind heet "lopend" als
   de nieuwste gegevens zelf nog niet tot het eind van die maand lopen, en
   anders "onvolledig" (een bron loopt achter). */
function txMonthOptions(r) {
  const part = new Set(r.partial), last = lastFullMonth(S.data.end_date);
  return monthsBetween(r.from, r.txTo).reverse().map((k) => [k, `${MONTHS_FULL[+k.slice(5, 7) - 1]} ${k.slice(0, 4)}` +
    (!part.has(k) ? "" : k === r.endKey && k > last ? " (lopend)" : " (onvolledig)")]);
}

function renderTx() {
  const f = S.txFilter;
  const r = periodRange();
  const cats = S.data.categories;
  const q = f.q.trim().toLowerCase();
  // alle labels voor het filter, de melding en de chips; de open labels
  // (#174) voor alles waarmee je toekent: vinkjes, bulkbalk en "+ project"
  const labels = S.data.labels || [], open = openLabels(), done = labels.filter((l) => l.archived_at);
  // een labelfilter op een label dat niet meer bestaat, vervalt
  if (f.label && !labels.some((l) => l.id === +f.label)) f.label = "";
  // een labelfilter gaat over alle periodes; het maandfilter geldt dan niet
  if (f.label) f.month = "";
  clampTxMonth(r);
  let list = f.label ? S.data.transactions.filter((t) => (t.labels || []).includes(+f.label))
    : f.month ? S.data.transactions.filter((t) => monthKey(t.date) === f.month)
    : S.data.transactions.filter((t) => monthKey(t.date) >= r.from && monthKey(t.date) <= r.txTo);
  S.sel = S.sel || new Set();
  const fpick = parsePick(f.cat), fmeta = catMeta();
  if (fpick.label) list = list.filter((t) => matchesPick(fpick, t, fmeta));
  if (f.source) list = list.filter((t) => t.source === f.source);
  if (f.flow === "out") list = list.filter((t) => t.amount < 0);
  if (f.flow === "in") list = list.filter((t) => t.amount > 0);
  if (f.fixedOnly) list = list.filter((t) => t.group);
  if (f.flow === "excl") list = list.filter((t) => t.excluded);
  if (q) list = list.filter((t) => (t.counterparty + " " + t.description + " " + (t.cardholder || "")).toLowerCase().includes(q));
  const sum = list.reduce((a, t) => a + t.amount, 0);
  const shown = list.slice(0, f.limit);
  // Berekende regels (aflossing bij de hypotheeksplitsing) bestaan niet als
  // transactie en krijgen geen label; "alles selecteren" slaat ze over.
  // Een selectie bevat alleen transacties die in de tabel staan (#80): wat
  // door een ander filter, een andere periode of de limiet uit beeld raakt,
  // valt uit de selectie, zodat een bulkactie nooit onzichtbare rijen raakt.
  const selectable = shown.filter((t) => !t.synthetic);
  const visible = new Set(selectable.map((t) => t.uid));
  for (const uid of [...S.sel]) if (!visible.has(uid) || !open.length) S.sel.delete(uid);
  S.txList = selectable;
  // het labelblok van een regel die uit beeld is, vervalt (#168)
  if (S.labelMenu && (!open.length || !visible.has(S.labelMenu))) S.labelMenu = null;
  // het gekozen label blijft staan als de lijst opnieuw wordt opgebouwd (#78);
  // is het afgerond of weg, dan het eerste open label (#174)
  if (!open.some((l) => l.id === S.bulkLabel)) S.bulkLabel = open.length ? open[0].id : null;
  const labelOpt = (l) => `<option value="${l.id}" ${+f.label === l.id ? "selected" : ""}>${esc(l.name)}</option>`;
  const shownLabel = labelMap()[+f.label] || {};
  const main = mainCardholder();
  const catOpts = (sel) => groupedOptions(cats, sel);

  $("#tab-tx").innerHTML = `
    <div class="panel">
      <div class="filters">
        <input type="search" id="f-q" placeholder="Zoek op naam of omschrijving" value="${esc(f.q)}">
        <select id="f-month" aria-label="Maand" ${f.label ? 'disabled title="Een projectfilter geldt voor alle periodes"' : ""}><option value="">Alle maanden</option>${f.label ? "" : txMonthOptions(r).map(([k, l]) => `<option value="${k}" ${f.month === k ? "selected" : ""}>${l}</option>`).join("")}</select>
        <select id="f-cat"><option value="">Alle categorieën</option>${groupedOptions(cats, f.cat, { groups: true })}</select>
        <select id="f-source"><option value="">Bank en Amex</option><option value="bank" ${f.source === "bank" ? "selected" : ""}>Bank</option><option value="amex" ${f.source === "amex" ? "selected" : ""}>Amex</option></select>
        <select id="f-flow"><option value="">In en uit</option><option value="out" ${f.flow === "out" ? "selected" : ""}>Alleen uitgaand</option><option value="in" ${f.flow === "in" ? "selected" : ""}>Alleen inkomend</option><option value="excl" ${f.flow === "excl" ? "selected" : ""}>Uitgesloten van gemiddelden</option></select>
        ${labels.length ? `<select id="f-label" aria-label="Project"><option value="">Alle projecten</option>${open.map(labelOpt).join("")}${done.length ? `<optgroup label="Afgerond">${done.map(labelOpt).join("")}</optgroup>` : ""}</select>` : ""}
        <label><input type="checkbox" id="f-fixed" ${f.fixedOnly ? "checked" : ""}> alleen vaste lasten</label>
        <span class="count">${list.length} transacties · saldo ${eur(sum)}</span>
      </div>
      <label class="muted" style="font-size:12.5px;display:flex;gap:6px;align-items:center;margin-bottom:10px">
        <input type="checkbox" id="f-apply" ${S.applyToMerchant ? "checked" : ""}>
        Categoriewijziging geldt voor alle transacties van dezelfde tegenpartij (ook toekomstige)</label>
      ${f.label ? `<div class="notice info">Transacties van project <strong>${esc(shownLabel.name || "")}</strong>${shownLabel.archived_at ? " (afgerond)" : ""}, over alle periodes. <button class="link small" data-clearlabel="1">Filter wissen</button></div>` : ""}
      ${open.length ? `<div class="bulkbar ${S.sel.size ? "active" : ""}">
        <span>${S.sel.size ? `${S.sel.size} geselecteerd` : "Vink transacties aan om een project toe te kennen"}</span>
        <select id="bulk-label" aria-label="Project">${open.map((l) => `<option value="${l.id}" ${l.id === S.bulkLabel ? "selected" : ""}>${esc(l.name)}</option>`).join("")}</select>
        <button data-bulklabel="add" ${S.sel.size ? "" : "disabled"}>Project toekennen</button>
        <button data-bulklabel="remove" ${S.sel.size ? "" : "disabled"}>Project weghalen</button>
        ${S.sel.size ? '<button class="link small" data-clearsel="1">selectie wissen</button>' : ""}
      </div>` : labels.length ? `<p class="muted" style="font-size:12.5px">Tip: alle projecten zijn afgerond. Open er een weer bij <em>Projecten</em>, of maak daar een nieuw project aan.</p>`
        : `<p class="muted" style="font-size:12.5px">Tip: maak bij <em>Projecten</em> een project aan om transacties te groeperen, bijvoorbeeld per reis of verbouwing.</p>`}
      <table>
        <tr>${open.length ? `<th style="width:26px"><input type="checkbox" id="sel-all" title="Alle ${selectable.length} zichtbare transacties selecteren" ${selectable.length && selectable.every((t) => S.sel.has(t.uid)) ? "checked" : ""}></th>` : ""}<th>Datum</th><th>Omschrijving</th><th>Categorie</th><th class="num">Bedrag</th><th></th></tr>
        ${shown.map((t, i) => `<tr>
          ${open.length ? `<td>${t.synthetic ? "" : `<input type="checkbox" class="selbox" data-sel="${esc(t.uid)}" ${S.sel.has(t.uid) ? "checked" : ""}>`}</td>` : ""}
          <td class="num" style="text-align:left">${fmtDate(t.date)}</td>
          <td>${esc(t.counterparty || "(onbekend)")}
            <span class="tag">${t.source === "amex" ? "Amex" + (t.cardholder && t.cardholder !== main ? " · " + esc(t.cardholder) : "") : esc(t.tx_type || "bank")}</span>
            ${t.group ? '<span class="tag fixed">vast</span>' : ""}
            ${t.excluded ? '<span class="tag warn">uitgesloten</span>' : ""}
            ${t.reason.startsWith("vakantie") ? `<span class="tag">${esc(t.reason)}</span>` : ""}
            ${labelChips(t)}${open.length && !t.synthetic ? labelMenuButton(t, i) : ""}
            ${t.synthetic ? '<span class="tag">berekend deel van de termijn</span>' : ""}
            ${t.split_repayment ? `<span class="tag" title="Totale termijn ${eur(t.orig_amount)}">rente e.d.; ${eur(t.split_repayment)} aflossing apart</span>` : ""}
            <div class="desc" title="${esc(t.description)}">${esc(t.description)}${t.foreign_amt ? " · " + esc(t.foreign_amt) : ""}</div>
            ${open.length && !t.synthetic ? labelMenuHtml(t, i, open) : ""}</td>
          <td>${t.synthetic ? `<span class="muted" style="font-size:12.5px">${esc(t.category)}</span>`
            : `<select data-uid="${esc(t.uid)}" title="Bron: ${esc(t.reason)}">${catOpts(t.category)}</select>`}</td>
          <td class="num ${t.amount > 0 ? "pos" : "neg"}">${eur(t.amount)}</td>
          <td class="num actions">${t.synthetic ? "" : t.amount < 0 && t.kind === "expense"
            ? (t.group ? `<button class="link small" data-notfixed="${esc(t.group)}">niet vast</button>`
                       : `<button class="link small" data-markfixed="${esc(t.merchant_key)}" title="Markeer deze tegenpartij als vaste last">vast?</button>`)
            : ""}${t.kind !== "transfer" && !t.excluded_by_category
            ? `<button class="link small" data-exclude="${esc(t.uid)}" data-state="${t.excluded ? 0 : 1}"
                 title="${t.excluded ? "Weer meetellen in overzicht en gemiddelden" : "Eenmalige grote post: niet meetellen in overzicht en gemiddelden"}">${t.excluded ? "meetellen" : "uitsluiten"}</button>`
            : ""}</td>
        </tr>`).join("")}
      </table>
      ${list.length > shown.length ? `<p style="text-align:center"><button data-more="1">Toon meer (${list.length - shown.length} resterend)</button></p>` : ""}
    </div>`;
}

/* ---------- Importeren */

function renderImport() {
  const imps = S.data.imports;
  $("#tab-import").innerHTML = `
    <div class="grid2">
      <div>
        <label class="drop" id="drop">
          <strong>Sleep je exportbestanden hierheen</strong>
          of klik om bestanden te kiezen (CAMT.053 .xml van de bank, .csv van American Express)
          <input type="file" id="file" multiple accept=".xml,.csv" hidden>
        </label>
        <div id="import-result" style="margin-top:14px"></div>
      </div>
      <div class="panel">
        <h2>Exports ophalen</h2>
        <ol class="steps">
          <li><strong>Je bank:</strong> transacties downloaden in het formaat <em>CAMT.053</em> (.xml). Periodes mogen overlappen; dubbele transacties worden automatisch overgeslagen.</li>
          <li><strong>American Express:</strong> Overzichten &amp; Transacties, kies per jaar of per periode en download als <em>CSV</em>.</li>
          <li>Importeer daarna maandelijks de nieuwe periode. De bestanden zelf worden niet bewaard, alleen de transacties.</li>
        </ol>
        <p class="muted" style="font-size:12.5px">De Amex-aflossing op je bankrekening wordt automatisch als <em>Creditcard aflossing</em> uitgesloten, zodat creditcarduitgaven niet dubbel tellen. De ICS-aflossing telt wel mee als uitgave, omdat je de ICS-details niet importeert.</p>
      </div>
    </div>
    <div class="panel">
      <h2>Importgeschiedenis</h2>
      ${imps.length ? `<table><tr><th>Bestand</th><th>Bron</th><th>Periode</th><th class="num">Nieuw</th><th class="num">Dubbel</th><th>Geïmporteerd</th><th></th></tr>
        ${imps.map((i) => `<tr><td class="mono">${esc(i.filename)}</td><td>${i.source === "amex" ? "Amex" : "Bank"}</td>
          <td>${fmtDate(i.date_from)} t/m ${fmtDate(i.date_to)}</td><td class="num">${i.added}</td><td class="num">${i.duplicates}</td>
          <td>${i.imported_at ? esc(i.imported_at.replace("T", " ")) : "onbekend"}</td>
          <td class="num"><button class="link small" data-delimport="${i.id}" title="Verwijdert de transacties die met deze import zijn toegevoegd">verwijderen</button></td></tr>`).join("")}
        </table>` : '<p class="muted">Nog niets geïmporteerd.</p>'}
    </div>`;

  const drop = $("#drop"), input = $("#file");
  ["dragenter", "dragover"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => importFiles(e.dataTransfer.files));
  input.addEventListener("change", () => importFiles(input.files));
}

async function importFiles(files) {
  const out = [], token = S.data && S.data.generation;
  let stop = false;
  for (const f of files) {
    if (stop || (S.data && S.data.generation !== token)) {
      stop = true;
      out.push(`<div class="notice"><strong>${esc(f.name)}</strong>: niet ingelezen, want er is intussen een back-up
        teruggezet. Kijk eerst wat er nu staat en importeer het bestand daarna opnieuw.</div>`);
      continue;
    }
    try {
      const r = await api("/api/import", f, withToken(token, { "X-Filename": encodeURIComponent(f.name) }));
      out.push(`<div class="notice info"><strong>${esc(f.name)}</strong>: ${r.added} nieuw, ${r.duplicates} al aanwezig
        (${r.source === "amex" ? "Amex" : "bank"}, ${fmtDate(r.from)} t/m ${fmtDate(r.to)})</div>`);
    } catch (e) {
      out.push(`<div class="notice"><strong>${esc(f.name)}</strong>: ${esc(e.message)}</div>`);
      stop = (e.data || {}).reason === "restored_meanwhile";
    }
  }
  // mislukt het bijwerken van het overzicht, dan blijven de uitkomsten per
  // bestand toch staan, met de reden eronder
  try {
    await reload();
  } catch (e) {
    out.push(`<div class="notice">Het overzicht kon niet worden bijgewerkt: ${esc(e.message)}</div>`);
  }
  const box = $("#import-result");
  if (box) box.innerHTML = out.join("");
}

/* ---------- Instellingen */

const SETTINGS_TABS = [
  ["accounts", "Rekeningen", settingsAccounts],
  ["vacations", "Vakanties", settingsVacations],
  ["home", "Woongebied", settingsHome],
  ["categories", "Categorieën", settingsCategories],
  ["rules", "Regels", settingsRules],
  ["storage", "Opslag", settingsStorage],
  ["errors", "Foutenlog", () => errorLogHtml(S.errorLog)],
];

function renderSettings() {
  // wat er in het open regelformulier getypt is, blijft bij het opnieuw tekenen staan
  if (S.ruleForm && S.ruleFormShown === S.ruleForm && $("#rule-form")) readRuleForm();
  const tab = SETTINGS_TABS.find((t) => t[0] === S.settingsTab) || SETTINGS_TABS[0];
  S.settingsTab = tab[0];
  $("#tab-settings").innerHTML = `
    <nav class="subtabs" role="tablist" aria-label="Instellingen">
      ${SETTINGS_TABS.map(([key, label]) => `<button role="tab" data-settab="${key}" aria-selected="${key === tab[0]}"
        class="${key === tab[0] ? "active" : ""}">${label}</button>`).join("")}
    </nav>
    ${tab[2]()}`;
}

function settingsAccounts() {
  const st = S.data.settings;
  const suggestions = ownAccountSuggestions();
  const accounts = S.data.accounts || [];
  return `
    <div class="panel">
      <h2>Eigen rekeningen</h2>
      <p class="muted" style="font-size:13px;margin-top:-4px">Overboekingen naar en van deze rekeningen (spaarrekening, gezamenlijke rekening) tellen niet mee als uitgave of inkomsten.</p>
      <label class="muted" style="font-size:12.5px">IBAN's, één per regel</label>
      <textarea id="s-ibans">${esc(st.own_ibans.join("\n"))}</textarea>
      ${suggestions.length ? `<p class="muted" style="font-size:12.5px;margin:8px 0 4px">Grote overboekingen gevonden naar:</p>
        ${suggestions.map((s) => `<div class="row" style="margin-bottom:3px"><span class="mono">${esc(s.iban)}</span>
          <span class="muted" style="font-size:12.5px">${esc(s.name)} · ${eur(s.total, 1)}</span>
          <button class="link small" data-addiban="${esc(s.iban)}">toevoegen</button></div>`).join("")}` : ""}
      <label class="muted" style="font-size:12.5px;display:block;margin-top:12px">Namen van eigen rekeninghouders (optioneel), één per regel</label>
      <textarea id="s-names" style="min-height:60px">${esc(st.own_names.join("\n"))}</textarea>
      <p style="margin-bottom:0"><button class="primary" data-savesettings="1">Opslaan</button></p>
    </div>
    <div class="panel">
      <h2>Rekeningen</h2>
      <p class="muted" style="font-size:13px;margin-top:-4px">Gebruik je een rekening niet meer, sluit hem dan af. Vaste lasten op een afgesloten rekening
        tellen als beëindigd en de rekening geeft geen melding meer dat hij achterloopt. De transacties blijven bewaard.</p>
      ${accounts.length ? `<div class="scroll-x"><table>
        <tr><th>Rekening</th><th class="num">Transacties</th><th>Eerste boeking</th><th>Laatste boeking</th><th>Status</th><th></th></tr>
        ${accounts.map((a, i) => `<tr class="${a.closed ? "inactive" : ""}"><td>${esc(accountLabel(a))}</td><td class="num">${a.count}</td>
          <td>${fmtDate(a.from)}</td><td>${fmtDate(a.to)}</td><td>${a.closed ? "Afgesloten" : "In gebruik"}</td>
          <td class="num"><button class="link small" data-account="${i}" data-state="${a.closed ? "0" : "1"}">${a.closed ? "heropenen" : "afsluiten"}</button></td></tr>`).join("")}
      </table></div>` : '<p class="muted">Nog geen rekeningen. Ze verschijnen hier na de eerste import.</p>'}
    </div>`;
}

function settingsVacations() {
  return `
    <div class="panel">
      <h2>Vakantieperiodes</h2>
      <p class="muted" style="font-size:13px;margin-top:-4px">Pinbetalingen, geldopnames en buitenlandse Amex-betalingen in deze periodes gaan naar
        <em>Uitgaven op vakantie</em>. Vaste lasten, abonnementen en overboekingen blijven ongemoeid. Een keuze bij een transactie en een
        tegenpartij-regel gaan voor. Voor deze dagelijkse uitgaven ter plaatse gaat een vakantie wel voor een
        <button class="link small" data-settab="rules">eigen regel</button>.
        Betalingen in je <button class="link small" data-settab="home">woongebied</button> tellen niet als vakantie.</p>
      ${(S.data.vacations || []).length ? `<div class="scroll-x"><table style="margin-bottom:12px">
        <tr><th>Naam</th><th>Periode</th><th class="num">Verplaatst</th><th></th></tr>
        ${S.data.vacations.map((v) => `<tr><td>${esc(v.name)}</td><td>${esc(fmtDate(v.start))} t/m ${esc(fmtDate(v.end))}</td>
          <td class="num">${v.count}</td><td class="num"><button class="link small" data-delvacation="${v.id}">verwijderen</button></td></tr>`).join("")}
      </table></div>` : ""}
      <div class="row">
        <input type="text" id="v-name" placeholder="Naam, bijv. Zuid-Afrika" style="flex:1;min-width:140px">
        <input type="date" id="v-start" aria-label="Van">
        <input type="date" id="v-end" aria-label="Tot en met">
        <button data-addvacation="1">Toevoegen</button>
      </div>
    </div>`;
}

/* Woongebied: plaatsen waar een betaling binnen een vakantieperiode niet als
   vakantie telt. Zelf toegevoegde plaatsen, aangevuld met wat de app leert. */
function settingsHome() {
  const h = S.data.home || { learn: true, places: [], never_learn: [], seen: [] };
  const months = Object.fromEntries(h.seen.map((p) => [p.name, p.months]));
  const own = new Set(h.places);
  const rows = [
    ...h.places.map((name) => ({ name, own: true })),
    ...h.seen.filter((p) => p.learned && !own.has(p.name)).map((p) => ({ name: p.name, own: false })),
  ].sort((a, b) => a.name.localeCompare(b.name));
  const nMonths = (name) => (months[name] ? `${months[name]} ${months[name] === 1 ? "maand" : "maanden"}` : "–");
  // suggesties: plaatsen uit de eigen transacties die nog niet in het woongebied staan
  const suggest = h.seen.filter((p) => !p.learned && !own.has(p.name) && !h.never_learn.includes(p.name));
  return `
    <div class="panel">
      <h2>Woongebied</h2>
      <p class="muted" style="font-size:13px;margin-top:-4px">Binnen een vakantieperiode gaan pinbetalingen en geldopnames naar
        <em>Uitgaven op vakantie</em>, behalve in de plaatsen hieronder. Zo blijft een boodschap thuis, vlak voor vertrek, een gewone uitgave.</p>
      <label style="display:flex;gap:8px;align-items:flex-start;font-size:13px;margin-bottom:12px">
        <input type="checkbox" id="home-learn" ${h.learn ? "checked" : ""} style="margin-top:3px">
        <span>Plaatsen automatisch bijleren. Een plaats telt als thuis zodra je er buiten je vakanties in minstens 3 verschillende
          maanden hebt betaald. Online betalingen en creditcardbetalingen in het buitenland tellen daarbij niet mee.</span>
      </label>
      ${rows.length ? `<div class="scroll-x"><table style="margin-bottom:12px">
        <tr><th>Plaats</th><th>Herkomst</th><th class="num">Betaald in</th><th></th></tr>
        ${rows.map((r) => `<tr><td>${esc(r.name)}</td><td>${r.own ? "zelf toegevoegd" : "geleerd"}</td><td class="num">${nMonths(r.name)}</td>
          <td class="num">${r.own
            ? `<button class="link small" data-home="remove" data-place="${esc(r.name)}">verwijderen</button>`
            : `<button class="link small" data-home="add" data-place="${esc(r.name)}" title="Blijft thuis, ook als het leren uit staat">vastzetten</button>
               <button class="link small" data-home="never_learn" data-place="${esc(r.name)}" title="Telt niet meer als thuis en wordt niet opnieuw geleerd">nooit leren</button>`}</td></tr>`).join("")}
      </table></div>` : `<p class="muted" style="font-size:13px">Er staan nog geen plaatsen in je woongebied.${h.learn ? " Na een paar maanden aan transacties vult de lijst zich vanzelf." : ""}</p>`}
      <div class="row">
        <input type="text" id="home-name" list="home-suggest" maxlength="40" placeholder="Plaats toevoegen" style="flex:1;min-width:160px" aria-label="Plaats toevoegen">
        <datalist id="home-suggest">${suggest.map((p) => `<option value="${esc(p.name)}" label="${esc(p.name)} (${nMonths(p.name)})"></option>`).join("")}</datalist>
        <button data-home="add" data-fromfield="1">Toevoegen</button>
      </div>
      <p class="muted" style="font-size:12.5px;margin-bottom:0">Kies een plaats uit je eigen transacties of typ een naam. Banken kappen lange namen af
        (<span class="mono">S-HERTOGENBO</span>); een afgekapte naam van minstens 8 tekens wordt herkend.</p>
    </div>
    ${h.never_learn.length ? `<div class="panel">
      <h2>Nooit leren</h2>
      <p class="muted" style="font-size:13px;margin-top:-4px">Deze plaatsen tellen niet als thuis, ook als je er vaak betaalt.</p>
      <div class="scroll-x"><table>
        ${h.never_learn.map((name) => `<tr><td>${esc(name)}</td><td class="num">${nMonths(name)}</td>
          <td class="num"><button class="link small" data-home="allow" data-place="${esc(name)}">weer toestaan</button></td></tr>`).join("")}
      </table></div>
    </div>` : ""}`;
}

function settingsCategories() {
  const cats = S.data.categories;
  const kindLabel = { expense: "uitgave", income: "inkomsten", transfer: "overboeking, telt niet mee" };
  const kindShort = { expense: "uitgave", income: "inkomsten", transfer: "overboeking" };
  const own = cats.filter((c) => c.own);
  const renamed = (S.data.settings.renamed_categories || []);
  const cards = (S.data.sections || []).map((g) => {
    const items = cats.filter((c) => c.section === g.name);
    if (!items.length) return "";
    return `<div class="groupcard">
      <h4><span class="dot" style="background:${g.color}"></span>${esc(g.name)}<span class="tag">${kindShort[g.kind]}</span></h4>
      <ul>${items.map((c) => `<li><span class="dot" style="background:${c.color}"></span>${esc(c.name)}</li>`).join("")}</ul>
    </div>`;
  }).join("");
  return `
    <div class="panel">
      <h2>Indeling</h2>
      <p class="muted" style="font-size:13px;margin:0 0 14px">FinApp gebruikt een vaste indeling in hoofdgroepen. Een uitgave die nergens bij past, komt in <em>Overig</em>, een bijschrijving in <em>Overige inkomsten</em>.
        Mis je een categorie? <a href="https://github.com/RobTolboom/FinApp/issues/new/choose" target="_blank" rel="noopener noreferrer">Vraag hem aan met een issue</a>.</p>
      <div class="groupcards">${cards}</div>
      ${own.length ? `<h3>Eigen categorieën</h3>
      <p class="muted" style="font-size:13px;margin:0 0 8px">Deze categorieën heb je in een eerdere versie zelf toegevoegd. Ze blijven werken en staan onder de hoofdgroep van hun soort.</p>
      <ul class="ownlist">${own.map((c) => `<li>${esc(c.name)} <span class="muted">· ${kindLabel[c.kind]}, onder ${esc(c.section)}</span></li>`).join("")}</ul>` : ""}
      ${renamed.length ? `<p class="muted" style="font-size:13px">Hernoemd bij de overstap naar de hoofdgroepen, omdat er een standaardcategorie met dezelfde naam maar een andere soort bij kwam:
        ${renamed.map(([a, b]) => `<em>${esc(a)}</em> heet nu <em>${esc(b)}</em>`).join("; ")}.</p>` : ""}
      <h3>Herkenningsregels</h3>
      <p class="muted" style="font-size:13px;margin-bottom:0">Hoe FinApp een transactie in een categorie zet, en je eigen regels daarvoor, vind je bij
        <button class="link small" data-settab="rules">Regels</button>.</p>
    </div>`;
}

/* Instellingen › Regels: eigen regels, tegenpartij-regels en uitleg over de
   standaardregels (#50). S.ruleForm is het open formulier (null = dicht),
   S.ruleTest de uitslag van Testen voor dat formulier. */
const RULE_SOURCES = [["", "Bank en Amex"], ["bank", "Alleen bank"], ["amex", "Alleen Amex"]];
const RULE_SIGNS = [["", "Af en bij"], ["out", "Alleen af"], ["in", "Alleen bij"]];
const plural = (n, one, more) => `${n} ${n === 1 ? one : more}`;

function ruleConditions(r) {
  const sources = { bank: "alleen bank", amex: "alleen Amex" };
  const signs = { out: "alleen af", in: "alleen bij" };
  const tag = (known, value, bad) => (known[value] ? `<span class="tag kind">${known[value]}</span>` : `<span class="tag kind warn">${bad}</span>`);
  const tags = [];
  if (r.source) tags.push(tag(sources, r.source, "ongeldige bron"));
  if (r.sign) tags.push(tag(signs, r.sign, "ongeldige richting"));
  return tags.length ? tags.join("") : '<span class="muted">–</span>';
}

// Passen = treffers + geblokkeerd; gewijzigd telt los daarvan alle
// transacties die een andere categorie krijgen dan nu (bij bewerken ook die
// er door een smallere regel uit vallen).
function ruleTestSummary(t, html) {
  const fits = t.hits + t.blocked;
  const b = (x) => (html ? `<strong>${x}</strong>` : x);
  const parts = [b(!fits ? "Geen enkele transactie past bij deze regel."
    : t.blocked ? `${plural(fits, "transactie past", "transacties passen")} bij deze regel; bij ${t.hits} bepaalt hij de categorie.`
    : `${plural(fits, "transactie past", "transacties passen")} bij deze regel, en bij ${fits === 1 ? "die" : "alle"} bepaalt hij de categorie.`)];
  if (t.blocked) parts.push(`Bij ${t.blocked} niet, omdat iets anders voorgaat: een keuze bij de transactie, een tegenpartij-regel,
    een eigen rekening of naam, een vakantie of een eigen regel die hoger staat.`);
  parts.push(t.changed ? `Ten opzichte van nu ${t.changed === 1 ? "krijgt 1 transactie" : `krijgen ${t.changed} transacties`} een andere categorie.`
    : "Geen enkele transactie krijgt een andere categorie dan nu.");
  return parts.join(" ");
}

function ruleTestHtml(t) {
  return `<div class="result" id="rule-result">
      <p>${ruleTestSummary(t, true)}</p>
      ${t.examples.length ? `<div class="scroll-x"><table>
        <tr><th>Datum</th><th>Tegenpartij</th><th class="num">Bedrag</th><th>Nu</th><th>Wordt</th></tr>
        ${t.examples.map((e) => `<tr><td>${fmtDate(e.date)}</td><td>${esc(e.counterparty || "(onbekend)")}</td>
          <td class="num">${eur(e.amount)}</td>
          <td>${esc(e.before)}<span class="tag">${esc(e.before_reason)}</span></td>
          <td>${esc(e.after)}<span class="tag">${esc(e.after_reason)}</span></td></tr>`).join("")}
      </table></div>
      <p class="muted" style="font-size:12.5px;margin:10px 0 0">Testen slaat niets op. Een andere categorie werkt ook door in de vaste lasten,
        de gemiddelden en de hypotheeksplitsing. Er staan hooguit 10 voorbeelden, de nieuwste eerst.</p>` : ""}
    </div>`;
}

function ruleFormHtml(f) {
  // bestaat de regel die je bewerkt niet meer, dan wordt opslaan een nieuwe regel
  if (f.id && !(S.data.own_rules || []).some((r) => r.id === f.id)) { f.id = null; f.gone = true; }
  const allowed = new Set(S.data.rule_categories || []);
  const cats = S.data.categories.filter((c) => allowed.has(c.name));
  S.ruleFormShown = f;
  const opts = (list, sel) => list.map(([v, l]) => `<option value="${v}" ${v === sel ? "selected" : ""}>${l}</option>`).join("");
  return `
    <div class="panel" id="rule-form">
      <h2>${f.id ? "Regel bewerken" : "Regel toevoegen"}</h2>
      ${f.gone ? '<div class="notice">De regel die je bewerkte, bestaat niet meer. Opslaan maakt er een nieuwe regel van.</div>' : ""}
      <div class="ruleform">
        <label>Tegenpartij of omschrijving bevat
          <input type="text" id="rule-pattern" maxlength="400" value="${esc(f.pattern)}" placeholder="bijv. bakkerij">
        </label>
        <label>Categorie
          <select id="rule-cat"><option value="" ${allowed.has(f.category) ? "" : "selected"}>Kies een categorie</option>${groupedOptions(cats, f.category)}</select>
        </label>
        <label>Richting
          <select id="rule-sign">${opts(RULE_SIGNS, f.sign)}</select>
        </label>
        <label>Bron
          <select id="rule-src">${opts(RULE_SOURCES, f.source)}</select>
        </label>
      </div>
      <div class="formbar">
        <button data-ruletest="1">Testen</button>
        <button class="primary" data-rulesave="1">Opslaan</button>
        <button class="link" data-rulecancel="1">Annuleren</button>
      </div>
      ${S.ruleTest ? ruleTestHtml(S.ruleTest) : ""}
    </div>`;
}

function settingsRules() {
  const rules = S.data.own_rules || [];
  const merchants = S.data.merchant_rules || [];
  const last = rules.length - 1;
  const mv = (r, i, to, label, cls, aria, off) => `<button class="${cls}" data-rulemove="${r.id}" data-to="${to}"
    aria-label="${aria || label} regel ${i + 1}" ${aria ? `title="${aria}"` : ""} ${off ? "disabled" : ""}>${label}</button>`;
  return `
    <div class="panel">
      <h2>Eigen regels</h2>
      <p class="muted" style="font-size:13px;margin:-4px 0 12px">Een eigen regel zoekt een tekst in de tegenpartij of de omschrijving.
        Hoofdletters en extra spaties maken niet uit. Eigen regels gaan voor de standaardregels; de bovenste regel die past, wint.</p>
      ${rules.length ? `<div class="scroll-x"><table class="rules">
        <tr><th style="width:34px">#</th><th>Tegenpartij of omschrijving bevat</th><th>Categorie</th><th>Voorwaarden</th><th class="num">Treffers</th><th></th></tr>
        ${rules.map((r, i) => `<tr class="${r.valid ? "" : "invalid"}">
          <td class="muted">${i + 1}</td>
          <td><span class="mono">${esc(r.pattern)}</span></td>
          <td>${esc(r.category)}${r.valid ? "" : `<span class="tag warn">${esc(r.error === "Onbekende categorie" ? "bestaat niet meer" : r.error)}</span>`}</td>
          <td>${ruleConditions(r)}</td>
          <td class="num ${r.hits ? "" : "muted"}">${r.valid ? r.hits : "–"}</td>
          <td class="actions">${mv(r, i, "up", "↑", "icon", "Omhoog", i === 0)}${mv(r, i, "down", "↓", "icon", "Omlaag", i === last)}${mv(r, i, "first", "eerste", "link small", "", i === 0)}${mv(r, i, "last", "laatste", "link small", "", i === last)}<button class="link small" data-ruleedit="${r.id}" aria-label="bewerken regel ${i + 1}">bewerken</button><button class="link small" data-ruledel="${r.id}" aria-label="verwijderen regel ${i + 1}">verwijderen</button></td>
        </tr>`).join("")}
      </table></div>
      ${rules.some((r) => !r.valid) ? '<p class="muted" style="font-size:12.5px;margin:10px 0 0">Een gemarkeerde regel doet niets. Pas hem aan of verwijder hem.</p>' : ""}
      <p class="muted" style="font-size:12.5px;margin:6px 0 0"><em>Treffers</em> zijn de transacties waarvoor de regel nu de categorie bepaalt.</p>`
      : '<p class="muted" style="font-size:13px;margin:0">Je hebt nog geen eigen regels.</p>'}
      ${S.ruleForm ? "" : '<div class="formbar"><button data-ruleadd="1">Regel toevoegen</button></div>'}
    </div>
    ${S.ruleForm ? ruleFormHtml(S.ruleForm) : ""}
    <div class="panel">
      <h2>Tegenpartij-regels</h2>
      <p class="muted" style="font-size:13px;margin:-4px 0 12px">Deze ontstaan als je bij een transactie kiest voor <em>alle transacties van dezelfde tegenpartij</em>.
        Ze gelden voor precies die tegenpartij en gaan voor eigen regels. Verwijderen laat keuzes per transactie staan.
        <em>Treffers</em> zijn de transacties waarvoor de regel nu de categorie bepaalt.</p>
      ${merchants.length ? `<div class="scroll-x"><table>
        <tr><th>Tegenpartij</th><th>Categorie</th><th class="num">Treffers</th><th></th></tr>
        ${merchants.map((m, i) => `<tr><td>${m.name ? esc(m.name) + (m.hits ? "" : '<span class="tag">bepaalt nu geen categorie</span>')
            : '<span class="muted"><em>Tegenpartij zonder transacties</em></span>'}</td>
          <td>${esc(m.category)}</td><td class="num ${m.hits ? "" : "muted"}">${m.hits}</td>
          <td class="actions"><button class="link small" data-merchantdel="${i}" aria-label="verwijderen tegenpartij-regel ${m.name ? esc(m.name) : "zonder transacties"}">verwijderen</button></td></tr>`).join("")}
      </table></div>` : '<p class="muted" style="font-size:13px;margin:0">Er zijn geen tegenpartij-regels.</p>'}
    </div>
    <div class="panel">
      <h2>Standaardregels</h2>
      <p class="muted" style="font-size:13px;margin:-4px 0 12px">FinApp herkent landelijke winkels, banken en instanties met vaste regels in
        <span class="mono">rules.py</span>. Die zijn niet aan te passen. Wil je het anders, maak dan een eigen regel; die gaat voor.
        Mis je een algemene regel? <a href="https://github.com/RobTolboom/FinApp/issues/new/choose" target="_blank" rel="noopener noreferrer">Vraag hem aan met een issue</a>.</p>
      <h3>Zo kiest FinApp een categorie</h3>
      <ol class="order">
        <li>Je keuze bij één transactie</li>
        <li>Een tegenpartij-regel</li>
        <li>Een overboeking naar of van een eigen rekening of een eigen rekeninghouder</li>
        <li>Een vakantie: betalingen ter plaatse buiten je woongebied, zoals uit eten, boodschappen of vervoer, gaan naar <em>Uitgaven op vakantie</em></li>
        <li>Een eigen regel, van boven naar beneden</li>
        <li>Een standaardregel</li>
        <li>Anders <em>Overig</em>, <em>Overige inkomsten</em> of, bij een overboeking aan een persoon, <em>Betalingen aan personen</em></li>
      </ol>
    </div>`;
}

// De velden van het open regelformulier, zoals de server ze verwacht.
// Met check: zonder categorie een melding en de focus op de keuzelijst.
function readRuleForm(check) {
  const f = S.ruleForm;
  f.pattern = $("#rule-pattern").value;
  f.category = $("#rule-cat").value;
  f.sign = $("#rule-sign").value;
  f.source = $("#rule-src").value;
  if (check && !f.category) { $("#rule-cat").focus(); throw new Error("Kies een categorie"); }
  return { pattern: f.pattern, category: f.category, sign: f.sign, source: f.source };
}

// Opslaan, verplaatsen en verwijderen van regels (zie de klik-handler).
async function ruleChange(b) {
  // na opslaan of verwijderen: Regel toevoegen, of het open formulier
  const focusAdd = () => { const el = $("[data-ruleadd]") || $("#rule-pattern"); if (el) el.focus(); };
  if (b.dataset.rulesave) {
    const f = S.ruleForm, rule = readRuleForm(true);
    // tijdens het opslaan valt er niets te wijzigen, zodat er geen invoer verloren gaat
    const ctl = [...document.querySelectorAll("#rule-form input, #rule-form select, #rule-form button")];
    ctl.forEach((el) => { el.disabled = true; });
    try {
      if (f.id) await api("/api/rules", { action: "update", id: f.id, rule });
      else await api("/api/rules", { action: "add", rule });
    } catch (err) {
      ctl.forEach((el) => { el.disabled = false; });
      throw err;
    }
    if (S.ruleForm === f) S.ruleForm = null;   // een intussen geopend ander formulier blijft open
    toast("Regel opgeslagen"); await reload();
    focusAdd();
  } else if (b.dataset.rulemove) {
    const id = +b.dataset.rulemove, to = b.dataset.to;
    await api("/api/rules", { action: "move", id, to });
    await reload();
    // de focus blijft bij dezelfde knop, of bij bewerken als die knop nu uit staat
    const same = $(`[data-rulemove="${id}"][data-to="${to}"]`);
    const target = same && !same.disabled ? same : $(`[data-ruleedit="${id}"]`);
    if (target) target.focus();
  } else if (b.dataset.ruledel) {
    if (!confirm("Deze regel verwijderen? Transacties krijgen dan weer hun categorie zonder deze regel.")) return;
    const id = +b.dataset.ruledel;
    await api("/api/rules", { action: "delete", id });
    if (S.ruleForm && S.ruleForm.id === id) S.ruleForm = null;
    toast("Regel verwijderd"); await reload();
    focusAdd();
  } else if (b.dataset.merchantdel) {
    const m = (S.data.merchant_rules || [])[+b.dataset.merchantdel];
    if (!m || !confirm("Deze tegenpartij-regel verwijderen? Keuzes bij losse transacties blijven staan.")) return;
    await api("/api/rules", { action: "delete_merchant", key: m.key });
    toast("Tegenpartij-regel verwijderd"); await reload();
    focusAdd();
  }
}

function openRuleForm(f) {
  S.ruleForm = f; S.ruleTest = null; S.ruleTestSeq = (S.ruleTestSeq || 0) + 1;
  renderSettings();
  const el = $("#rule-pattern");
  if (el) { el.focus(); $("#rule-form").scrollIntoView({ block: "nearest" }); }
}

// Hoe de app bereikbaar is; S.data.network komt van de server (/api/data).
function networkText() {
  const n = S.data.network;
  // zonder gegevens van de server geen bewering over wie erbij kan
  if (!n) return "De app verstuurt niets naar internet.";
  if (!n.lan) return "De app verstuurt niets naar internet en is alleen op deze computer bereikbaar.";
  if (n.login) return "De app verstuurt niets naar internet. Ze is bereikbaar vanaf je thuisnetwerk en vraagt een wachtwoord.";
  return "De app verstuurt niets naar internet, maar is zonder wachtwoord bereikbaar vanaf je thuisnetwerk: iedereen op je netwerk kan bij je gegevens.";
}

// Versie, of bij een image dat geen release is: "Ontwikkelversie (abc1234)"
// met een link naar die commit (de app haalt zelf niets op).
function versionHtml() {
  const b = S.data.build || {};
  if (!b.dev) return `Versie <strong>${esc(S.data.version)}</strong>`;
  if (!b.commit) return "<strong>Ontwikkelversie</strong>";
  return `<strong>Ontwikkelversie</strong> (<a class="mono" href="https://github.com/RobTolboom/FinApp/commit/${esc(b.commit)}" target="_blank" rel="noopener noreferrer">${esc(b.commit.slice(0, 7))}</a>)`;
}

// Wat er veranderd is: bij een release de pagina Releases, bij een
// ontwikkelversie de geschiedenis tot die commit (of van main).
function changesLink() {
  const b = S.data.build || {};
  const repo = "https://github.com/RobTolboom/FinApp";
  let href = `${repo}/releases`, text = "Wat is er veranderd?";
  if (b.dev) {
    href = b.commit ? `${repo}/commits/${b.commit}` : `${repo}/commits/main`;
    text = b.commit ? "Wijzigingen tot deze versie" : "Wijzigingen op main";
  }
  return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${text}</a>`;
}

function settingsStorage() {
  const dev = (S.data.build || {}).dev;
  return `
    <div class="panel">
      <h2>Opslag</h2>
      <p class="muted" style="font-size:13px;margin-bottom:0">Database: <span class="mono">${esc(S.data.db_path)}</span><br>
        Maak af en toe een back-up, hieronder. ${esc(networkText())}</p>
      <p class="muted" style="font-size:13px;margin-bottom:0">${versionHtml()}
        · codehash <span class="mono" title="${esc(S.data.code_hash)}">${esc(S.data.code_hash.length === 64 ? S.data.code_hash.slice(0, 12) + "…" : S.data.code_hash)}</span>
        · ${changesLink()}<br>
        ${dev ? "Alleen om te testen, met een kopie van je database: een ontwikkelversie kan onaf zijn en hoort bij geen release."
              : "Vergelijk de codehash met die bij de release op GitHub om na te gaan of hier precies die code draait."}
        De hash hoort bij de code waarmee FinApp is gestart; herstart FinApp na bijwerken.</p>
    </div>
    ${backupPanelHtml({ busy: S.backupBusy, error: S.backupError, restore: S.restore })}`;
}

/* ---------- Back-up (#17). Zuivere functies, zodat ze zonder fetch te testen zijn. */

function backupPanelHtml(state) {
  const st = state || {};
  return `
    <div class="panel" id="backup-panel">
      <h2>Back-up</h2>
      <p class="muted" style="font-size:13px;margin-top:-4px">Een back-up is een kopie van al je gegevens in FinApp:
        transacties, categorieën en regels, projecten, vakanties, vermogen, hypotheek en instellingen.
        Bewaar hem op een veilige plek.</p>
      <div class="notice">Het bestand bevat al je financiële gegevens, met rekeningnummers en namen van tegenpartijen.
        Deel het niet en bewaar het niet onversleuteld in de cloud.</div>
      <button class="primary" data-backup="download"${st.busy ? " disabled" : ""}>${st.busy ? "Back-up maken…" : "Back-up downloaden"}</button>
      ${st.error ? `<div class="notice" role="alert" style="margin:14px 0 0">${esc(st.error)}</div>` : ""}
      ${restorePanelHtml(st.restore)}
    </div>`;
}

/* Terugzetten (#17, deel 2). r: { busy: "check" | "confirm", summary, error, done, reloading, reloadFailed }. */
function restorePanelHtml(r) {
  r = r || {};
  return `
      <h3>Back-up terugzetten</h3>
      ${r.done ? restoreDoneHtml(r.done, r.reloadFailed) : ""}
      ${r.error ? `<div class="notice" role="alert">${esc(r.error)}</div>` : ""}
      <p class="muted" style="font-size:13px;margin-top:0">Vervangt alle gegevens in FinApp door die uit een eerder
        gedownloade back-up. Vlak daarvoor bewaart de app zelf een kopie van de huidige gegevens naast de database.
        Je wachtwoord en de manier waarop de app bereikbaar is, veranderen niet.</p>
      ${r.summary ? restoreSummaryHtml(r.summary, r.busy === "confirm", r.hold) : `
      <input type="file" id="restore-file" accept=".db,.sqlite,.sqlite3" hidden>
      <button data-backup="choose"${r.busy ? " disabled" : ""}>${r.busy ? "Bestand controleren…" : "Bestand kiezen…"}</button>`}`;
}

const fmtMB = (n) => `${NUM1.format(n / 1e6)} MB`;
// imported_at controleert de server niet als datum: dan "onbekend"
const fmtLong = (iso) => {
  const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(typeof iso === "string" ? iso : "");
  return m && MONTHS_FULL[+m[2] - 1] ? `${+m[3]} ${MONTHS_FULL[+m[2] - 1]} ${m[1]}` : "onbekend";
};

// s: het antwoord van /api/restore/check, met changed na restore_changed;
// hold: Terugzetten even uit, na een bijgewerkte samenvatting
function restoreSummaryHtml(s, busy, hold) {
  const n = (x) => new Intl.NumberFormat("nl-NL").format(x), d = new Date(s.until || 0);
  const until = `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;
  const period = (x) => (x.transactions ? `${fmtLong(x.from)} – ${fmtLong(x.to)}` : "–");
  const imports = (x) => (x.imports && x.last_import ? `${n(x.imports)}, laatste op ${fmtLong(x.last_import)}` : n(x.imports));
  const version = (x, live) => (live || x.version === s.latest ? String(x.version)
    : `${x.version}, wordt bij terugzetten omgezet naar versie ${s.latest}`);
  const rows = [
    ["Bestandsnaam", `${s.filename} (${fmtMB(s.size)})`, ""],
    ["Transacties", n(s.file.transactions), n(s.live.transactions)],
    ["Periode", period(s.file), period(s.live)],
    ["Imports", imports(s.file), imports(s.live)],
    ["Eigen regels", n(s.file.own_rules), n(s.live.own_rules)],
    ["Databaseversie", version(s.file), version(s.live, true)],
  ];
  return `
      <div class="restore-box">
        <h3>Dit bestand terugzetten?</h3>
        ${s.changed ? `<div class="notice" role="alert">De gegevens in FinApp zijn intussen veranderd. Kijk de
          samenvatting opnieuw na en bevestig nog een keer.</div>` : ""}
        <table class="compact">
          <tr><th></th><th>In het bestand</th><th>Nu in FinApp</th></tr>
          ${rows.map(([k, a, b]) => `<tr><td class="muted">${k}</td><td>${esc(a)}</td><td>${esc(b)}</td></tr>`).join("")}
        </table>
        <div class="notice" style="margin:14px 0 8px">Alle gegevens die nu in FinApp staan, worden vervangen. Wat je na
          het maken van deze back-up hebt ingevoerd of geïmporteerd, staat daarna alleen nog in de kopie die de app vlak
          voor het terugzetten maakt.</div>
        <p class="muted" style="font-size:13px">Eigen rekeningen, het woongebied en de andere instellingen in de app
          komen uit de back-up. Deze controle is geldig tot ${until}.</p>
        <div class="row">
          <button class="danger" data-backup="restore"${busy || hold ? " disabled" : ""}>${busy ? "Terugzetten…" : "Terugzetten"}</button>
          <button data-backup="cancel"${busy ? " disabled" : ""}>Annuleren</button>
        </div>
      </div>`;
}

function restoreDoneHtml(d, reloadFailed) {
  return `<div class="notice info" role="status"><strong>Back-up teruggezet.</strong> ${reloadFailed
    ? `Ververs de pagina om de teruggezette gegevens te zien (${esc(d.filename)}).`
    : `FinApp toont nu de gegevens uit ${esc(d.filename)}.`} De gegevens van daarvoor staan in
    <span class="mono">${esc(d.backup_path)}</span> (${fmtMB(d.backup_size)}); de app gooit die kopie niet weg.
    Heb je FinApp nog in een ander venster of op een ander apparaat open, ververs dat dan.
    ${d.migrated_from != null ? `De back-up is omgezet naar databaseversie ${esc(d.latest)}.` : ""}</div>`;
}

// De bestandsnaam uit Content-Disposition (filename="…"); anders
// finapp-backup-JJJJ-MM-DD-UUMM.db met de tijd van deze computer.
function backupFileName(header, now) {
  const m = /filename="([^"\\/]+)"/.exec(header || "");
  if (m) return m[1];
  const d = now || new Date(), p = (n) => String(n).padStart(2, "0");
  return `finapp-backup-${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}.db`;
}

async function downloadBackup() {
  if (S.backupBusy) return;
  S.backupBusy = true; S.backupError = null;
  renderStorageIfOpen();
  try {
    const r = await fetch("/api/backup", { headers: { "X-FinApp": "1" } });
    if (!r.ok) throw apiError(r.status, await r.json().catch(() => ({})));
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = backupFileName(r.headers.get("Content-Disposition"), new Date());
    document.body.appendChild(a);
    a.click();
    a.remove();
    // pas later vrijgeven: de browser moet het bestand nog wegschrijven
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    toast("Download gestart");
  } catch (err) {
    S.backupError = err.message || "De back-up kon niet worden gemaakt.";
  } finally {
    S.backupBusy = false;
    renderStorageIfOpen();
  }
}

const RESTORE_UNKNOWN = "Of het terugzetten gelukt is, is onbekend: het antwoord van de server kwam niet (goed) aan. "
  + "Controleer wat er nu in FinApp staat voordat je opnieuw terugzet.";

// tot wanneer de klaarstaande controle geldt, in de klok van deze computer (expires_in van de server)
const withUntil = (s, extra) => Object.assign({}, s, extra, { until: Date.now() + (s.expires_in || 0) * 1000 });

// De melding van de server; die zegt al of er iets veranderd is en waar de kopie staat.
function restoreErrorText(err) {
  return (err && err.message) || "Het terugzetten is mislukt.";
}

function setRestore(r) {
  S.restore = r;
  renderStorageIfOpen();
}

async function checkRestoreFile(file) {
  if (!file || (S.restore && S.restore.busy)) return;
  setRestore({ busy: "check" });
  try {
    setRestore({ summary: withUntil(await api("/api/restore/check", file, { "X-Filename": encodeURIComponent(file.name) })) });
  } catch (err) {
    setRestore({ error: restoreErrorText(err) });
  }
}

async function confirmRestore() {
  const sum = S.restore && S.restore.summary;
  if (!sum || S.restore.busy || S.restore.hold) return;
  setRestore({ summary: sum, busy: "confirm" });
  let res, err;
  try {
    res = await api("/api/restore", { action: "confirm", token: sum.token });
  } catch (e) {
    err = e;
  }
  const reason = err && (err.data || {}).reason;
  if (reason === "restore_changed") {
    // een tweede klik bevestigt niet meteen de bijgewerkte samenvatting
    const next = withUntil(err.data, { changed: true });
    setRestore({ summary: next, hold: true });
    setTimeout(() => { if (S.restore && S.restore.summary === next) setRestore({ summary: next }); }, 1000);
    return;
  }
  const text = (v) => typeof v === "string" && v !== "";
  const valid = res && res.ok === true && text(res.filename) && text(res.backup_path)
    && Number.isFinite(res.backup_size) && res.backup_size > 0;
  if (err || !valid) {
    // geen, een onleesbaar of een onvolledig antwoord: de uitkomst is onbekend
    const unknown = !err || !err.status || typeof (err.data || {}).error !== "string";
    const msg = unknown ? RESTORE_UNKNOWN : restoreErrorText(err);
    setRestore({ error: msg });
    // misschien wel vervangen: dan hoort deze pagina de gegevens van nu te tonen
    if ((unknown || reason === "restore_replaced_check_failed" || reason === "restore_uncertain")
        && !(await reload().catch(() => false))) {
      setRestore({ error: msg + (reason === "restore_replaced_check_failed"
        ? " Ververs de pagina om de teruggezette gegevens te zien." : " Ververs de pagina om te zien welke gegevens er nu staan.") });
    }
    return;
  }
  // de pagina die terugzette, laadt zelf alles opnieuw, met het nieuwe generatietoken
  // het antwoord blijft hier bewaard: een ander tabblad wist de melding pas na een gelukte reload
  const done = Object.assign({ latest: sum.latest }, res), mine = { done, reloading: true };
  S.restore = mine;
  toast("Back-up teruggezet");
  let ok = false;
  try { ok = await reload(); } catch (err) { /* hieronder gemeld */ }
  if (S.restore === mine) setRestore(ok ? { done } : { done, reloadFailed: true });
}

// de pagina niet zonder waarschuwing sluiten terwijl een bevestiging loopt
function restoreUnloadGuard(e) {
  if (!S.restore || S.restore.busy !== "confirm") return;
  e.preventDefault();
  e.returnValue = "";
}
if (typeof window !== "undefined") window.addEventListener("beforeunload", restoreUnloadGuard);

function cancelRestore() {
  const sum = S.restore && S.restore.summary;
  if (!sum || S.restore.busy) return;
  setRestore({});
  api("/api/restore", { action: "cancel", token: sum.token }).catch(() => {});   // het bestand verloopt anders vanzelf
}

function renderStorageIfOpen() {
  if (S.tab === "settings" && S.settingsTab === "storage") renderSettings();
}

/* ---------- Foutenlog (#65). errorLogHtml maakt alleen HTML, zonder S.data:
   het paneel staat ook onder een mislukte start. */

// "2026-12-24T13:05:09Z" in de tijd van deze computer: "24 dec 2026 14:05:09"
function fmtStamp(iso) {
  const d = new Date(iso);
  if (isNaN(d)) return iso || "";
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function errorLogHtml(state) {
  const st = state || { loading: true };
  const list = st.errors || [];
  let body;
  if (st.error) body = `<div class="notice" role="alert">${esc(st.error)}</div>`;
  else if (!st.errors) body = '<p class="muted">Foutenlog laden…</p>';
  else if (!list.length) body = `<div class="empty errlog-empty"><strong>Geen fouten vastgelegd</strong>
      Gaat er op de server iets onverwachts mis, dan zie je het hier, met tijdstip en foutcode.</div>`;
  else body = `<p class="muted errlog-count">${list.length} ${list.length === 1 ? "fout" : "fouten"} vastgelegd</p>
      <div class="scroll-x"><table class="errlog">
        <tr><th>Tijdstip</th><th>Foutcode</th><th>Verzoek</th><th>Fout</th></tr>
        ${list.map((e) => `<tr>
          <td class="muted when">${esc(fmtStamp(e.at))}</td>
          <td class="mono">${esc(e.code)}</td>
          <td class="mono">${esc([e.method, e.route].filter(Boolean).join(" "))}</td>
          <td><strong>${esc(e.error_type)}</strong>${e.message ? ": " + esc(e.message) : ""}
            <details><summary class="muted">Details</summary><pre class="mono">${esc(`Versie ${e.version}\n${e.traceback}`)}</pre></details></td>
        </tr>`).join("")}
      </table></div>`;
  return `
    <div class="panel" id="errlog-panel">
      <div class="row spread">
        <h2 style="margin:0">Foutenlog</h2>
        <div class="row"><button data-errlog="refresh"${st.loading ? " disabled" : ""}>Vernieuwen</button>${list.length
          ? `<button data-errlog="clear"${st.loading || !st.generation ? " disabled" : ""}>Wissen</button>` : ""}</div>
      </div>
      <p class="muted" style="font-size:13px;margin-top:8px">Onverwachte fouten op de server, nieuwste eerst. FinApp
        bewaart de laatste ${esc(st.max || 200)}. Wat je invult of importeert en je wachtwoord staan hier nooit in.
        In Docker staan de fouten, zonder melding, ook in <span class="mono">docker logs</span>.</p>
      ${body}
    </div>`;
}

// Een ouder antwoord (na Vernieuwen, Wissen of een ander subtabblad) wordt
// niet meer getoond: het volgnummer is dan verder.
async function loadErrorLog() {
  const seq = (S.errorLogSeq = (S.errorLogSeq || 0) + 1);
  S.errorLog = Object.assign({}, S.errorLog, { loading: true });
  renderErrorLog();
  let next;
  try {
    next = await api("/api/errors");
  } catch (err) {
    next = { error: err.message };
  }
  if (seq !== S.errorLogSeq) return;
  S.errorLog = next;
  renderErrorLog();
}

// Met het token van het getoonde log (#17), ook als /api/data mislukte;
// zonder token wist de knop niets.
async function clearErrorLog() {
  const token = (S.errorLog && S.errorLog.generation) || (S.data && S.data.generation);
  if (!token || !confirm("Alle fouten uit het foutenlog wissen?")) return;
  S.errorLogSeq = (S.errorLogSeq || 0) + 1;     // een lopende Vernieuwen is nu oud
  try {
    await api("/api/errors", { action: "clear" }, { "X-FinApp-Generation": token });
    toast("Foutenlog gewist");
  } finally {
    await loadErrorLog();
  }
}

function renderErrorLog() {
  if (S.bootError) renderBoot();
  else if (S.tab === "settings" && S.settingsTab === "errors") renderSettings();
}

/* ---------- Mislukte start (#65): de melding, Opnieuw proberen en het
   foutenlog. Tot de eerste gegevens er zijn, staat de navigatie uit. */

function bootErrorHtml(err, busy) {
  const msg = err.code ? `Er ging iets mis op de server (foutcode ${err.code}). Kijk voor meer informatie in het foutenlog hieronder.`
    : err.message;
  return `<div class="panel empty"><strong>Kan de gegevens niet laden</strong>${esc(msg)}
      <div style="margin-top:12px"><button data-boot="retry"${busy ? " disabled" : ""}>Opnieuw proberen</button></div></div>
    ${errorLogHtml(S.errorLog)}`;
}

function renderBoot() {
  const box = $("#boot-error");
  box.hidden = !S.bootError;
  box.innerHTML = S.bootError ? bootErrorHtml(S.bootError, S.booting) : "";
}

async function boot() {
  if (S.booting) return;
  S.booting = true;
  if (S.bootError) renderBoot();
  try {
    // #boot-error verdwijnt pas als de gegevens in beeld staan
    if (await reload()) S.bootError = null;
  } catch (err) {
    S.bootError = err;
  }
  S.booting = false;
  renderBoot();
  if (S.bootError) await loadErrorLog();
}

function ownAccountSuggestions() {
  const own = new Set(S.data.settings.own_ibans);
  const skip = new Set(S.data.transactions
    .filter((t) => t.counterparty_iban && (t.category === "Salaris" || t.kind === "transfer"))
    .map((t) => t.counterparty_iban));
  const agg = {};
  for (const t of S.data.transactions) {
    const ib = t.counterparty_iban;
    if (t.source !== "bank" || !ib || own.has(ib) || skip.has(ib)) continue;
    // een terugboeking (#153) is dezelfde overboeking nog eens, andersom: niet dubbel tellen
    if (t.tx_type !== "overboeking" || t.reversal || Math.abs(t.amount) < 100000) continue;
    const a = (agg[ib] = agg[ib] || { iban: ib, name: t.counterparty, total: 0 });
    a.total += Math.abs(t.amount);
  }
  return Object.values(agg).sort((a, b) => b.total - a.total).slice(0, 5);
}

/* ------------------------------------------------------------ events */

document.addEventListener("click", async (e) => {
  // een klik buiten het labelblok en zijn knop sluit het (#168), ook op een
  // plek zonder knop; pas na de klik, zodat er niets onder de muis verschuift
  if (S.labelMenu && !e.target.closest(".labelmenu, [data-labelmenu]")) closeLabelMenu(false);
  const b = e.target.closest("button, .catrow, .catlink, .tag.label, g.hover");
  if (!b) return;
  try {
    if (b.dataset.tab) {
      S.tab = b.dataset.tab; render();
      if (S.tab === "settings" && S.settingsTab === "errors") await loadErrorLog();
    }
    else if (b.dataset.goto) { S.tab = b.dataset.goto; if (b.dataset.settab) S.settingsTab = b.dataset.settab; render(); }
    else if (b.dataset.settab) {
      S.settingsTab = b.dataset.settab; S.backupError = null;
      // na succes staat de melding tot een ander tabblad; een fout of onzekere uitkomst blijft staan
      if (S.restore && S.restore.done && !S.restore.reloading && !S.restore.reloadFailed) S.restore = null;
      S.errorLogSeq = (S.errorLogSeq || 0) + 1;        // een lopend antwoord hoort bij het vorige subtabblad
      renderSettings();
      if (S.settingsTab === "errors") await loadErrorLog();
    }
    else if (b.dataset.errlog === "refresh") await loadErrorLog();
    else if (b.dataset.errlog === "clear") await clearErrorLog();
    else if (b.dataset.boot) await boot();
    else if (b.dataset.backup === "download") await downloadBackup();
    else if (b.dataset.backup === "choose") { const f = $("#restore-file"); f.value = ""; f.click(); }
    else if (b.dataset.backup === "restore") await confirmRestore();
    else if (b.dataset.backup === "cancel") cancelRestore();
    else if (b.dataset.ruleadd) openRuleForm({ id: null, pattern: "", category: "", sign: "", source: "" });
    else if (b.dataset.ruleedit) {
      const r = (S.data.own_rules || []).find((x) => x.id === +b.dataset.ruleedit);
      if (r) openRuleForm({ id: r.id, pattern: r.pattern, category: r.category, sign: r.sign, source: r.source });
    }
    else if (b.dataset.rulecancel) {
      S.ruleForm = null; S.ruleTest = null; S.ruleTestSeq = (S.ruleTestSeq || 0) + 1; renderSettings();
      const add = $("[data-ruleadd]"); if (add) add.focus();
    }
    else if (b.dataset.ruletest) {
      const f = S.ruleForm, rule = readRuleForm(true);
      const seq = (S.ruleTestSeq = (S.ruleTestSeq || 0) + 1);
      const t = await api("/api/rules", f.id ? { action: "test", id: f.id, rule } : { action: "test", rule });
      // intussen getypt, opnieuw getest, gesloten of herladen: deze uitslag is oud
      if (S.ruleForm !== f || S.ruleTestSeq !== seq) return;
      const wasOnButton = document.activeElement === b;
      S.ruleTest = t; renderSettings();
      toast(ruleTestSummary(t, false));   // de melding wordt voorgelezen (role=status)
      const res = $("#rule-result"); if (res) res.scrollIntoView({ block: "nearest" });
      if (wasOnButton) { const again = $("[data-ruletest]"); if (again) again.focus(); }
    }
    else if (b.dataset.rulesave || b.dataset.rulemove || b.dataset.ruledel || b.dataset.merchantdel) {
      // één wijziging tegelijk: een dubbele klik maakt geen dubbele regel
      if (S.ruleBusy) return;
      S.ruleBusy = true;
      try { await ruleChange(b); } finally { S.ruleBusy = false; }
    }
    else if (b.dataset.section) {
      const open = S.openSections || (S.openSections = new Set());
      if (open.has(b.dataset.section)) open.delete(b.dataset.section); else open.add(b.dataset.section);
      renderOverview();
      const again = [...document.querySelectorAll("#tab-overview [data-section]")].find((x) => x.dataset.section === b.dataset.section);
      if (again) again.focus();
    }
    else if (b.dataset.horizon) {
      S.trendHorizon = b.dataset.horizon; render();
      const again = document.querySelector(`#tabctl [data-horizon="${b.dataset.horizon}"]`);
      if (again && again.focus) again.focus();
    }
    else if (b.dataset.trendgroup) {
      const g = b.dataset.trendgroup;
      S.trendGroup = S.trendGroup === g ? "" : g; renderTrends();
      const again = [...document.querySelectorAll("#tab-trends [data-trendgroup]")].find((x) => x.dataset.trendgroup === g);
      if (again && again.focus) again.focus();
    }
    else if (b.dataset.yeargroup) {
      const open = S.openYearGroups || (S.openYearGroups = new Set()), g = b.dataset.yeargroup;
      if (open.has(g)) open.delete(g); else open.add(g);
      renderYear();
      const again = [...document.querySelectorAll("#tab-year [data-yeargroup]")].find((x) => x.dataset.yeargroup === g);
      if (again) again.focus();
    }
    else if (b.dataset.cat) showTx({ cat: b.dataset.cat, period: b.dataset.period });
    else if (b.dataset.more) { S.txFilter.limit += 500; renderTx(); }
    else if (b.dataset.notfixed) { await api("/api/recurring", { key: b.dataset.notfixed, state: "no" }); toast("Gemarkeerd als geen vaste last"); await reload(); }
    else if (b.dataset.markfixed) { await api("/api/recurring", { key: b.dataset.markfixed, state: "yes" }); toast("Gemarkeerd als vaste last"); await reload(); }
    else if (b.dataset.restore) { await api("/api/recurring", { key: b.dataset.restore, state: "auto" }); toast("Teruggezet"); await reload(); }
    else if (b.dataset.toggleinactive) { S.showInactive = !S.showInactive; renderFixed(); }
    else if (b.dataset.export) exportFixedCsv();
    else if (b.dataset.delimport) {
      if (!confirm("De transacties uit deze import verwijderen?")) return;
      const r = await api("/api/delete_import", { id: +b.dataset.delimport });
      toast(`${r.deleted} transacties verwijderd`); await reload();
    }
    else if (b.dataset.addiban) {
      const ta = $("#s-ibans");
      ta.value = (ta.value.trim() + "\n" + b.dataset.addiban).trim();
    }
    else if (b.dataset.savesettings) {
      await api("/api/settings", { own_ibans: $("#s-ibans").value.split("\n"), own_names: $("#s-names").value.split("\n") });
      toast("Instellingen opgeslagen"); await reload();
    }
    else if (b.dataset.account) {
      const a = S.data.accounts[+b.dataset.account], closed = b.dataset.state === "1";
      await api("/api/account", { source: a.source, account: a.account, closed });
      toast(closed ? "Rekening afgesloten" : "Rekening heropend"); await reload();
    }
    else if (b.dataset.exclude) {
      await api("/api/exclude", { uid: b.dataset.exclude, exclude: b.dataset.state === "1" });
      toast(b.dataset.state === "1" ? "Uitgesloten van overzicht en gemiddelden" : "Telt weer mee"); await reload();
    }
    else if (b.dataset.showexcluded) showTx({ flow: "excl", period: b.dataset.period });
    else if (b.dataset.addvacation) {
      await api("/api/vacations", { action: "add", name: $("#v-name").value, start: $("#v-start").value, end: $("#v-end").value });
      toast("Vakantieperiode toegevoegd"); await reload();
    }
    else if (b.dataset.home) {
      const name = b.dataset.fromfield ? $("#home-name").value : b.dataset.place;
      await api("/api/home", { action: b.dataset.home, name });
      toast({ add: "Plaats toegevoegd aan je woongebied", remove: "Plaats verwijderd", never_learn: "Plaats wordt niet meer geleerd",
        allow: "Plaats mag weer worden geleerd" }[b.dataset.home]);
      await reload();
    }
    else if (b.dataset.delvacation) {
      const [ask, done] = removalText(b.dataset);
      if (!confirm(ask)) return;
      await api("/api/vacations", { action: "delete", id: +b.dataset.delvacation });
      toast(done); await reload();
    }
    else if (b.dataset.labelfilter) {
      Object.assign(S.txFilter, { cat: "", q: "", source: "", flow: "", fixedOnly: false, month: "", limit: 300, label: b.dataset.labelfilter });
      S.tab = "tx"; render();
    }
    else if (b.dataset.clearlabel) { S.txFilter.label = ""; renderTx(); }
    else if (b.dataset.clearsel) { S.sel.clear(); renderTx(); }
    else if (b.dataset.labelmenu) {
      const uid = b.dataset.labelmenu;
      if (S.labelMenu === uid) { closeLabelMenu(true); return; }
      // een zoekopdracht die nog wacht, eerst verwerken: die kan de regel
      // laten verdwijnen en zou de focus anders straks naar het zoekveld halen
      flushSearch();
      if (!(S.txList || []).some((t) => t.uid === uid)) {
        // de regel viel weg door de zoekopdracht: de focus terug in het zoekveld
        const q = $("#f-q");
        if (q && q.focus) q.focus();
        return;
      }
      S.labelMenu = uid; renderTx();
      const first = $(".labelmenu button");
      if (first && first.focus) first.focus();
    }
    else if (b.dataset.labeltoggle) {
      // één wijziging tegelijk: een tweede keuze stuurt geen tweede verzoek
      if (S.labelBusy) { toast("Even wachten: de vorige projectwijziging is nog bezig"); return; }
      S.labelBusy = true;
      try { await toggleTxLabel(b.dataset.labeltx, +b.dataset.labeltoggle); } finally { S.labelBusy = false; }
    }
    else if (b.dataset.bulklabel) {
      // een zoekopdracht die nog wacht, eerst verwerken: die kan de selectie
      // verkleinen, en de bulkactie mag alleen zichtbare rijen raken (#80)
      flushSearch();
      if (!S.sel.size) { toast("Geen transacties geselecteerd"); return; }
      const l = labelMap()[S.bulkLabel], add = b.dataset.bulklabel === "add";
      const r = await postTxLabels({ label_id: S.bulkLabel, uids: [...S.sel], action: b.dataset.bulklabel });
      if (!r) return;
      const name = l ? `Project ${l.name}` : "Project";
      toast(add ? `${name} toegekend aan ${r.count} transacties` : `${name} van ${r.count} transacties gehaald`);
      S.sel.clear(); await reload();
    }
    else if (b.dataset.addlabel) {
      const token = S.data.generation;     // aanmaken en koppelen op dezelfde database (#17)
      const r = await api("/api/labels", { action: "add", name: $("#l-name").value }, withToken(token));
      const vac = $("#l-vac") && $("#l-vac").value;
      if (vac) {
        // Het label bestaat al; mislukt het koppelen, dan toch herladen zodat
        // het label zichtbaar is en de gebruiker het niet opnieuw aanmaakt.
        try {
          const uids = S.data.transactions.filter((t) => t.reason === "vakantie: " + vac).map((t) => t.uid);
          const done = await api("/api/tx_labels", { label_id: r.id, uids, action: "add" }, withToken(token));
          toast(`Project aangemaakt met ${done.count} transacties`);
        } catch (err) {
          toast(`Project aangemaakt, maar de transacties koppelen lukte niet: ${err.message}`, err.code ? 10000 : 2600);
        }
      } else toast("Project aangemaakt");
      await reload();
    }
    else if (b.dataset.renamelabel) {
      const l = labelMap()[+b.dataset.renamelabel];
      const name = prompt("Nieuwe naam", l.name);
      if (name) { await api("/api/labels", { action: "rename", id: l.id, name }); await reload(); }
    }
    else if (b.dataset.dellabel) {
      const l = labelMap()[+b.dataset.dellabel];
      if (!l || !confirm(`Project ${l.name} verwijderen? Het totaal en de koppeling met de transacties verdwijnen; `
        + "de transacties zelf blijven bestaan." + (l.archived_at ? "" : " Wil je het project alleen afsluiten, kies dan Afronden."))) return;
      await api("/api/labels", { action: "delete", id: l.id }); toast(`Project ${l.name} verwijderd`); await reload();
    }
    else if (b.dataset.archivelabel || b.dataset.reopenlabel) {
      // afronden en weer openen (#174)
      const reopen = !!b.dataset.reopenlabel, l = labelMap()[+(b.dataset.reopenlabel || b.dataset.archivelabel)];
      if (!l) return;
      await api("/api/labels", { action: reopen ? "reopen" : "archive", id: l.id });
      toast(reopen ? `Project ${l.name} staat weer bij de open projecten.`
        : `Project ${l.name} afgerond. Je vindt het onder Afgeronde projecten.`);
      await reload();
    }
    else if (b.dataset.archivedlabels) {
      // het blok uit- of inklappen laat de invoer bij Nieuw project staan en
      // houdt de focus op de knop
      const keep = ["#l-name", "#l-vac"].map((id) => [id, $(id) && $(id).value]);
      S.openArchivedLabels = !S.openArchivedLabels; renderProjects();
      for (const [id, v] of keep) if (v != null && $(id)) $(id).value = v;
      const btn = $("[data-archivedlabels]");
      if (btn && btn.focus) btn.focus();
    }
    else if (b.dataset.editasset) { S.editAsset = S.editAsset === +b.dataset.editasset ? null : +b.dataset.editasset; renderNetworth(); }
    else if (b.dataset.savevalue) {
      await api("/api/assets", { action: "value", id: +b.dataset.savevalue, value: $("#a-val").value, date: $("#a-date").value });
      S.editAsset = null; toast("Waarde opgeslagen"); await reload();
    }
    else if (b.dataset.delvalue) {
      const [ask, done] = removalText(b.dataset);
      if (!confirm(ask)) return;
      await api("/api/assets", { action: "delvalue", id: +b.dataset.delvalue, date: b.dataset.date });
      toast(done); await reload();
    }
    else if (b.dataset.delasset) {
      if (!confirm("Deze post en alle waarden verwijderen?")) return;
      await api("/api/assets", { action: "delete", id: +b.dataset.delasset }); S.editAsset = null; await reload();
    }
    else if (b.dataset.addasset) {
      await api("/api/assets", { action: "add", name: $("#n-name").value, side: $("#n-side").value, value: $("#n-val").value, date: $("#n-date").value });
      toast("Post toegevoegd"); await reload();
    }
    else if (b.dataset.savepart) {
      const body = { name: $("#m-name").value, principal: $("#m-principal").value, rate: $("#m-rate").value,
        years: $("#m-years").value, start: $("#m-start").value, kind: $("#m-kind").value };
      if (b.dataset.savepart === "new") await api("/api/mortgage", { action: "add_part", ...body });
      else await api("/api/mortgage", { action: "update_part", id: +b.dataset.savepart, ...body });
      S.editPart = null; toast("Leningdeel opgeslagen"); await reload();
    }
    else if (b.dataset.canceledit) { S.editPart = null; renderNetworth(); }
    else if (b.dataset.editpart) { S.editPart = +b.dataset.editpart; renderNetworth(); }
    else if (b.dataset.partdetail) { S.partDetail = S.partDetail === +b.dataset.partdetail ? null : +b.dataset.partdetail; renderNetworth(); }
    else if (b.dataset.delpart) {
      if (!confirm("Dit leningdeel verwijderen, inclusief renteherzieningen en correcties?")) return;
      await api("/api/mortgage", { action: "delete_part", id: +b.dataset.delpart }); S.partDetail = null; await reload();
    }
    else if (b.dataset.addrate) {
      const id = b.dataset.addrate;
      await api("/api/mortgage", { action: "add_rate", id: +id, date: $("#r-date-" + id).value, rate: $("#r-rate-" + id).value });
      toast("Renteherziening toegevoegd"); await reload();
    }
    else if (b.dataset.delrate) {
      const [ask, done] = removalText(b.dataset);
      if (!confirm(ask)) return;
      await api("/api/mortgage", { action: "del_rate", id: +b.dataset.delrate, date: b.dataset.date });
      toast(done); await reload();
    }
    else if (b.dataset.addcorr) {
      const id = b.dataset.addcorr;
      await api("/api/mortgage", { action: "add_corr", id: +id, date: $("#c-date-" + id).value, balance: $("#c-bal-" + id).value });
      toast("Correctie toegevoegd"); await reload();
    }
    else if (b.dataset.delcorr) {
      const [ask, done] = removalText(b.dataset);
      if (!confirm(ask)) return;
      await api("/api/mortgage", { action: "del_corr", id: +b.dataset.delcorr, date: b.dataset.date });
      toast(done); await reload();
    }
    else if (b.dataset.savemsettings) {
      // de knop hoort bij het zoekveld (#139); het vinkje is al opgeslagen.
      // Het concept vervalt alleen als er intussen niet verder is getypt.
      const sent = $("#m-match").value;
      await saveMortgageSettings({ match: sent });
      if (S.mMatchDraft === sent) S.mMatchDraft = undefined;
      toast("Zoektekst opgeslagen"); await reload();
    }
  } catch (err) { toastError(err); }
});

document.addEventListener("change", async (e) => {
  const el = e.target;
  const f = S.txFilter;
  try {
    if (el.id === "period") { S.period = el.value; clampTxMonth(periodRange()); render(); }
    else if (el.id === "restore-file") await checkRestoreFile(el.files && el.files[0]);
    else if (el.id === "f-cat") { f.cat = el.value; f.limit = 300; renderTx(); }
    else if (el.id === "f-source") { f.source = el.value; f.limit = 300; renderTx(); }
    else if (el.id === "f-flow") { f.flow = el.value; f.limit = 300; renderTx(); }
    else if (el.id === "f-fixed") { f.fixedOnly = el.checked; renderTx(); }
    else if (el.id === "f-label") { f.label = el.value; f.month = ""; f.limit = 300; renderTx(); }
    else if (el.id === "f-month") { f.month = el.value; f.limit = 300; renderTx(); }
    else if (el.id === "home-learn") {
      await api("/api/home", { action: "set_learn", learn: el.checked });
      toast(el.checked ? "Plaatsen worden automatisch bijgeleerd" : "Automatisch bijleren staat uit"); await reload();
    }
    else if (el.id === "m-split") {
      // het vinkje slaat meteen op (#139), met de opgeslagen (of net met de
      // knop verzonden) zoektekst: een half getypte zoektekst gaat pas mee
      // met opslaan en blijft in het veld staan (S.mMatchDraft). Mislukt
      // het, dan toont het vinkje weer de opgeslagen stand.
      try {
        await saveMortgageSettings({ split: el.checked });
      } catch (err) { renderNetworth(); refocusSplit(el); throw err; }
      toast(el.checked ? "Maandtermijn splitsen staat aan" : "Maandtermijn splitsen staat uit");
      await reload();
      refocusSplit(el);
    }
    else if (el.id === "year-pick") { S.year = el.value; render(); const again = $("#year-pick"); if (again && again.focus) again.focus(); }
    else if (el.id === "bulk-label") { S.bulkLabel = +el.value; }
    else if (el.id === "sel-all") { (S.txList || []).forEach((t) => (el.checked ? S.sel.add(t.uid) : S.sel.delete(t.uid))); renderTx(); }
    else if (el.dataset.sel) { el.checked ? S.sel.add(el.dataset.sel) : S.sel.delete(el.dataset.sel); renderTx(); }
    else if (el.id === "f-apply") { S.applyToMerchant = el.checked; }
    else if (el.dataset.uid) {
      const r = await api("/api/categorize", { uid: el.dataset.uid, category: el.value, scope: S.applyToMerchant ? "merchant" : "tx" });
      // sommige categorieën gelden altijd alleen voor deze transactie (#101)
      toast(r.scope === "merchant" ? "Categorie aangepast voor deze tegenpartij"
        : S.applyToMerchant ? "Categorie aangepast, alleen voor deze transactie" : "Categorie aangepast");
      await reload();
    }
  } catch (err) { toastError(err); }
});

// telt elke focuswissel, zodat toggleTxLabel ziet of de gebruiker tijdens het
// herladen elders verder is gegaan (#168)
document.addEventListener("focusin", () => { S.focusSeq = (S.focusSeq || 0) + 1; });

// Escape sluit het labelblok (#168), alleen als de focus erin of op de knop staat
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !S.labelMenu || !e.target.closest || !e.target.closest(".labelmenu, [data-labelmenu]")) return;
  e.preventDefault();
  closeLabelMenu(true);
});

let qTimer = null, qPending = "";
/* Verwerkt een zoekopdracht die nog op de timer wacht meteen. */
function flushSearch() {
  if (!qTimer) return;
  clearTimeout(qTimer); qTimer = null;
  if (qPending !== S.txFilter.q) { S.txFilter.q = qPending; S.txFilter.limit = 300; renderTx(); }
}
// Een gewijzigd veld in het regelformulier maakt de testuitslag ongeldig;
// alleen de uitslag weghalen, zodat de focus in het veld blijft.
function clearRuleTest(e) {
  if (!e.target.closest || !e.target.closest("#rule-form")) return;
  S.ruleTestSeq = (S.ruleTestSeq || 0) + 1;   // ook een test die nog loopt, is nu oud
  if (!S.ruleTest) return;
  S.ruleTest = null;
  const r = $("#rule-result"); if (r) r.remove();
}
document.addEventListener("input", clearRuleTest);
document.addEventListener("change", clearRuleTest);

// de zoektekst voor de hypotheektermijn die nog niet is opgeslagen; blijft
// staan als Vermogen opnieuw wordt getekend (#139)
document.addEventListener("input", (e) => { if (e.target.id === "m-match") S.mMatchDraft = e.target.value; });

document.addEventListener("input", (e) => {
  if (e.target.id !== "f-q") return;
  clearTimeout(qTimer);
  qPending = e.target.value;
  qTimer = setTimeout(() => {
    qTimer = null;
    S.txFilter.q = qPending; S.txFilter.limit = 300;
    renderTx();
    const i = $("#f-q"); i.focus(); i.setSelectionRange(i.value.length, i.value.length);
  }, 200);
});

boot();
