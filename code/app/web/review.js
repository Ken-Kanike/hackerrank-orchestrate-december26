// Human review of the model's artwork verdicts. Marks stay in this browser and can be exported.
import { h, api, head, panel, chip, icon } from './ui.js';
import { download } from './files.js';

const STORE = 'allocationDesk.reviews';
const load = () => { try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch { return {}; } };

export async function reviewPage() {
  const items = await api('/verdicts');
  const marks = load(), count = h('span');
  const tally = () => count.replaceChildren(chip(`${Object.keys(marks).length} of ${items.length} reviewed`, 'info'),
    ' ', chip(`${Object.values(marks).filter((v) => v === 'disagree').length} disputed`, 'warn'));
  const row = (v) => {
    const state = h('span');
    const show = () => state.replaceChildren(marks[v.key] ? chip(marks[v.key], marks[v.key] === 'agree' ? 'good' : 'bad') : chip('not reviewed'));
    const mark = (m) => h('button', { class: 'btn ghost small', onclick: () => { marks[v.key] = m; localStorage.setItem(STORE, JSON.stringify(marks)); show(); tally(); } }, m === 'agree' ? 'Agree' : 'Disagree');
    show();
    return panel(`${v.ad_id} · ${v.brand}`,
      h('div', { class: 'media' }, v.media.map((m) => h('figure', null, h(m.video ? 'video' : 'img', { src: `/api/media/${encodeURIComponent(v.ad_id)}/${m.index}`, controls: m.video, preload: 'none', loading: 'lazy', alt: v.ad_id })))),
      h('p', { style: 'margin-top:10px' }, h('b', null, 'Rule: '), v.rule),
      h('p', null, chip(v.complies === true ? 'model: may run' : v.complies === false ? 'model: may not run' : 'model: unsure', v.complies ? 'good' : 'warn'), ' ', v.evidence),
      h('div', { class: 'row' }, mark('agree'), mark('disagree'), state));
  };
  tally();
  return [head('Artwork review', 'A person checks each model verdict. Marks stay in this browser and do not change the published plans.',
    count, h('button', { class: 'btn ghost', onclick: () => download('artwork_review.json', JSON.stringify(marks, null, 2), 'application/json') }, icon('Download'), 'Export marks')),
  ...items.map(row)];
}
