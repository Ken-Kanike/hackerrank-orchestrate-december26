// Landing page. The 3D scene is plain canvas: a sphere of "evidence points" with two glowing orbit bands.
import { h, api, usd, int, panel } from './ui.js';

function scene(canvas) {
  const ctx = canvas.getContext('2d');
  const N = 520, golden = Math.PI * (3 - Math.sqrt(5));
  const points = Array.from({ length: N }, (_, i) => {
    const y = 1 - 2 * (i + .5) / N, r = Math.sqrt(1 - y * y), a = i * golden;
    return [Math.cos(a) * r, y, Math.sin(a) * r];
  });
  const ring = (radius, tilt) => Array.from({ length: 240 }, (_, i) => {
    const a = i / 240 * 2 * Math.PI;
    return [Math.cos(a) * radius, Math.sin(a) * radius * Math.sin(tilt), Math.sin(a) * radius * Math.cos(tilt)];
  });
  const rings = [ring(1.32, .38), ring(1.55, -.75)];
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let frame, mx = 0, my = 0;
  const move = (e) => { mx = e.clientX / innerWidth - .5; my = e.clientY / innerHeight - .5; };
  addEventListener('pointermove', move);

  function draw(t) {
    const w = canvas.clientWidth, ht = canvas.clientHeight, dpr = Math.min(devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(ht * dpr); }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, ht);
    const R = Math.min(w, ht) * .25, cx = w / 2, cy = ht / 2;
    const spin = t / 5200 + mx * .9, tilt = .32 + my * .6;
    const project = ([x, y, z]) => {
      const X = x * Math.cos(spin) + z * Math.sin(spin), Z0 = z * Math.cos(spin) - x * Math.sin(spin);
      const Y = y * Math.cos(tilt) - Z0 * Math.sin(tilt), Z = y * Math.sin(tilt) + Z0 * Math.cos(tilt);
      const k = 3.4 / (3.4 - Z);
      return [cx + X * R * k, cy + Y * R * k, Z, k];
    };
    const glow = ctx.createRadialGradient(cx + R * .4, cy - R * .3, 0, cx, cy, R * 1.25);
    glow.addColorStop(0, 'rgba(255,168,60,.55)');
    glow.addColorStop(.6, 'rgba(200,90,10,.16)');
    glow.addColorStop(1, 'rgba(200,90,10,0)');
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, w, ht);
    const light = document.documentElement.dataset.theme === 'light';
    for (const p of points) {
      const [x, y, z, k] = project(p);
      const near = (z + 1) / 2;
      ctx.fillStyle = `hsla(${22 + near * 20},95%,${light ? 30 + near * 22 : 38 + near * 34}%,${.15 + near * .85})`;
      ctx.beginPath();
      ctx.arc(x, y, (.6 + near * 1.9) * k, 0, 7);
      ctx.fill();
    }
    rings.forEach((r, n) => {
      r.forEach((p, i) => {
        const [x, y, z] = project(p);
        const pulse = (i / 240 + (n ? -1 : 1) * t / 4200 % 1 + 2) % 1;
        ctx.fillStyle = `rgba(255,${130 + pulse * 100 | 0},40,${(.12 + .88 * pulse ** 6) * (z < 0 ? .45 : 1)})`;
        ctx.fillRect(x - 1, y - 1, 2 + pulse ** 8 * 3, 2 + pulse ** 8 * 3);
      });
    });
    if (!still) frame = requestAnimationFrame(draw);
  }
  frame = requestAnimationFrame(draw);
  return () => { cancelAnimationFrame(frame); removeEventListener('pointermove', move); };
}

const STEPS = [
  ['Read', 'Parse the question: budget, goal, limits and special conditions, each tied to a quote.'],
  ['Gather', 'Pull placements, deliveries, outcomes and caps. Reports after the cutoff date are ignored.'],
  ['Decide', 'Gate every ad and placement, then fund the best ones in order within every cap.'],
  ['Prove', 'Cite records, write the rationale and check the row against the output contract.'],
];
const LAYERS = [
  ['Interface', 'Dashboard, agent canvas, sandbox and batch screens in the browser'],
  ['Transport', 'FastAPI: REST for data, WebSockets for live execution events'],
  ['Agent graph', '18 traced nodes: readers, facts, policy, creative, comparisons, writer, validator'],
  ['Evidence', 'Read-only SQLite and CSV repository, campaign briefs and ad media'],
  ['Models', 'Optional Groq and Gemini calls; every returned number is verified'],
];

export async function home(get) {
  const [{ items }, meta] = await Promise.all([get('/published'), get('/meta')]);
  const passed = items.filter((x) => x.verdict === 'PASS').length;
  const rate = items.length ? 100 * passed / items.length : 0;
  const budget = items.reduce((a, x) => a + x.budget_usd, 0), held = items.reduce((a, x) => a + x.unallocated_usd, 0);
  const canvas = h('canvas', { 'aria-hidden': 'true' });
  const nodes = [
    h('section', { class: 'hero' }, canvas,
      h('div', null,
        h('span', { class: 'eyebrow' }, '✦ Campaign budget agent'),
        h('h1', { class: 'headline' }, h('span', null, 'Budgets'), h('span', null, 'decided by'), h('span', null, 'evidence')),
        h('p', { class: 'lead' }, `An agent that reads each marketing request, checks what was known at the cutoff, and moves every dollar with a receipt. ${int(meta.counts.scored_requests)} requests, one traceable answer each.`),
        h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/workflow/case_36' }, 'Watch it think'),
          h('a', { class: 'btn ghost', href: '#/sandbox' }, 'Bring your own data'), h('a', { class: 'btn ghost', href: '#/overview' }, 'Open dashboard'))),
      h('div', { class: 'float' },
        panel(null, h('h3', null, 'Evaluator pass rate'), h('div', { class: 'orb', style: `--p:${rate}` }, `${Math.floor(rate)}%`),
          h('p', { class: 'center sub' }, `${passed} of ${items.length} cases`)),
        panel(null, h('h3', null, 'Budget allocated'), h('div', { class: 'big' }, usd(budget - held)), h('p', { class: 'sub' }, `${usd(held)} held back: no evidence`)),
        panel(null, h('h3', null, 'Ad media on file'), h('div', { class: 'big' }, int(meta.counts.media_files)), h('p', { class: 'sub' }, `${int(meta.counts.deliveries)} deliveries across ${int(meta.counts.ads)} ads`)))),
    h('section', { class: 'section' }, h('h2', null, 'How a request becomes money'),
      h('div', { class: 'bento' }, STEPS.map(([title, text], i) => panel(null, h('span', { class: 'num-badge' }, i + 1), h('h2', null, title), h('p', { class: 'sub' }, text))))),
    h('section', { class: 'section' }, h('h2', null, 'System architecture'),
      h('div', { class: 'arch' }, LAYERS.flatMap(([name, text], i) => [i ? h('i') : null, h('div', null, h('small', null, name), h('span', null, text))])),
      h('p', { style: 'margin-top:14px' }, h('a', { href: '#/workflow' }, 'Open the live agent graph →'))),
  ];
  let stopScene = () => {};
  return { nodes, start: () => { stopScene = scene(canvas); }, stop: () => stopScene() };
}
