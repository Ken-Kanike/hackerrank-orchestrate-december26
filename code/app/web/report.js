// The agent's answer in plain words, the per-ad scorecard, what-if sliders and a printable client report.
import { h, api, toast, panel, chip, card, icon, field, usd, table, bar } from './ui.js';

const money = (n) => (n == null ? '–' : (n < 0 ? '-' : '') + usd(Math.abs(n)));
const AI_TITLES = { answer: 'Short answer', invest: 'Where to invest', avoid: 'Where not to invest', root_cause: 'Root cause', precautions: 'Precautions', next_steps: 'Next steps' };

function printReport(node) {
  document.getElementById('print')?.remove();
  const copy = node.cloneNode(true);
  for (const d of copy.querySelectorAll('details')) d.open = true;
  document.body.append(h('div', { id: 'print' }, h('h1', null, 'Allocation Desk: client report'), copy));
  window.print();
}

function sections(report) {
  const body = h('div');
  if (report.ai) {
    body.append(h('div', { class: 'ai-answer' }, chip(`AI explanation · ${report.model} · numbers checked`, 'ai'),
      Object.entries(AI_TITLES).map(([k, title]) => h('div', null, h('h3', null, title), h('p', null, report.ai[k])))));
  } else if (report.ai_note) body.append(h('p', null, chip(report.ai_note, 'warn')));
  body.append(h('p', { class: 'headline' }, report.headline),
    ...report.sections.map((s, i) => h('details', { class: 'step', open: !report.ai && i < 3 },
      h('summary', null, h('b', null, s.title)), h('ul', null, s.items.map((t) => h('li', null, t))))),
    h('h3', { style: 'margin-top:14px' }, 'Scorecard'),
    table(['Ad and placement', 'Verdict', 'Cost per outcome', 'Profit per outcome', 'Limit metric (likely range)', 'Warnings', 'References'],
      report.cards.map((c) => h('tr', null, h('td', null, h('b', null, c.ad), h('div', { class: 'muted' }, c.place)),
        h('td', null, c.status === 'invest' ? chip(`invest ${usd(c.amount_usd)}`, 'good') : chip('hold', 'warn')),
        h('td', null, money(c.cost_per_outcome)), h('td', null, money(c.profit_per_outcome)),
        h('td', null, c.rate_pct == null ? 'unknown' : `${c.rate_pct}%`, c.range_pct ? h('div', { class: 'muted' }, `${c.range_pct[0]} to ${c.range_pct[1]}%`) : ''),
        h('td', null, c.flags.length ? c.flags.map((f) => h('div', null, chip(f, 'warn'))) : '–'),
        h('td', null, h('small', null, c.sources.join(', ')))))),
    h('small', { class: 'muted' }, report.note));
  return body;
}

function whatIf(caseId, budget, limit) {
  const out = h('div');
  const slider = (value, max, step) => h('input', { type: 'range', min: 0, max, step, value });
  const b = slider(budget, Math.max(budget * 3, 100), 1), l = slider(limit, Math.min(100, Math.max(limit * 2, 10)), 0.5);
  const bv = h('b', null, usd(budget)), lv = h('b', null, `${limit}%`);
  let turn = 0;
  b.addEventListener('input', () => { bv.textContent = usd(Number(b.value)); });
  l.addEventListener('input', () => { lv.textContent = `${l.value}%`; });
  const solve = async () => {
    const mine = ++turn;
    try {
      const { report, record } = await api('/whatif', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ case_id: caseId, budget_usd: Number(b.value), secondary_limit_pct: Number(l.value) }) });
      if (mine !== turn) return;
      const total = Number(b.value);
      out.replaceChildren(h('p', { class: 'headline' }, report.headline),
        ...record.allocations.map((a) => bar(`${a.ad_variant_id} · ${a.scope.scope_id}`, a.allocation_usd, total, usd(a.allocation_usd), 'good')),
        bar('Unallocated', record.unallocated_budget_usd, total, usd(record.unallocated_budget_usd), 'mute'));
    } catch (e) { toast(e.message); }
  };
  b.addEventListener('change', solve);
  l.addEventListener('change', solve);
  return card('What if?', 'SlidersHorizontal', chip('not saved', 'info'),
    h('div', { class: 'grid g2' }, field('Budget', h('div', { class: 'row' }, b, bv)), field('Limit on the second metric', h('div', { class: 'row' }, l, lv))), out);
}

export function reportView(report, what) {
  const body = sections(report);
  return h('div', null,
    card('The agent’s answer', 'MessageSquareText', h('button', { class: 'btn ghost small', onclick: () => printReport(body) }, icon('Printer'), 'Print / save PDF'), body),
    what ? whatIf(what.caseId, what.budget, what.limit) : null);
}

/** For a stored case: fetched after the page draws. */
export function reportFor(caseId, budget, limit) {
  const box = h('div', null, panel(null, h('div', { class: 'empty' }, 'Writing the plain-language answer…')));
  api(`/report/${encodeURIComponent(caseId)}`).then((r) => box.replaceChildren(reportView(r, { caseId, budget: Number(budget), limit: Number(limit) })))
    .catch((e) => box.replaceChildren(panel(null, h('p', null, e.message))));
  return box;
}
