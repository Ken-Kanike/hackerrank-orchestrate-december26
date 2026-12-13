// Analytics, campaigns, experiments and evaluation screens.
import { h, api, head, panel, card, chip, verdictChip, kpi, table, field, option, icon, usd, int } from './ui.js';
import { charts } from './charts.js';
import { gallery } from './record.js';

const sum = (items, f) => items.reduce((a, x) => a + f(x), 0);
const groups = (items, f) => items.reduce((m, x) => ((m[f(x) ?? 'unknown'] ||= []).push(x), m), {});
const ranked = (items, key, value) => Object.entries(groups(items, key)).map(([name, v]) => [name, Math.round(value(v) * 100) / 100]).sort((a, b) => b[1] - a[1]);
const words = (t) => String(t).replaceAll('_', ' ');
const stats = (...items) => h('div', { class: 'grid stats' }, items);
const brandFilter = (items, value, onChange) => field('Client', h('select', { value, onchange: (e) => onChange(e.target.value) },
  option('', 'All clients'), [...new Set(items.map((x) => x.brand))].sort().map((b) => option(b))));

// ---------------------------------------------------------------- analytics
export async function analytics(get) {
  const [{ items }, data] = await Promise.all([get('/published'), get('/insights')]);
  let brand = '';
  const rows = () => items.filter((x) => !brand || x.brand === brand);
  const allocs = () => data.allocations.filter((x) => !brand || x.brand === brand);
  const comps = () => data.comparisons.filter((x) => !brand || x.brand === brand);
  const kit = charts();
  const top = h('div');
  const money = { valueFormatter: (v) => usd(v) };

  const donut = (pairs, colors) => (t) => ({
    tooltip: { trigger: 'item' }, legend: { bottom: 0 }, ...(colors ? { color: colors(t) } : {}),
    series: [{ type: 'pie', radius: ['58%', '80%'], center: ['50%', '44%'], itemStyle: { borderColor: t.token('--surface'), borderWidth: 3 }, label: { show: false }, data: pairs().map(([name, value]) => ({ name, value })) }],
  });
  const hbar = (pairs, format, color = 0) => (t) => {
    const list = pairs().slice(0, 10).reverse();
    return {
      grid: { left: 16, right: 24, top: 6, bottom: 4, containLabel: true }, tooltip: { trigger: 'axis', valueFormatter: format },
      xAxis: { type: 'value', splitNumber: 3, axisLabel: { hideOverlap: true, formatter: (v) => (v >= 1000 ? v / 1000 + 'k' : v) } },
      yAxis: { type: 'category', data: list.map((x) => x[0]), axisLabel: { width: 110, overflow: 'truncate' } },
      series: [{ type: 'bar', barWidth: 10, data: list.map((x) => x[1]), itemStyle: { color: t.colors[color], borderRadius: [0, 4, 4, 0] } }],
    };
  };
  const flow = (t) => {
    const r = rows(), links = [], nodes = new Set(['Total budget', 'Funded', 'Held back']);
    for (const [objective, list] of Object.entries(groups(r, (x) => words(x.objective)))) {
      nodes.add(objective);
      const budget = sum(list, (x) => x.budget_usd), held = sum(list, (x) => x.unallocated_usd);
      links.push({ source: 'Total budget', target: objective, value: budget });
      if (budget - held > 0) links.push({ source: objective, target: 'Funded', value: budget - held });
      if (held > 0) links.push({ source: objective, target: 'Held back', value: held });
    }
    return {
      tooltip: { trigger: 'item', ...money },
      series: [{ type: 'sankey', left: 4, right: 110, top: 8, bottom: 8, nodeWidth: 10, nodeGap: 14, draggable: false,
        data: [...nodes].map((name) => ({ name, itemStyle: { color: name === 'Funded' ? t.colors[2] : name === 'Held back' ? t.colors[5] : t.colors[0] } })),
        links, label: { color: t.fg, fontSize: 11 }, lineStyle: { color: 'gradient', opacity: .28, curveness: .5 } }],
    };
  };
  const tree = (t) => ({
    tooltip: money,
    series: [{ type: 'treemap', roam: false, nodeClick: false, breadcrumb: { show: false }, left: 0, right: 0, top: 0, bottom: 0,
      label: { fontSize: 11, color: '#fff' }, itemStyle: { borderColor: t.token('--surface'), borderWidth: 2, gapWidth: 2 },
      levels: [{ color: ['#1f7a3a', '#2f6b4f', '#4d6b1f', '#1d6a66', '#3b5568', '#4a5054', '#27573f'] }],
      data: ranked(allocs(), (x) => x.brand, (v) => sum(v, (x) => x.usd)).map(([name, value]) => ({ name, value })) }],
  });
  const scatter = (t) => ({
    grid: { left: 4, right: 12, top: 26, bottom: 24, containLabel: true },
    tooltip: { formatter: (p) => `${p.data[2]}\nbudget ${usd(p.data[0])}\nfunded ${usd(p.data[1])}` },
    xAxis: { type: 'value', name: 'budget (USD)', nameLocation: 'middle', nameGap: 26, nameTextStyle: { color: t.mute } },
    yAxis: { type: 'value', name: 'funded', nameTextStyle: { color: t.mute } },
    series: [{ type: 'scatter', symbolSize: 7, itemStyle: { opacity: .65 }, data: rows().map((x) => [x.budget_usd, x.budget_usd - x.unallocated_usd, x.case_id]) }],
  });
  const families = (t) => {
    const list = ranked(rows(), (x) => x.family, (v) => sum(v, (x) => x.budget_usd)).slice(0, 12);
    const by = groups(rows(), (x) => x.family);
    return {
      grid: { left: 4, right: 8, top: 34, bottom: 4, containLabel: true }, legend: { top: 0, right: 0 }, tooltip: { trigger: 'axis', ...money },
      xAxis: { type: 'category', data: list.map((x) => x[0]), axisLabel: { rotate: 32, fontSize: 10.5 } }, yAxis: { type: 'value' },
      series: ['Funded', 'Held back'].map((name, i) => ({ name, type: 'bar', stack: 'a', barMaxWidth: 26, itemStyle: { color: t.colors[i ? 6 : 0] },
        data: list.map(([f]) => Math.round(sum(by[f], (x) => i ? x.unallocated_usd : x.budget_usd - x.unallocated_usd))) })),
    };
  };
  const summary = () => {
    const r = rows(), budget = sum(r, (x) => x.budget_usd), held = sum(r, (x) => x.unallocated_usd);
    const c = comps(), pass = r.filter((x) => x.verdict === 'PASS').length;
    top.replaceChildren(stats(
      kpi('Budget reviewed', usd(budget), `${int(r.length)} requests`, 'Wallet'),
      kpi('Funded', usd(budget - held), budget ? `${(100 * (budget - held) / budget).toFixed(1)}% of budget` : '', 'TrendingUp'),
      kpi('Held back', usd(held), `${r.filter((x) => x.unallocated_usd > 0).length} requests keep money back`, 'PiggyBank'),
      kpi('Placements funded', int(allocs().length), `${new Set(allocs().map((x) => x.ad)).size} different ads`, 'Target'),
      kpi('Comparisons', int(c.length), `${c.filter((x) => x.status === 'proposed').length} proposed tests`, 'FlaskConical'),
      kpi('Evaluator pass', r.length ? `${(100 * pass / r.length).toFixed(1)}%` : '–', `${pass} of ${r.length}`, 'ShieldCheck')));
  };
  summary();
  const nodes = [
    head('Analytics', 'Where the budget went, what was held back, and how strong the evidence was. Click a dot to open its case.',
      brandFilter(items, brand, (v) => { brand = v; summary(); kit.update(); })),
    top,
    h('div', { class: 'grid g21' },
      card('Budget flow by objective', 'Workflow', null, kit.add(flow, 'tall')),
      card('Evaluator verdicts', 'ShieldCheck', null, kit.add(donut(() => ranked(rows(), (x) => x.verdict, (v) => v.length), (t) => [t.colors[2], t.token('--warn'), t.colors[5]]), 'tall'))),
    card('Funded and held back by question type', 'ChartColumnBig', null, kit.add(families, 'tall')),
    h('div', { class: 'grid g2' },
      card('Funded budget by client', 'LayoutGrid', null, kit.add(tree)),
      card('Budget against funded, per request', 'ScatterChart', null, kit.add(scatter, '', (p) => { location.hash = `#/cases/${p.data[2]}`; }))),
    h('div', { class: 'grid g3' },
      card('By platform', 'MonitorSmartphone', null, kit.add(donut(() => ranked(allocs(), (x) => words(x.platform), (v) => sum(v, (x) => x.usd))))),
      card('By channel', 'RadioTower', null, kit.add(hbar(() => ranked(allocs(), (x) => words(x.channel), (v) => sum(v, (x) => x.usd)), usd, 3))),
      card('By country', 'Globe', null, kit.add(hbar(() => ranked(allocs(), (x) => x.country, (v) => sum(v, (x) => x.usd)), usd, 2)))),
  ];
  return { nodes, start: kit.start, stop: kit.stop };
}

// ---------------------------------------------------------------- campaigns
export async function campaigns(get, id) {
  const [list, { items }] = await Promise.all([get('/campaigns'), get('/published')]);
  const chosen = list.find((c) => c.campaign_id === id);
  if (chosen) {
    const mine = items.filter((x) => x.campaign_id === id);
    const ads = (peer) => Object.fromEntries(chosen.ads.filter((a) => a.peer === peer).map((a) => [a.ad_id, a]));
    const copy = chosen.ads.filter((a) => !a.peer && a.copy);
    return [
      head(chosen.title, `${chosen.brand} · ${chosen.ads.length} creatives · ${chosen.cases.length} requests`, h('a', { class: 'btn ghost', href: '#/campaigns' }, icon('ArrowLeft'), 'All clients')),
      h('div', { class: 'grid g2' },
        card('Client brief', 'BookOpenText', chip('retrieved by the agent', 'good'), h('pre', { style: 'max-height:380px' }, chosen.brief)),
        card('Ad copy', 'Type', null, h('div', { class: 'inspect', style: 'max-height:390px' }, copy.map((a) => h('div', { class: 'card' },
          h('div', { class: 'row between' }, h('b', null, a.ad_id), a.cta ? chip(a.cta, 'warn') : null), h('p', { class: 'muted', style: 'margin:6px 0 0' }, a.copy)))))),
      card('Creatives', 'Images', null, gallery(ads(false))),
      Object.keys(ads(true)).length ? card('Peer creatives, ideas only', 'Users', null, gallery(ads(true))) : null,
      card('Requests for this client', 'Table2', null, table(['Case', 'Question', 'Budget', 'Verdict'], mine.map((x) => h('tr', { class: 'link', onclick: () => { location.hash = `#/cases/${x.case_id}`; } },
        h('td', null, h('a', { href: `#/cases/${x.case_id}` }, x.case_id)), h('td', null, x.question), h('td', { class: 'num' }, usd(x.budget_usd)), h('td', null, verdictChip(x.verdict)))))),
    ];
  }
  return [head('Campaigns', 'Thirty clients. Open one for its brief, creatives and requests, the same material the agent retrieves.'),
    h('div', { class: 'grid cards' }, list.map((c) => {
      const mine = items.filter((x) => x.campaign_id === c.campaign_id);
      const budget = sum(mine, (x) => x.budget_usd), held = sum(mine, (x) => x.unallocated_usd);
      return h('a', { class: 'panel', href: `#/campaigns/${c.campaign_id}` },
        h('span', { class: 'label' }, c.brand), h('h2', { style: 'margin:8px 0 14px' }, c.title),
        h('div', { class: 'row' }, chip(`${c.ads.length} creatives`, 'info'), chip(`${c.cases.length} requests`)),
        h('div', { class: 'progress' }, h('div', { style: `width:${budget ? 100 * (budget - held) / budget : 0}%` })),
        h('div', { class: 'row between muted' }, h('span', null, `${usd(budget - held)} funded`), h('span', null, `${usd(held)} held`)));
    }))];
}

// ---------------------------------------------------------------- experiments
export async function experiments(get) {
  const data = await get('/insights');
  const filter = { brand: '', status: '', page: 1 };
  const out = h('div');
  const set = (k, v) => { filter[k] = v; if (k !== 'page') filter.page = 1; draw(); };
  function draw() {
    const rows = data.comparisons.filter((c) => (!filter.brand || c.brand === filter.brand) && (!filter.status || c.status === filter.status));
    const pages = Math.max(1, Math.ceil(rows.length / 12));
    out.replaceChildren(
      h('div', { class: 'grid cards', style: 'grid-template-columns:repeat(auto-fill,minmax(360px,1fr))' }, rows.slice((filter.page - 1) * 12, filter.page * 12).map((c) => h('a', { class: 'panel', href: `#/cases/${c.case_id}` },
        h('div', { class: 'row between' }, chip(c.status, c.status === 'analyzed' ? 'info' : 'warn'), h('span', { class: 'label' }, `${c.brand} · ${c.case_id}`)),
        h('div', { class: 'row', style: 'margin:14px 0' }, c.arms.map((a, i) => [i ? h('span', { class: 'muted' }, 'vs') : null, h('b', null, a)])),
        h('p', { class: 'muted' }, c.finding || c.decision_rule || ''),
        h('div', { class: 'row' }, chip(`varies: ${c.varied.join(', ')}`), c.estimated_cost_usd != null ? chip(`${usd(c.estimated_cost_usd)} of ${usd(c.available_for_test_usd)}`, c.fits_budget ? 'good' : 'bad') : null)))),
      rows.length ? '' : panel(null, h('div', { class: 'empty' }, 'No comparison matches these filters.')),
      h('div', { class: 'row', style: 'justify-content:flex-end' },
        h('button', { class: 'btn ghost small', disabled: filter.page <= 1, onclick: () => set('page', filter.page - 1) }, 'Previous'),
        h('span', { class: 'muted' }, `Page ${filter.page} of ${pages}`),
        h('button', { class: 'btn ghost small', disabled: filter.page >= pages, onclick: () => set('page', filter.page + 1) }, 'Next')));
  }
  draw();
  const c = data.comparisons, priced = c.filter((x) => x.estimated_cost_usd != null);
  return [
    head('Experiments', 'Completed A/B results the agent relied on, and tests it proposes where evidence is missing.',
      brandFilter(c, '', (v) => set('brand', v)),
      field('Type', h('select', { onchange: (e) => set('status', e.target.value) }, option('', 'All'), option('analyzed'), option('proposed')))),
    stats(kpi('Completed tests read', int(c.filter((x) => x.status === 'analyzed').length), 'both arms reported', 'CircleCheck'),
      kpi('Tests proposed', int(c.filter((x) => x.status === 'proposed').length), 'held fixed and decision rule stated', 'FlaskConical'),
      kpi('Priced proposals', int(priced.length), `${priced.filter((x) => x.fits_budget).length} fit the leftover budget`, 'Calculator'),
      kpi('Creative notes', int(data.creative.length), 'keep, edit or make', 'Palette')),
    out,
  ];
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
        /^case_\d+$/.test(c) ? h('a', { href: `#/cases/${c}` }, c) : /^(PASS|WARN|FAIL)$/.test(c) ? verdictChip(c) : plain(c)))))));
    } else if (l.startsWith('#')) out.push(h('h3', { style: 'margin:18px 0 8px' }, plain(l.replace(/^#+\s*/, ''))));
    else if (l.trim()) out.push(h('p', { class: 'muted' }, plain(l.replace(/^- /, '• '))));
  }
  return out;
}

export async function evaluation(get) {
  const [r, { items }] = await Promise.all([api('/reports'), get('/published')]);
  const count = (v) => items.filter((x) => x.verdict === v).length;
  const none = () => h('div', { class: 'empty' }, 'Not generated yet. Run: python code/evaluation/main.py');
  const flagged = items.filter((x) => x.verdict && x.verdict !== 'PASS');
  return [head('Evaluation', 'An independent checker re-reads the raw data with its own SQL and arithmetic and judges every request.'),
    stats(kpi('Pass', int(count('PASS')), 'evidence, reasoning and decision hold', 'CircleCheck'),
      kpi('Warn', int(count('WARN')), 'needs a human look', 'TriangleAlert'),
      kpi('Fail', int(count('FAIL')), 'breaks a limit or cites wrong evidence', 'CircleX'),
      kpi('Requests rated', int(count('PASS') + count('WARN') + count('FAIL')), `of ${items.length}`, 'ListChecks')),
    card('Needs review', 'TriangleAlert', null, flagged.length ? table(['Case', 'Verdict', 'Question'], flagged.map((x) => h('tr', null,
      h('td', null, h('a', { href: `#/cases/${x.case_id}` }, x.case_id)), h('td', null, verdictChip(x.verdict)), h('td', null, x.question)))) : h('div', { class: 'empty' }, 'Nothing flagged.')),
    card('Token usage and cost', 'Coins', null, r.usage_report ? markdown(r.usage_report) : none()),
    card('Full evaluator report', 'FileText', null, r.evaluation ? h('details', null, h('summary', null, 'Show every verdict'), markdown(r.evaluation)) : none())];
}
