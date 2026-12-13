// Landing page: the Eternal ARC hero with the headline over it, then what the agent does.
import { h, icon, usd, int, table, verdictChip } from './ui.js';
import { SCENE_URL } from './scene.js';
import { animate } from './motion.js';
import { reveal } from './reveal.js';
import { dotMark } from './dotmark.js';

const FEATURES = [
  ['FileSearch', 'Retrieve', 'The client brief, the placements it may use, and every report dated on or before the cutoff.', '#/campaigns'],
  ['Eye', 'Inspect', 'Copy, images and video windows are checked against signed placement rules.', '#/campaigns'],
  ['Scale', 'Allocate', 'Each ad and placement passes gates, then money goes to the best performer within every cap.', '#/console'],
  ['FlaskConical', 'Experiment', 'Completed A/B results are read honestly; missing evidence becomes a costed test.', '#/experiments'],
  ['ShieldCheck', 'Validate', 'Output contract, budget reconciliation and an independent evaluator on all requests.', '#/evaluation'],
  ['Waypoints', 'Trace', 'Every lookup, decision and number can be followed back to a source record.', '#/cases'],
];

// The picture is the Spline render of the "Eternal ARC" frame. As in that design, a glow follows the
// cursor and a press turns it green.
function scene(hero, stage) {
  const picture = h('img', { class: 'arc', src: '/vendor/arc.jpg', alt: '' });
  stage.append(picture, h('div', { class: 'tint' }), h('div', { class: 'glow' }));
  let app, gone = false;
  const halt = animate(hero, stage, picture);
  hero.addEventListener('pointerdown', (e) => { if (!e.target.closest('a,button')) hero.classList.toggle('lit'); });
  if (SCENE_URL.startsWith('https://my.spline.design/')) {
    // A "Public URL" export is a whole page: frame it, and drop the picture once it has loaded.
    stage.append(h('iframe', { src: SCENE_URL, title: 'Interactive 3D scene', onload: () => picture.remove() }));
  } else if (SCENE_URL) {
    const canvas = h('canvas', { 'aria-label': 'Interactive 3D scene' });
    stage.append(canvas);
    import('./vendor/spline/runtime.js').then(async ({ Application }) => {
      if (gone) return;
      app = new Application(canvas, { wasmPath: '/vendor/spline' });
      await app.load(SCENE_URL);
      picture.remove();
    }).catch(() => canvas.remove()); // keep the picture
  }
  return () => { gone = true; halt(); app?.dispose(); };
}

const GITHUB = 'https://github.com/Ken-Kanike';
const REPO = `${GITHUB}/hackerrank-orchestrate-december26`;

function footer() {
  const out = (href, text) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text);
  const column = (title, ...links) => h('div', null, h('h3', null, title), ...links);
  return h('footer', { class: 'foot' },
    dotMark(),
    column('Allocation Desk', h('p', null, 'A campaign budget agent that shows its proof. Built for HackerRank Orchestrate, December 2026, on synthetic data.')),
    column('Product', h('a', { href: '#/console' }, 'Agent console'), h('a', { href: '#/evaluation' }, 'Evaluation'), h('a', { href: '#/keys' }, 'Your API keys')),
    column('Junaid Shaikh', out(GITHUB, 'GitHub: Ken-Kanike'), out(REPO, 'Source code'), h('a', { href: '/LICENSE.txt', target: '_blank' }, 'MIT License')),
    h('div', { class: 'legal' }, h('span', null, '© 2026 Junaid Shaikh. Released under the MIT License.'), h('span', null, 'Recommendations only: no money is moved.')));
}

export async function home(get) {
  const [{ items }, meta] = await Promise.all([get('/published'), get('/meta')]);
  const passed = items.filter((x) => x.verdict === 'PASS').length;
  const budget = items.reduce((a, x) => a + x.budget_usd, 0), held = items.reduce((a, x) => a + x.unallocated_usd, 0);
  const largest = [...items].sort((a, b) => b.budget_usd - a.budget_usd).slice(0, 6);
  const stage = h('div', { class: 'stage' });
  const figure = (value, label) => h('div', null, h('strong', null, value), h('span', { class: 'label' }, label));
  const section = (label, title, ...kids) => h('section', { class: 'section' }, h('span', { class: 'label' }, label), h('h2', null, title), ...kids);
  const spec = (name, text, value, unit) => h('div', { class: 'spec' }, h('h3', null, name), h('p', { class: 'muted' }, text), figure(value, unit));
  const down = () => below.scrollIntoView({ behavior: 'smooth' });
  const below = h('div', { class: 'below' },
    h('div', { class: 'figures' }, figure(usd(budget - held), 'allocated'), figure(usd(held), 'held back for lack of evidence'),
      figure(`${passed}/${items.length}`, 'pass the evaluator'), figure(int(meta.counts.deliveries), 'delivery records read')),
    h('section', { class: 'section specs' },
      spec('01 / Evidence', 'Only reports dated on or before the cutoff of a request count, and each claim cites its records.',
        int(meta.counts.outcome_reports), 'outcome reports'),
      spec('02 / Limits', 'Primary metric, secondary limit, remaining budget and placement rules are checked before money moves.',
        int(meta.counts.ad_limits), 'ad limits'),
      spec('03 / Proof', 'When no completed comparison answers the question, the plan proposes a costed test instead of guessing.',
        int(meta.counts.ab_comparisons), 'A/B comparisons')),
    section('How a request moves', 'Five steps, each one on the record',
      h('ol', { class: 'steps' }, [['Brief', 'Read the client, the question and the cutoff.'], ['Gather', 'Pull placements, deliveries and reports.'],
        ['Gate', 'Drop what breaks a rule or lacks evidence.'], ['Allocate', 'Fund the best performers within every cap.'],
        ['Check', 'An evaluator scores the finished record.']].map(([name, text]) => h('li', null, h('strong', null, name), h('p', { class: 'muted' }, text))))),
    section('What the agent does', 'From a client question to a plan you can defend',
      h('div', { class: 'grid cards' }, FEATURES.map(([ico, title, text, href]) =>
        h('a', { class: 'panel feature', href }, icon(ico), h('h2', null, title), h('p', { class: 'muted' }, text))))),
    section('Largest requests', 'Where the most money is at stake',
      h('div', { class: 'panel' }, table(['Case', 'Client', 'Question', 'Budget', 'Verdict'], largest.map((x) => h('tr', { class: 'link', onclick: () => { location.hash = `#/cases/${x.case_id}`; } },
        h('td', null, h('a', { href: `#/cases/${x.case_id}` }, x.case_id)), h('td', null, x.brand), h('td', null, h('div', { class: 'clamp', title: x.question }, x.question)),
        h('td', { class: 'num' }, usd(x.budget_usd)), h('td', null, verdictChip(x.verdict))))))),
    h('section', { class: 'closing' },
      h('h2', null, 'Every claim traces back to a record.'),
      h('p', null, 'Case 36: a budget split with a fulfilment limit.'),
      h('div', { class: 'row' }, h('a', { class: 'bracket', href: '#/console/case/case_36' }, 'Watch it run'),
        h('a', { class: 'bracket', href: '#/cases' }, 'Read all cases'))),
    footer());
  const hero = h('section', { class: 'hero' }, stage,
    h('div', { class: 'hero-copy' },
      h('h1', { class: 'display' }, 'Proof before spend.'),
      h('p', { class: 'lead' }, 'Every ad dollar argued from evidence.', h('br'), 'Which ad to fund, where to run it, and why.'),
      h('a', { class: 'bracket', href: '#/console' }, 'Give the agent a task')),
    h('button', { type: 'button', class: 'explore', onclick: down }, 'Explore the work ↓'),
    h('button', { type: 'button', class: 'orb', 'aria-label': 'Scroll down', onclick: down }));
  let stop = () => {}, unreveal = () => {};
  return { nodes: [hero, below], start: () => { stop = scene(hero, stage); unreveal = reveal(below); }, stop: () => { stop(); unreveal(); } };
}
