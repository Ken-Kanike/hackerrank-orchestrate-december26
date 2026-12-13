import { h, api, toast, head, panel, chip, verdictChip, kpi, bar, table, field, option, usd, int, wsUrl, llmControls, authHeaders } from './ui.js';
import { recordView, traceView, gates } from './record.js';
import { liveEngine } from './engine.js';
import { home } from './home.js';
import { dropZone, rowsFromCsv, download, CSV_COLUMNS } from './files.js';

const view = document.getElementById('view');
const cache = {};
const get = (path) => (cache[path] ||= api(path).catch((e) => { delete cache[path]; throw e; }));
let cleanup = () => {};

const sum = (items, f) => items.reduce((a, x) => a + f(x), 0);
const groups = (items, key) => items.reduce((m, x) => ((m[x[key]] ||= []).push(x), m), {});

// ---------------------------------------------------------------- overview
async function overview() {
  const [meta, { items }] = await Promise.all([get('/meta'), get('/published')]);
  const budget = sum(items, (x) => x.budget_usd), left = sum(items, (x) => x.unallocated_usd);
  const verdicts = groups(items, 'verdict');
  const top = (key, value) => Object.entries(groups(items, key)).map(([k, v]) => [k, value(v)]).sort((a, b) => b[1] - a[1]).slice(0, 10);
  const families = top('family', (v) => v.length), brands = top('brand', (v) => sum(v, (x) => x.budget_usd - x.unallocated_usd));
  const c = meta.counts;
  return [
    head('Campaign allocation, with receipts', 'An agent reads each marketing request, checks the evidence available at the cutoff, and decides which ads get budget where. Every dollar traces back to a record.',
      h('a', { class: 'btn', href: '#/workflow' }, 'Watch the agent'), h('a', { class: 'btn ghost', href: '#/sandbox' }, 'Try your own data')),
    h('div', { class: 'grid kpis' },
      kpi('Cases decided', int(items.length), `of ${int(c.scored_requests)} scored requests`),
      kpi('Budget allocated', usd(budget - left), budget ? `${Math.round(100 * (budget - left) / budget)}% of ${usd(budget)}` : ''),
      kpi('Held back', usd(left), 'no evidence-backed placement'),
      kpi('Evaluator', `${verdicts.PASS?.length || 0} pass`, `${verdicts.WARN?.length || 0} warn · ${verdicts.FAIL?.length || 0} fail`),
      kpi('Funded placements', int(sum(items, (x) => x.funded)), `${int(sum(items, (x) => x.comparisons))} comparisons · ${int(sum(items, (x) => x.creative))} creative notes`)),
    items.length ? h('div', { class: 'grid two' },
      panel('Question types (top 10)', families.map(([k, v]) => bar(k, v, families[0][1], String(v)))),
      panel('Allocated budget by brand (top 10)', brands.map(([k, v]) => bar(k, v, brands[0][1], usd(v), 'good'))))
      : panel(null, h('div', { class: 'empty' }, 'No output.csv yet. Run: python code/main.py')),
    h('div', { class: 'grid two' },
      panel('Evidence loaded', table(['Source', 'Rows'], Object.entries(c).map(([k, v]) => h('tr', null, h('td', null, k.replaceAll('_', ' ')), h('td', { class: 'num' }, int(v)))))),
      panel('Engine', h('p', null, 'Rules decide. Models only read questions, look at artwork and write prose, and every number they return is checked.'),
        table(['Setting', 'Value'], [['Default mode', meta.settings.llm_mode], ['Provider', meta.settings.llm_provider],
          ...Object.entries(meta.settings.models), ['API keys', `groq ${meta.settings.keys_configured.groq} · gemini ${meta.settings.keys_configured.gemini}`],
          ['Build', `${meta.version} ${meta.git_sha || ''}`]].map(([k, v]) => h('tr', null, h('td', null, k), h('td', null, String(v))))))),
  ];
}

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
        rows.slice((filters.page - 1) * 25, filters.page * 25).map((x) => h('tr', { class: 'link', onclick: () => { location.hash = `#/case/${x.case_id}`; } },
          h('td', null, h('a', { href: `#/case/${x.case_id}` }, x.case_id)), h('td', null, x.brand), h('td', null, x.family),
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
    h('a', { class: 'btn ghost', href: '#/sandbox' }, 'New custom case')),
  panel(null, h('div', { class: 'row' },
    field('Search', h('input', { type: 'search', placeholder: 'case id or words', value: filters.q, oninput: (e) => { filters.q = e.target.value; filters.page = 1; draw(); } })),
    pick('brand', 'Brand'), pick('family', 'Question type'), pick('verdict', 'Verdict'))), out];
}

async function caseIds() {
  const [a, b] = await Promise.all([get('/cases?split=scored&size=500'), get('/cases?split=sample&size=500')]);
  return [...a.items, ...b.items].map((x) => x.case_id);
}

async function caseDetail(id) {
  if (!id) return cases();
  const [info, pub] = await Promise.all([get(`/cases/${encodeURIComponent(id)}`), get(`/published/${encodeURIComponent(id)}`)]);
  const r = info.request;
  return [
    head(id, `${info.brief?.title || r.campaign_id} · ${r.objective.replaceAll('_', ' ')} · cutoff ${r.as_of} · deadline ${r.decision_deadline}`,
      pub.verdict ? verdictChip(pub.verdict.verdict) : null,
      h('a', { class: 'btn', href: `#/workflow/${id}` }, 'Run live'), h('a', { class: 'btn ghost', href: `#/sandbox/${id}` }, 'Edit in sandbox')),
    panel('Request', h('p', { class: 'quote' }, r.question),
      h('div', { class: 'row' }, chip(`budget ${usd(r.budget_usd)}`, 'warn'), chip(`${r.secondary_metric.replaceAll('_', ' ')} ${r.secondary_operator} ${r.secondary_limit_pct}%`, 'info'),
        chip(`success event: ${r.success_event.replaceAll('_', ' ')}`)),
      pub.verdict?.findings ? h('p', { style: 'margin-top:10px' }, chip('evaluator note', 'warn'), ' ', pub.verdict.findings) : null,
      info.brief ? h('details', { style: 'margin-top:10px' }, h('summary', null, 'Campaign brief'), h('pre', null, info.brief.text)) : null),
    panel('Placements', table(['Placement', 'Where', 'Audience', 'Platform', 'Eligible', 'Cap'],
      info.scopes.map((s) => h('tr', null, h('td', null, s.scope_id), h('td', null, s.region || s.country), h('td', null, s.audience), h('td', null, s.platform),
        h('td', null, s.eligible ? chip('yes', 'good') : chip('no', 'bad')), h('td', null, s.max_spend_usd == null ? 'no cap' : usd(s.max_spend_usd)))))),
    gates(pub.trace), recordView(pub.record, r.budget_usd, pub.ads),
    pub.trace.length ? traceView(pub.trace) : null,
  ];
}

// ---------------------------------------------------------------- live engine
async function live(id) {
  const [ids, engine] = await Promise.all([caseIds(), liveEngine()]);
  const input = h('input', { list: 'case-ids', value: id || ids[0], size: 12 });
  const llm = llmControls();
  const reviewer = h('input', { type: 'checkbox' });
  const question = h('p', { class: 'quote', style: 'margin-top:10px' });
  const run = async () => {
    const cid = input.value.trim();
    try {
      const info = await get(`/cases/${encodeURIComponent(cid)}`);
      question.textContent = info.request.question;
      engine.run({ case_id: cid, llm_mode: llm.mode.value, reviewer: reviewer.checked, token: llm.token.value }, info.request.budget_usd);
    } catch (e) { toast(e.message); }
  };
  if (id) setTimeout(run);
  return { stop: engine.stop, nodes: [head('Agent workflow', 'Run one case and watch each node, data lookup, model call and decision arrive over a WebSocket. Drag nodes, drag the canvas to pan, Ctrl + wheel to zoom.'),
    panel(null, h('div', { class: 'row' }, field('Case', input), h('datalist', { id: 'case-ids' }, ids.map((x) => option(x))), llm.nodes,
      field('AI reviewer', reviewer), h('button', { class: 'btn', onclick: run }, 'Run agent')), question), engine.el] };
}

// ---------------------------------------------------------------- sandbox
async function sandbox(id) {
  const ids = await caseIds();
  const base = id && ids.includes(id) ? id : ids[0];
  const [t, engine] = await Promise.all([get(`/sandbox/${base}`), liveEngine()]);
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
    engine.run({ llm_mode: llm.mode.value, token: llm.token.value, custom: payload() }, num(req.budget_usd));
    engine.el.scrollIntoView({ behavior: 'smooth' });
  }
  const label = (k) => k.replaceAll('_', ' ').replace(' usd', ' (USD)').replace(' pct', ' (%)');
  const nodes = [head('Sandbox: your data, the same agent', 'Start from a real case, change the request or the evidence, add new placements, and get a fresh verdict. Nothing is saved and the dataset is not changed.',
    field('Start from', h('select', { value: base, onchange: (e) => { location.hash = `#/sandbox/${e.target.value}`; } }, ids.map((x) => option(x)))),
    h('button', { class: 'btn ghost', onclick: () => route() }, 'Reset')),
  panel('Upload data', dropZone('Drop a CSV of new placements, or an exported case (.json)', '.csv,.json', importFile),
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
  const llm = llmControls();
  const split = h('select', null, option('scored', 'Scored (500)'), option('sample', 'Samples'));
  const only = h('input', { placeholder: 'e.g. case_36,case_37 (blank = all)', size: 34 });
  const status = h('div'), history = h('div');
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
  const all = await list();
  const active = all.find((r) => ['queued', 'running'].includes(r.status));
  if (active) watch(active);
  return { stop, nodes: [head('Batch runs', 'Run the whole set through the API with live progress. A finished run offers its own output.csv; the submitted file is not overwritten.'),
    panel(null, h('div', { class: 'row' }, field('Cases', split), field('Only these', only), llm.nodes, h('button', { class: 'btn', onclick: start }, 'Start run')),
      h('div', { style: 'margin-top:12px' }, dropZone('Drop a CSV or text file with case IDs to run only those', '.csv,.txt', (name, text) => {
        const ids = [...new Set(text.match(/case_\d+/g) || [])];
        if (!ids.length) throw new Error('No case IDs (case_123) found in that file.');
        only.value = ids.join(',');
        toast(`${ids.length} case IDs loaded from ${name}.`);
      }))), status, history] };
}

// ---------------------------------------------------------------- evaluation
function markdown(text) {
  const out = [];
  const cells = (l) => l.split('|').slice(1, -1).map((c) => c.trim());
  const plain = (t) => t.replaceAll('`', '').replaceAll('**', '');
  const lines = text.split('\n');
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (l.startsWith('|')) {
      const block = [];
      while (lines[i]?.startsWith('|')) block.push(lines[i++]);
      i--;
      out.push(table(cells(block[0]), block.slice(2).map((r) => h('tr', null, cells(r).map((c) => h('td', null,
        /^case_\d+$/.test(c) ? h('a', { href: `#/case/${c}` }, c) : /^(PASS|WARN|FAIL)$/.test(c) ? verdictChip(c) : plain(c)))))));
    } else if (l.startsWith('#')) out.push(h(l.startsWith('##') ? 'h3' : 'h2', { style: 'margin-top:14px' }, plain(l.replace(/^#+\s*/, ''))));
    else if (l.trim()) out.push(h('p', null, plain(l.replace(/^- /, '• '))));
  }
  return out;
}
async function evaluation() {
  const r = await api('/reports');
  const none = h('div', { class: 'empty' }, 'Not generated yet. Run: python code/evaluation/main.py');
  return [head('Evaluation and cost', 'Verdicts from an independent checker that uses its own SQL and arithmetic, plus the token and cost report.'),
    panel(null, r.usage_report ? markdown(r.usage_report) : none), panel(null, r.evaluation ? markdown(r.evaluation) : none.cloneNode(true))];
}

// ---------------------------------------------------------------- router
const routes = { home: () => home(get), overview, cases, case: caseDetail, workflow: live, sandbox, runs, evaluation };
let turn = 0;
async function route() {
  const mine = ++turn;
  const [, name = 'home', arg] = location.hash.split('/');
  const page = routes[name] || routes.home;
  cleanup();
  cleanup = () => {};
  for (const a of document.querySelectorAll('#nav a')) a.classList.toggle('on', a.hash === `#/${name === 'case' ? 'cases' : name}`);
  view.replaceChildren(h('div', { class: 'empty' }, 'Loading…'));
  try {
    // A page returns its nodes, or {nodes, stop} when it holds a socket that must close on leave.
    const result = await page(arg && decodeURIComponent(arg));
    if (mine !== turn) return result?.stop?.();
    cleanup = result.stop || cleanup;
    view.replaceChildren(...[result.nodes || result].flat().filter(Boolean));
    window.scrollTo(0, 0);
    result.start?.(); // needs the nodes to be in the document
  } catch (e) {
    if (mine === turn) view.replaceChildren(panel('Something went wrong', h('p', null, e.message), h('button', { class: 'btn', onclick: route }, 'Retry')));
  }
}

const dark = matchMedia('(prefers-color-scheme: dark)');
function theme(choice) {
  localStorage.setItem('theme', choice);
  document.documentElement.dataset.theme = choice === 'system' ? (dark.matches ? 'dark' : 'light') : choice;
  for (const b of document.querySelectorAll('[data-theme-choice]')) b.setAttribute('aria-pressed', b.dataset.themeChoice === choice);
}
for (const b of document.querySelectorAll('[data-theme-choice]')) b.addEventListener('click', () => theme(b.dataset.themeChoice));
dark.addEventListener('change', () => theme(localStorage.getItem('theme') || 'dark'));
theme(localStorage.getItem('theme') || 'dark');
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
