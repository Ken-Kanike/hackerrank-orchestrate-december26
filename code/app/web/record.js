// Renders one plan record (the output contract) and its trace. Shared by case detail, live engine and sandbox.
import { h, chip, usd, panel, bar, table } from './ui.js';

const place = (scope) => scope?.scope_id || '–';
const metric = (m) => m.value == null ? '–' : m.unit === 'percent' ? `${m.value}%` : m.unit === 'USD' ? usd(m.value) : String(m.value);
const words = (t) => String(t).replaceAll('_', ' ');

export const gallery = (ads) => h('div', { class: 'media' }, Object.values(ads || {}).flatMap((ad) => ad.media.map((m) => {
  const src = `/api/media/${encodeURIComponent(ad.ad_id)}/${m.index}`;
  return h('figure', null,
    m.video ? h('video', { src, controls: true, preload: 'metadata', muted: true }) : h('img', { src, alt: ad.copy || ad.ad_id, loading: 'lazy' }),
    h('figcaption', null, h('b', null, ad.ad_id), ' ', ad.brand, ad.cta ? ` · ${ad.cta}` : ''));
})));

export function gates(trace) {
  const d = trace.find((r) => r.type === 'node' && r.node === 'policy')?.output;
  if (!d) return null;
  const funded = Object.fromEntries(d.allocations.map((a) => [`${a[0]}@${a[1]}`, a]));
  const tone = (g) => /fail|ineligible|over|block|miss/.test(g) ? 'bad' : /pass|confirmed|^eligible/.test(g) ? 'good' : 'warn';
  return panel('Gate check per ad and placement', table(['Ad @ placement', 'Gates', 'Outcome'],
    Object.entries(d.gates).map(([k, list]) => h('tr', null, h('td', null, k),
      h('td', null, h('div', { class: 'row' }, list.map((g) => chip(words(g), tone(g))))),
      h('td', null, funded[k] ? chip(`funded ${usd(funded[k][2])} · bound by ${words(funded[k][3])}`, 'good') : chip('not funded'))))));
}

export function recordView(rec, budget, ads) {
  if (!rec) return panel('Plan', h('div', { class: 'empty' }, 'No published plan for this case. Use “Run live”.'));
  const total = budget ?? rec.allocations.reduce((a, x) => a + Number(x.allocation_usd), Number(rec.unallocated_budget_usd));
  return h('div', null,
    panel(`Allocation of ${usd(total)}`,
      rec.allocations.map((a) => bar(`${a.ad_variant_id} · ${place(a.scope)}`, a.allocation_usd, total, usd(a.allocation_usd), 'good')),
      bar('Unallocated', rec.unallocated_budget_usd, total, usd(rec.unallocated_budget_usd), 'mute'),
      h('p', { class: 'quote', style: 'margin-top:12px' }, rec.rationale)),
    rec.decision_metrics.length ? panel('Decision metrics', table(['Ad', 'Placement', 'Spend', 'Outcomes', 'Primary', 'Limit metric', 'Limit', 'Passes'],
      rec.decision_metrics.map((m) => h('tr', null, h('td', null, m.ad_variant_id), h('td', null, place(m.scope)),
        h('td', null, usd(m.spend_usd)), h('td', null, m.qualifying_outcomes ?? '–'),
        h('td', null, `${words(m.primary.name)}: ${metric(m.primary)} `, chip(m.primary.status, m.primary.status === 'confirmed' ? 'good' : 'warn')),
        h('td', null, `${words(m.secondary.name)}: ${metric(m.secondary)} `,
          m.secondary.numerator != null ? h('small', null, `(${m.secondary.numerator}/${m.secondary.denominator})`) : ''),
        h('td', null, `${m.secondary.operator} ${m.secondary.limit}%`),
        h('td', null, m.secondary.meets_limit === true ? chip('yes', 'good') : m.secondary.meets_limit === false ? chip('no', 'bad') : chip('unknown', 'warn')))))) : null,
    rec.comparisons.length ? panel('Comparisons', rec.comparisons.map((c) => h('div', { class: 'card' },
      h('div', { class: 'row' }, chip(c.status, c.status === 'analyzed' ? 'info' : 'warn'), h('b', null, c.comparison_id || 'proposed test'),
        h('span', null, c.arms.join(' vs ')),
        c.estimated_cost_usd != null ? chip(`cost ${usd(c.estimated_cost_usd)} of ${usd(c.available_for_test_usd)}`, c.fits_budget ? 'good' : 'bad') : null),
      h('p', null, c.finding || c.decision_rule || ''),
      h('small', null, `Varied: ${c.varied.join(', ')} · Held fixed: ${c.held_fixed.join(', ')}`)))) : null,
    rec.creative_recommendations.length ? panel('Creative advice', rec.creative_recommendations.map((c) => h('div', { class: 'card' },
      h('h3', null, `${c.ad_variant_id || 'New creative'} · ${c.element}`), h('p', null, c.proposed_change), c.reference ? chip(c.reference, 'info') : null))) : null,
    ads && Object.keys(ads).length ? panel('Ads in this case', gallery(ads)) : null,
    panel(`Evidence (${rec.evidence_refs.length} records)`, table(['Source', 'What it shows'],
      rec.evidence_refs.map((e) => h('tr', null, h('td', null, e.source_id), h('td', null, e.detail))))));
}

export function traceView(trace) {
  const nodes = trace.filter((r) => r.type === 'node');
  const logs = trace.filter((r) => r.type === 'decision_log').flatMap((r) => [...r.log, ...r.notes]);
  const tone = { ok: 'good', skipped: '', fallback: 'warn', error: 'bad' };
  return panel(`Agent trace (${nodes.length} steps)`,
    logs.length ? h('div', { class: 'card' }, h('h3', null, 'Decision log'), logs.map((l) => h('p', null, String(l)))) : null,
    nodes.map((n) => h('details', { class: 'step' },
      h('summary', null, h('b', null, n.node), h('span', null, chip(n.kind, n.kind === 'ai' ? 'ai' : '')),
        h('span', null, chip(n.status, tone[n.status])), h('span', null, `${n.ms} ms`)),
      h('pre', null, JSON.stringify(n.error ? { error: n.error, output: n.output } : n.output, null, 2)))));
}
