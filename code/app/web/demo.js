// Demo data built from the released dataset, so nobody has to prepare a file to try the batch or custom panels.
import { h, api, toast, panel, card, chip, table, usd } from './ui.js';
import { reportFor } from './report.js';
import { CSV_COLUMNS, download } from './files.js';

const LIMIT = 20;
const rand = (low, high) => low + Math.random() * (high - low);
const pick = (list) => list[Math.floor(Math.random() * list.length)];

/** Three new placements with made-up results near this case's real ones: a strong one, one over the limit, one thin. */
export function demoPlacements(template) {
  const real = template.deliveries.filter((d) => d.spend_usd > 0 && d.outcomes > 0 && d.denominator > 0);
  const base = real.length ? pick(real) : { spend_usd: 500, outcomes: 100, denominator: 1000 };
  const cpo = base.spend_usd / base.outcomes, limit = Number(template.request.secondary_limit_pct);
  const ceiling = template.request.secondary_operator.startsWith('<');
  const rate = (good) => Math.min(100, Math.max(0, good === ceiling ? limit * 0.5 : Math.max(limit * 1.3, limit + 2)));
  const ad = base.ad_id || pick(template.ads); // an ad with real results, so its value terms apply
  const row = (region, cost, outcomes, denominator, good) => ({ ad_id: ad, region, max_spend_usd: Math.round(Number(template.request.budget_usd) * rand(0.4, 0.8)),
    spend_usd: Math.round(cost * outcomes), outcomes, numerator: Math.round(denominator * rate(good) / 100), denominator });
  const many = Math.max(40, Math.round(base.outcomes * rand(0.8, 1.2)));
  return [row('Demo North', cpo * rand(0.7, 0.85), many, many * 8, true),
    row('Demo South', cpo * rand(0.5, 0.65), many, many * 8, false),
    row('Demo East', cpo * rand(0.6, 0.8), 6, 20, true)];
}

export const placementsCsv = (rows) => [CSV_COLUMNS.join(','), ...rows.map((r) => CSV_COLUMNS.map((c) => r[c] ?? '').join(','))].join('\n') + '\n';

export function demoButtons(template, base, load) {
  let rows = null;
  const make = () => (rows ||= demoPlacements(template));
  return h('div', { class: 'row', style: 'margin-top:10px' },
    h('button', { class: 'btn small', disabled: !template.ads.length, onclick: () => { rows = null; load(`demo_${base}.csv`, placementsCsv(make())); } }, 'Load demo data'),
    h('button', { class: 'btn ghost small', disabled: !template.ads.length, onclick: () => download(`demo_${base}.csv`, placementsCsv(make()), 'text/csv') }, 'Download demo CSV'),
    h('small', { class: 'sub' }, 'Random placements built from this case’s real results.'));
}

/** Answers for up to 20 cases, one after another. Rules only: no token, no key, nothing saved. */
export function batchPreview(input, scoredIds) {
  const out = h('div'), detail = h('div');
  const sample = () => [...scoredIds].sort(() => Math.random() - 0.5).slice(0, 8);
  const ids = () => [...new Set(input.value.split(/[\s,]+/).filter(Boolean))];
  async function run(e) {
    const button = e.currentTarget;
    if (!ids().length) input.value = sample().join(',');
    const list = ids();
    if (list.length > LIMIT) toast(`Showing the first ${LIMIT} cases.`);
    button.disabled = true;
    detail.replaceChildren();
    const rows = [];
    for (const id of list.slice(0, LIMIT)) {
      const open = () => api(`/cases/${encodeURIComponent(id)}`).then(({ request: r }) => {
        detail.replaceChildren(h('h2', null, id), h('p', { class: 'quote' }, r.question), reportFor(id, r.budget_usd, r.secondary_limit_pct));
        detail.scrollIntoView({ behavior: 'smooth' });
      }).catch((err) => toast(err.message));
      try {
        const r = await api(`/report/${encodeURIComponent(id)}`);
        const invest = r.cards.filter((c) => c.status === 'invest');
        rows.push(h('tr', null, h('td', null, id), h('td', null, r.headline),
          h('td', null, invest.length ? invest.map((c) => h('div', null, chip(`${c.ad} ${usd(c.amount_usd)}`, 'good'))) : chip('hold', 'warn')),
          h('td', null, h('div', { class: 'row' }, h('button', { class: 'btn ghost small', onclick: open }, 'Read answer'),
            h('a', { class: 'btn ghost small', href: `#/console/case/${id}` }, 'Run live')))));
      } catch (err) { rows.push(h('tr', null, h('td', null, id), h('td', null, err.message), h('td'), h('td'))); }
      out.replaceChildren(panel(`Answers for ${rows.length} of ${Math.min(list.length, LIMIT)} cases`, table(['Case', 'Answer', 'Invest', ''], rows)));
    }
    button.disabled = false;
  }
  return card('Try a batch', 'FlaskConical', chip('no token needed', 'good'),
    h('p', { class: 'muted' }, 'Load a random demo set, or type or upload your own case IDs above, then see each answer.'),
    h('div', { class: 'row' },
      h('button', { class: 'btn ghost', onclick: () => { input.value = sample().join(','); toast('8 random cases loaded.'); } }, 'Load demo set'),
      h('button', { class: 'btn ghost', onclick: () => download('demo_cases.csv', `case_id\n${(ids().length ? ids() : sample()).join('\n')}\n`, 'text/csv') }, 'Download demo CSV'),
      h('button', { class: 'btn', onclick: run }, 'Show answers')),
    out, detail);
}
