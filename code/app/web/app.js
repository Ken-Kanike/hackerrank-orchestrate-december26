import { h, api, toast, head, panel, card, chip, verdictChip, table, field, option, icon, usd, wsUrl, llmControls, authHeaders } from './ui.js';
import { recordView, traceView, gates } from './record.js';
import { liveEngine } from './engine.js';
import { agentBoard } from './hub.js';
import { home } from './home.js';
import { keysPage } from './keys.js';
import { reportFor } from './report.js';
import { reviewPage } from './review.js';
import { demoButtons, batchPreview } from './demo.js';
import { analytics, campaigns, experiments, evaluation } from './pages.js';
import { dropZone, rowsFromCsv, download, CSV_COLUMNS } from './files.js';

const view = document.getElementById('view');
const cache = {};
const get = (path) => (cache[path] ||= api(path).catch((e) => { delete cache[path]; throw e; }));
let cleanup = () => {};

// ---------------------------------------------------------------- cases
const filters = { q: '', brand: '', family: '', verdict: '', page: 1 };
async function cases() {
  const { items } = await get('/published');
  const out = h('div');
  const pick = (key, label) => {
    const values = [...new Set(items.map((x) => x[key]).filter(Boolean))].sort();
    return field(label, h('select', { value: filters[key], onchange: (e) => { filters[key] = e.target.value; filters.page = 1; draw(); } },
      option('', 'All'), values.map((v) => option(v))));
  };
  function draw() {
    const q = filters.q.toLowerCase();
    const rows = items.filter((x) => (!q || `${x.case_id} ${x.question} ${x.campaign_id}`.toLowerCase().includes(q))
      && ['brand', 'family', 'verdict'].every((k) => !filters[k] || x[k] === filters[k]));
    const pages = Math.max(1, Math.ceil(rows.length / 25));
    filters.page = Math.min(filters.page, pages);
    const move = (d) => { filters.page += d; draw(); };
    out.replaceChildren(panel(`${rows.length} cases`,
      rows.length ? table(['Case', 'Brand', 'Type', 'Question', 'Budget', 'Held', 'Funded', 'Verdict'],
        rows.slice((filters.page - 1) * 25, filters.page * 25).map((x) => h('tr', { class: 'link', onclick: () => { location.hash = `#/cases/${x.case_id}`; } },
          h('td', null, h('a', { href: `#/cases/${x.case_id}` }, x.case_id)), h('td', null, x.brand), h('td', null, x.family),
          h('td', null, x.question.length > 110 ? x.question.slice(0, 110) + '…' : x.question),
          h('td', { class: 'num' }, usd(x.budget_usd)), h('td', { class: 'num' }, usd(x.unallocated_usd)), h('td', { class: 'num' }, x.funded),
          h('td', null, verdictChip(x.verdict))))) : h('div', { class: 'empty' }, 'No case matches these filters.'),
      h('div', { class: 'row', style: 'justify-content:flex-end;margin-top:10px' },
        h('button', { class: 'btn ghost small', disabled: filters.page <= 1, onclick: () => move(-1) }, 'Previous'),
        h('span', null, `Page ${filters.page} of ${pages}`),
        h('button', { class: 'btn ghost small', disabled: filters.page >= pages, onclick: () => move(1) }, 'Next'))));
  }
  draw();
  return [head('Cases', 'The submitted plan for every scored request. Open one for evidence, gates, media and trace.',
    h('a', { class: 'btn ghost', href: '#/console/custom' }, icon('Plus'), 'New custom case')),
  panel(null, h('div', { class: 'row' },
    field('Search', h('input', { type: 'search', placeholder: 'case id or words', value: filters.q, oninput: (e) => { filters.q = e.target.value; filters.page = 1; draw(); } })),
    pick('brand', 'Brand'), pick('family', 'Question type'), pick('verdict', 'Verdict'))), out];
}

async function caseIds() {
  const [a, b] = await Promise.all([get('/cases?split=scored&size=500'), get('/cases?split=sample&size=500')]);
  return [...a.items, ...b.items].map((x) => x.case_id);
}

async function caseDetail(id) {
  const [info, pub] = await Promise.all([get(`/cases/${encodeURIComponent(id)}`), get(`/published/${encodeURIComponent(id)}`)]);
  const r = info.request;
  return [
    head(id, `${info.brief?.title || r.campaign_id} · ${r.objective.replaceAll('_', ' ')} · cutoff ${r.as_of} · deadline ${r.decision_deadline}`,
      pub.verdict ? verdictChip(pub.verdict.verdict) : null,
      h('a', { class: 'btn', href: `#/console/case/${id}` }, 'Run live'), h('a', { class: 'btn ghost', href: `#/console/custom/${id}` }, 'Edit as custom case')),
    panel('Request', h('p', { class: 'quote' }, r.question),
      h('div', { class: 'row' }, chip(`budget ${usd(r.budget_usd)}`, 'warn'), chip(`${r.secondary_metric.replaceAll('_', ' ')} ${r.secondary_operator} ${r.secondary_limit_pct}%`, 'info'),
        chip(`success event: ${r.success_event.replaceAll('_', ' ')}`)),
      pub.verdict?.findings ? h('p', { style: 'margin-top:10px' }, chip('evaluator note', 'warn'), ' ', pub.verdict.findings) : null,
      info.brief ? h('details', { style: 'margin-top:10px' }, h('summary', null, 'Campaign brief'), h('pre', null, info.brief.text)) : null),
    panel('Placements', table(['Placement', 'Where', 'Audience', 'Platform', 'Eligible', 'Cap'],
      info.scopes.map((s) => h('tr', null, h('td', null, s.scope_id), h('td', null, s.region || s.country), h('td', null, s.audience), h('td', null, s.platform),
        h('td', null, s.eligible ? chip('yes', 'good') : chip('no', 'bad')), h('td', null, s.max_spend_usd == null ? 'no cap' : usd(s.max_spend_usd)))))),
    reportFor(id, r.budget_usd, r.secondary_limit_pct),
    gates(pub.trace), recordView(pub.record, r.budget_usd, pub.ads),
    pub.trace.length ? traceView(pub.trace) : null,
  ];
}

// ---------------------------------------------------------------- agent console: one request
async function single(id) {
  const ids = await caseIds();
  const engine = liveEngine();
  const input = h('input', { list: 'case-ids', value: id || 'case_36', size: 14 });
  const llm = llmControls();
  const reviewer = h('input', { type: 'checkbox' });
  const question = h('p', { class: 'quote', style: 'margin:14px 0 0' });
  const show = async () => {
    const info = await get(`/cases/${encodeURIComponent(input.value.trim())}`);
    question.textContent = info.request.question;
    return info;
  };
  const run = async () => {
    try {
      await show();
      engine.run({ case_id: input.value.trim(), reviewer: reviewer.checked, ...llm.params() });
    } catch (e) { toast(e.message); }
  };
  input.addEventListener('change', () => show().catch((e) => toast(e.message)));
  show().catch(() => {});
  if (id) setTimeout(run);
  return { stop: engine.stop, nodes: [
    card('Task', 'MessageSquareText', null, h('div', { class: 'row', style: 'align-items:flex-end' }, field('Request', input), h('datalist', { id: 'case-ids' }, ids.map((x) => option(x))), llm.nodes,
      field('AI reviewer', reviewer), h('button', { class: 'btn', onclick: run }, icon('Play'), 'Run agent')), question),
    engine.el] };
}

// ---------------------------------------------------------------- sandbox
async function custom(id) {
  const ids = await caseIds();
  const base = id && ids.includes(id) ? id : ids.includes('case_36') ? 'case_36' : ids[0];
  const t = await get(`/sandbox/${base}`);
  const engine = liveEngine();
  const r = t.request;
  const input = (v, type = 'number', extra = {}) => h('input', { type, value: v ?? '', ...(type === 'number' ? { min: 0, step: 'any' } : {}), ...extra });
  const tri = (v) => h('select', { value: String(v) }, option('true', 'eligible'), option('false', 'not eligible'), v == null ? option('null', 'unknown') : null);
  const req = {
    budget_usd: input(r.budget_usd), as_of: input(r.as_of, 'date'), decision_deadline: input(r.decision_deadline, 'date'),
    objective: h('select', { value: r.objective }, t.objectives.map((o) => option(o))),
    success_event: input(r.success_event, 'text'), outcome_value_usd: input(r.outcome_value_usd), incentive_cost_usd: input(r.incentive_cost_usd),
    secondary_metric: input(r.secondary_metric, 'text'), secondary_operator: h('select', { value: r.secondary_operator }, ['<=', '>=', '<', '>'].map((o) => option(o))),
    secondary_limit_pct: input(r.secondary_limit_pct),
  };
  const question = h('textarea', { rows: 4, maxlength: 4000, value: r.question });
  const scopes = t.scopes.map((x) => ({ x, eligible: tri(x.eligible), cap: input(x.max_spend_usd, 'number', { placeholder: 'no cap' }) }));
  const deliveries = t.deliveries.map((x) => ({ x, include: h('input', { type: 'checkbox', checked: true, 'aria-label': `use ${x.delivery_id}` }), spend_usd: input(x.spend_usd),
    outcomes: input(x.outcomes, 'number', { placeholder: 'pending', step: 1 }), numerator: input(x.numerator, 'number', { step: 1 }), denominator: input(x.denominator, 'number', { step: 1 }) }));
  const added = [];
  const addedBody = h('tbody');
  let serial = 0;
  function addRow() {
    const whole = { step: 1 };
    const row = { ad_id: h('select', null, t.ads.map((a) => option(a))), region: input(`New area ${++serial}`, 'text', { maxlength: 80 }),
      max_spend_usd: input(null, 'number', { placeholder: 'no cap' }), spend_usd: input(500), outcomes: input(100, 'number', whole),
      numerator: input(1, 'number', whole), denominator: input(100, 'number', whole) };
    const tr = h('tr', null, Object.values(row).map((c) => h('td', null, c)),
      h('td', null, h('button', { class: 'btn ghost small', onclick: () => { added.splice(added.indexOf(row), 1); tr.remove(); } }, 'Remove')));
    added.push(row);
    addedBody.append(tr);
    return row;
  }
  const num = (c) => c.value === '' ? null : Number(c.value);
  const llm = llmControls();
  function fill(row, values) {
    for (const [k, c] of Object.entries(row)) if (values[k] !== undefined && values[k] !== null) c.value = values[k];
  }
  function importFile(name, text) {
    if (name.toLowerCase().endsWith('.json')) {
      const c = JSON.parse(text);
      if (!c.request || !c.base_case_id) throw new Error('This JSON is not an exported sandbox case.');
      if (c.base_case_id !== base) throw new Error(`This file belongs to ${c.base_case_id}. Choose it under "Start from" first.`);
      question.value = c.request.question ?? question.value;
      for (const [k, el] of Object.entries(req)) if (k in c.request) el.value = c.request[k] ?? '';
      for (const e of c.scopes || []) { const s = scopes.find((x) => x.x.scope_id === e.scope_id); if (s) { s.eligible.value = String(e.eligible); s.cap.value = e.max_spend_usd ?? ''; } }
      for (const e of c.deliveries || []) { const d = deliveries.find((x) => x.x.delivery_id === e.delivery_id); if (d) { d.include.checked = e.include !== false; for (const k of ['spend_usd', 'outcomes', 'numerator', 'denominator']) d[k].value = e[k] ?? ''; } }
      added.length = 0;
      addedBody.replaceChildren();
      for (const n of c.new_rows || []) fill(addRow(), n);
      return toast('Case loaded from file.');
    }
    const rows = rowsFromCsv(text);
    const unknown = rows.find((x) => !t.ads.includes(x.ad_id));
    if (unknown) throw new Error(`ad_id "${unknown.ad_id}" is not one of this campaign's ads: ${t.ads.join(', ')}`);
    if (added.length + rows.length > 30) throw new Error('At most 30 new placements per case.');
    for (const values of rows) {
      const row = addRow();
      for (const c of Object.values(row)) if (c.type === 'number') c.value = '';
      fill(row, values);
    }
    toast(`${rows.length} placement(s) added from ${name}.`);
  }
  function payload() {
    const request = { question: question.value.trim() };
    for (const [k, c] of Object.entries(req)) request[k] = c.type === 'number' ? num(c) : c.value;
    return {
      base_case_id: base, request,
      scopes: scopes.map((s) => ({ scope_id: s.x.scope_id, eligible: s.eligible.value === 'null' ? null : s.eligible.value === 'true', max_spend_usd: num(s.cap) })),
      deliveries: deliveries.map((d) => ({ delivery_id: d.x.delivery_id, include: d.include.checked, spend_usd: num(d.spend_usd) ?? 0,
        outcomes: num(d.outcomes), numerator: num(d.numerator), denominator: num(d.denominator) })),
      new_rows: added.map((a) => ({ ad_id: a.ad_id.value, region: a.region.value.trim() || 'New area', max_spend_usd: num(a.max_spend_usd), spend_usd: num(a.spend_usd) ?? 0,
        outcomes: num(a.outcomes), numerator: num(a.numerator), denominator: num(a.denominator) })),
    };
  }
  function run() {
    if ([...view.querySelectorAll('input[type=number]')].some((c) => !c.checkValidity())) return toast('Numbers must be zero or more; counts must be whole numbers.');
    if (!question.value.trim() || num(req.budget_usd) == null || !req.as_of.value || !req.decision_deadline.value) return toast('Question, budget and both dates are required.');
    try { engine.run({ ...llm.params(), custom: payload() }); } catch (e) { return toast(e.message); }
    engine.el.scrollIntoView({ behavior: 'smooth' });
  }
  const label = (k) => k.replaceAll('_', ' ').replace(' usd', ' (USD)').replace(' pct', ' (%)');
  const nodes = [panel(null, h('div', { class: 'row between' }, h('p', { class: 'muted' }, 'Start from a real case, change the request or evidence, add placements. The dataset is never changed.'), h('div', { class: 'row', style: 'align-items:flex-end' },
    field('Start from', h('select', { value: base, onchange: (e) => { location.hash = `#/console/custom/${e.target.value}`; } }, ids.map((x) => option(x)))),
    h('button', { class: 'btn ghost', onclick: () => route() }, 'Reset')))),
  panel('Upload data', dropZone('Drop a CSV of new placements, or an exported case (.json)', '.csv,.json', importFile),
    demoButtons(t, base, (name, text) => { added.length = 0; addedBody.replaceChildren(); importFile(name, text); toast('Demo data loaded. Scroll down and press Get verdict.'); }),
    h('div', { class: 'row', style: 'margin-top:10px' },
      h('button', { class: 'btn ghost small', onclick: () => download('placements_template.csv', `${CSV_COLUMNS.join(',')}\n${t.ads[0] || 'ad_1'},New area,,500,100,1,100\n`, 'text/csv') }, 'CSV template'),
      h('button', { class: 'btn ghost small', onclick: () => download(`${base}_custom.json`, JSON.stringify(payload(), null, 2), 'application/json') }, 'Export this case'),
      h('small', { class: 'sub' }, 'Files are read in your browser and sent only when you ask for a verdict.'))),
  panel('1. The request', field('Question', question), h('div', { class: 'fields', style: 'margin-top:10px' }, Object.entries(req).map(([k, c]) => field(label(k), c)))),
  panel('2. Placements', table(['Placement', 'Where', 'Audience', 'Eligibility', 'Spend cap (USD)'],
    scopes.map((s) => h('tr', null, h('td', null, s.x.scope_id), h('td', null, s.x.label), h('td', null, s.x.audience), h('td', null, s.eligible), h('td', null, s.cap))))),
  panel('3. Past performance (blank outcomes means pending)', table(['Use', 'Delivery', 'Ad', 'Placement', 'Spend (USD)', 'Outcomes', 'Limit numerator', 'Limit denominator'],
    deliveries.map((d) => h('tr', null, h('td', null, d.include), h('td', null, d.x.delivery_id), h('td', null, d.x.ad_id), h('td', null, d.x.scope_id),
      [d.spend_usd, d.outcomes, d.numerator, d.denominator].map((c) => h('td', null, c)))))),
  panel('4. Add new evidence', h('div', { class: 'scroll' }, h('table', null,
    h('thead', null, h('tr', null, ['Ad', 'New placement name', 'Cap (USD)', 'Spend (USD)', 'Outcomes', 'Numerator', 'Denominator', ''].map((c) => h('th', null, c)))), addedBody)),
    h('button', { class: 'btn ghost small', style: 'margin-top:10px', disabled: !t.ads.length, onclick: addRow }, '+ Add placement with results')),
  panel(null, h('div', { class: 'row' }, llm.nodes, h('button', { class: 'btn', onclick: run }, 'Get verdict'))),
  engine.el];
  return { stop: engine.stop, nodes };
}

// ---------------------------------------------------------------- batch runs
async function runs() {
  const llm = llmControls({ own: false });
  const split = h('select', null, option('scored', 'Scored (500)'), option('sample', 'Samples'));
  const only = h('input', { placeholder: 'e.g. case_36,case_37 (blank = all)', size: 34 });
  const status = h('div'), history = h('div');
  const board = agentBoard(() => toast('Open a finished case square to see its trace.'));
  let socket;
  const stop = () => { if (socket) socket.onmessage = null; socket?.close(); };

  function watch(run) {
    stop();
    const squares = h('div', { class: 'squares' }), cells = {}, line = h('div', { class: 'row' }), fill = h('div', { style: 'width:0' }), actions = h('div', { class: 'row', style: 'margin-top:10px' });
    status.replaceChildren(panel(`Run ${run.run_id}`, line, h('div', { class: 'progress' }, fill), squares, actions));
    const show = (s) => {
      line.replaceChildren(chip(s.status, s.status === 'done' ? 'good' : s.status === 'running' ? 'warn' : 'bad'), chip(`${s.counts.done} done`, 'good'),
        chip(`${s.counts.failed} failed`, s.counts.failed ? 'bad' : ''), chip(`${s.counts.running} running`, 'info'), chip(`${s.counts.queued} queued`), chip(`mode ${s.llm_mode}`, 'ai'));
      fill.style.width = `${100 * (s.counts.done + s.counts.failed) / Math.max(1, s.total)}%`;
      board.batch(s.counts.done + s.counts.failed, s.total, ['queued', 'running'].includes(s.status));
      actions.replaceChildren(...[
        ['queued', 'running'].includes(s.status) ? h('button', { class: 'btn ghost', onclick: () => api(`/runs/${s.run_id}/cancel`, { method: 'POST', headers: authHeaders() }).then(() => toast('Cancel requested.')).catch((e) => toast(e.message)) }, 'Cancel run') : null,
        s.status === 'done' ? h('a', { class: 'btn', href: `/api/runs/${s.run_id}/output.csv`, download: '' }, 'Download output.csv') : null,
        h('small', null, 'Click a square to open its trace.')].filter(Boolean));
    };
    const cell = (cid, ok, error) => {
      cells[cid] ||= squares.appendChild(h('button', { 'aria-label': cid, onclick: () => window.open(`/api/runs/${run.run_id}/traces/${cid}`, '_blank', 'noopener') }));
      cells[cid].className = 'sq ' + (ok ? 'ok' : 'bad');
      cells[cid].title = error ? `${cid}: ${error}` : `${cid}: open trace`;
    };
    let counts = run.counts;
    show(run);
    socket = new WebSocket(wsUrl(`/ws/runs/${run.run_id}`));
    socket.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (e.event === 'error') return toast(e.message);
      if (e.event === 'case') {
        cell(e.case_id, e.ok, e.error);
        counts = { ...counts, done: e.done, failed: e.failed, running: 0, queued: e.total - e.done - e.failed };
        show({ ...run, status: 'running', counts });
      } else {
        counts = e.counts;
        show(e);
        if (e.event === 'finished') list().catch((err) => toast(err.message));
      }
    };
  }

  async function list() {
    const all = (await api('/runs')).reverse();
    history.replaceChildren(panel('Runs since the server started', all.length ? table(['Run', 'Split', 'Status', 'Done', 'Failed', 'Mode', ''],
      all.map((r) => h('tr', null, h('td', null, r.run_id), h('td', null, r.split), h('td', null, r.status), h('td', null, `${r.counts.done}/${r.total}`), h('td', null, r.counts.failed), h('td', null, r.llm_mode),
        h('td', null, h('button', { class: 'btn ghost small', onclick: () => watch(r) }, 'Open'))))) : h('div', { class: 'empty' }, 'No runs yet.')));
    return all;
  }

  async function start(e) {
    const button = e.target;
    button.disabled = true;
    const ids = only.value.split(/[\s,]+/).filter(Boolean);
    try {
      watch(await api('/runs', { method: 'POST', headers: authHeaders(), body: JSON.stringify({ split: split.value, case_ids: ids.length ? ids : null, llm_mode: llm.mode.value }) }));
      await list();
    } catch (err) { toast(err.message); }
    button.disabled = false;
  }
  const scored = (await get('/cases?split=scored&size=500')).items.map((x) => x.case_id);
  const all = await list();
  const active = all.find((r) => ['queued', 'running'].includes(r.status));
  if (active) watch(active);
  return { stop, nodes: [
    card('Batch task', 'Layers', null,
      h('div', { class: 'row', style: 'align-items:flex-end' }, field('Cases', split), field('Only these', only), llm.nodes, h('button', { class: 'btn', onclick: start }, icon('Play'), 'Start run')),
      h('div', { style: 'margin-top:12px' }, dropZone('Drop a CSV or text file with case IDs to run only those', '.csv,.txt', (name, text) => {
        const ids = [...new Set(text.match(/case_\d+/g) || [])];
        if (!ids.length) throw new Error('No case IDs (case_123) found in that file.');
        only.value = ids.join(',');
        toast(`${ids.length} case IDs loaded from ${name}.`);
      })),
      h('p', { class: 'muted', style: 'margin-top:10px' }, 'Start run is for the site owner (admin token). A finished run offers its own output.csv; the submitted file is not overwritten.')),
    batchPreview(only, scored),
    card('Agent at work', 'Cpu', null, board.el), status, history] };
}

const TABS = [['case', 'One request', 'MessageSquareText'], ['batch', 'Batch', 'Layers'], ['custom', 'Your own data', 'Upload']];
async function consolePage(arg, rest) {
  const tab = TABS.some((t) => t[0] === arg) ? arg : 'case';
  const page = await { case: single, batch: runs, custom }[tab](rest);
  return { stop: page.stop, nodes: [
    head('Agent console', 'Give the agent a task, watch it work, then check and confirm what it returns.',
      h('div', { class: 'seg' }, TABS.map(([key, label, ico]) => h('a', { href: `#/console/${key}`, class: key === tab ? 'on' : null }, icon(ico), label)))),
    ...page.nodes] };
}

// ---------------------------------------------------------------- router
const routes = {
  home: () => home(get), console: consolePage, analytics: () => analytics(get), cases: (id) => (id ? caseDetail(id) : cases()),
  keys: () => keysPage(), review: () => reviewPage(), campaigns: (id) => campaigns(get, id), experiments: () => experiments(get), evaluation: () => evaluation(get),
};
let turn = 0;
async function route() {
  const mine = ++turn;
  const [, raw = 'home', arg, rest] = location.hash.split('/');
  const name = routes[raw] ? raw : 'home';
  const page = routes[name];
  document.body.classList.toggle('is-home', name === 'home');
  cleanup();
  cleanup = () => {};
  for (const a of document.querySelectorAll('#nav a')) a.classList.toggle('on', a.hash === `#/${name}`);
  view.replaceChildren(h('div', { class: 'empty' }, 'Loading…'));
  try {
    // A page returns its nodes, or {nodes, stop} when it holds a socket that must close on leave.
    const result = await page(arg && decodeURIComponent(arg), rest && decodeURIComponent(rest));
    if (mine !== turn) return result?.stop?.();
    cleanup = result.stop || cleanup;
    view.replaceChildren(...[result.nodes || result].flat().filter(Boolean));
    window.scrollTo(0, 0);
    result.start?.(); // needs the nodes to be in the document
  } catch (e) {
    if (mine === turn) view.replaceChildren(panel('Something went wrong', h('p', null, e.message), h('button', { class: 'btn', onclick: route }, 'Retry')));
  }
}

for (const el of document.querySelectorAll('[data-icon]')) el.prepend(icon(el.dataset.icon));
view.addEventListener('pointermove', (e) => {
  const card = e.target.closest?.('.panel');
  if (!card) return;
  const box = card.getBoundingClientRect();
  card.style.setProperty('--mx', `${e.clientX - box.left}px`);
  card.style.setProperty('--my', `${e.clientY - box.top}px`);
});
const server = document.getElementById('server');
const ping = () => api('/ready').then(() => { server.className = 'server up'; server.lastElementChild.textContent = 'server ready'; })
  .catch(() => { server.className = 'server down'; server.lastElementChild.textContent = 'server offline'; });
ping();
setInterval(ping, 20000);
window.addEventListener('hashchange', route);
route();
