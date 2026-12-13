// Landing page. The 3D robot is the interactive Spline scene used by 21st.dev's "Spline Scene" component,
// loaded with the Spline runtime (served from /vendor) instead of its React wrapper.
import { h, icon, usd, int, panel } from './ui.js';

const SCENE = 'https://prod.spline.design/kZDDjO5HuC9GJUM2/scene.splinecode';

const FEATURES = [
  ['FileSearch', 'Retrieve', 'The client brief, the placements it may use, and every report dated on or before the cutoff.', '#/campaigns'],
  ['Eye', 'Inspect', 'Copy, images and video windows are checked against signed placement rules.', '#/campaigns'],
  ['Scale', 'Allocate', 'Each ad and placement passes gates, then money goes to the best performer within every cap.', '#/console'],
  ['FlaskConical', 'Experiment', 'Completed A/B results are read honestly; missing evidence becomes a costed test.', '#/experiments'],
  ['ShieldCheck', 'Validate', 'Output contract, budget reconciliation and an independent evaluator on all requests.', '#/evaluation'],
  ['Waypoints', 'Trace', 'Every lookup, decision and number can be followed back to a source record.', '#/cases'],
];

function scene(stage) {
  const canvas = h('canvas', { 'aria-label': 'Interactive 3D robot that follows your pointer' });
  const note = h('div', { class: 'note' }, 'Loading 3D scene…');
  stage.append(canvas, note);
  let app, gone = false;
  import('./vendor/spline/runtime.js').then(async ({ Application }) => {
    if (gone) return;
    app = new Application(canvas, { wasmPath: '/vendor/spline' });
    await app.load(SCENE);
    app.setBackgroundColor?.('transparent');
    note.remove();
  }).catch(() => { note.textContent = 'The 3D scene needs an internet connection and WebGL.'; });
  return () => { gone = true; app?.dispose(); };
}

export async function home(get) {
  const [{ items }, meta] = await Promise.all([get('/published'), get('/meta')]);
  const passed = items.filter((x) => x.verdict === 'PASS').length;
  const budget = items.reduce((a, x) => a + x.budget_usd, 0), held = items.reduce((a, x) => a + x.unallocated_usd, 0);
  const stage = h('div', { class: 'stage' });
  const figure = (value, label) => h('div', null, h('strong', null, value), h('span', { class: 'label' }, label));
  const nodes = [
    h('section', { class: 'hero' },
      h('div', null,
        h('span', { class: 'tag' }, h('i'), 'Campaign allocation agent'),
        h('h1', { class: 'display' }, 'Every ad dollar,', h('em', null, 'argued from evidence.')),
        h('p', { class: 'lead' }, `An agent that reads a marketing request, gathers what was known at the cutoff, and says which ad to fund, where, and why. ${int(meta.counts.scored_requests)} requests answered and traceable.`),
        h('div', { class: 'row' },
          h('a', { class: 'btn big', href: '#/console' }, 'Give the agent a task', icon('ArrowRight')),
          h('a', { class: 'btn ghost big', href: '#/analytics' }, 'See the analytics'))),
      stage),
    h('div', { class: 'figures' }, figure(usd(budget - held), 'allocated'), figure(usd(held), 'held back for lack of evidence'),
      figure(`${passed}/${items.length}`, 'pass the evaluator'), figure(int(meta.counts.deliveries), 'delivery records read')),
    h('section', { class: 'section' }, h('span', { class: 'label' }, 'What the agent does'),
      h('h2', null, 'From a client question to a plan you can defend.'),
      h('div', { class: 'grid cards' }, FEATURES.map(([ico, title, text, href]) =>
        h('a', { class: 'panel feature', href }, icon(ico), h('h2', null, title), h('p', { class: 'muted' }, text))))),
    panel(null, h('div', { class: 'row between' }, h('div', null, h('h2', null, 'Watch it work on a real request'),
      h('p', { class: 'muted' }, 'Case 36: a budget split with a fulfilment limit.')), h('a', { class: 'btn', href: '#/console/case/case_36' }, 'Run case 36'))),
  ];
  let stop = () => {};
  return { nodes, start: () => { stop = scene(stage); }, stop: () => stop() };
}
