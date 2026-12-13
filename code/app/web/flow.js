// n8n-style canvas for the agent graph: draggable nodes, pan, zoom, live status on nodes and links.
import { h, s } from './ui.js';

const W = 184, H = 58, GX = 44, GY = 22;
const KINDS = { io: ['IO', 'var(--sky)'], fact: ['DB', 'var(--mint)'], decision: ['IF', 'var(--primary)'], ai: ['AI', 'var(--violet)'], guard: ['OK', 'var(--coral)'] };

export function flowCanvas(workflow, onPick) {
  const levels = [];
  for (const n of workflow.nodes) (levels[n.level] ||= []).push(n);
  // Two rows of levels, so the whole graph stays readable on a laptop screen.
  const perRow = Math.ceil(levels.length / 2);
  const tall = (list) => Math.max(...list.map((l) => l.length)) * (H + GY);
  const rows = [levels.slice(0, perRow), levels.slice(perRow)];
  const home = {}, pos = {}, nodes = {};
  rows.forEach((row, r) => row.forEach((l, x) => l.forEach((n, y) => {
    home[n.name] = [x * (W + GX), (r ? tall(rows[0]) + 50 : 0) + (tall(row) - l.length * (H + GY)) / 2 + y * (H + GY)];
  })));

  const svg = s('svg', { width: 1, height: 1 });
  // Draw a link only when no longer path already joins the two nodes; the inspector lists every input.
  const next = {};
  for (const e of workflow.edges) (next[e.from] ||= []).push(e.to);
  const reaches = (a, b, seen = new Set()) => (next[a] || []).some((n) => n === b || (!seen.has(n) && seen.add(n) && reaches(n, b, seen)));
  const direct = workflow.edges.filter((e) => !next[e.from].some((n) => n !== e.to && reaches(n, e.to)));
  const edges = direct.map((e) => { const path = s('path', { class: 'edge' }); svg.append(path); return { ...e, path }; });
  const plane = h('div', { class: 'plane' }, svg);
  const view = { x: 0, y: 0, k: 1 };
  const apply = () => { plane.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.k})`; };

  function place(name, x, y) {
    pos[name] = [x, y];
    nodes[name].el.style.left = `${x}px`;
    nodes[name].el.style.top = `${y}px`;
    for (const e of edges) {
      if (e.from !== name && e.to !== name) continue;
      const a = pos[e.from], b = pos[e.to];
      if (!a || !b) continue;
      const x1 = a[0] + W, y1 = a[1] + H / 2, x2 = b[0], y2 = b[1] + H / 2;
      // A link back to the left (the row wrap) leaves and arrives level, then crosses between the rows.
      const d = x2 >= x1 ? `C${(x1 + x2) / 2} ${y1} ${(x1 + x2) / 2} ${y2} ${x2} ${y2}`
        : `C${x1 + 70} ${y1} ${x1 + 70} ${(y1 + y2) / 2} ${(x1 + x2) / 2} ${(y1 + y2) / 2}S${x2 - 70} ${y2} ${x2} ${y2}`;
      e.path.setAttribute('d', `M${x1} ${y1}${d}`);
    }
  }

  for (const n of workflow.nodes) {
    const [glyph, tone] = KINDS[n.kind] || ['•', 'var(--mute)'];
    const meta = h('small', null, n.kind);
    const el = h('button', { type: 'button', class: 'node', style: `--tone:${tone}`, title: `needs: ${n.requires.join(', ')} | gives: ${n.provides}` },
      h('i', null, glyph), h('span', null, h('b', null, n.name.replaceAll('_', ' ')), meta));
    nodes[n.name] = { el, meta, kind: n.kind };
    plane.append(el);
    el.addEventListener('keydown', (e) => { if (e.key === 'Enter') onPick(n.name); });
  }

  const el = h('div', { class: 'canvas' }, plane);
  function zoom(factor, cx = el.clientWidth / 2, cy = el.clientHeight / 2) {
    const k = Math.min(2, Math.max(.25, view.k * factor));
    view.x = cx - (cx - view.x) * k / view.k;
    view.y = cy - (cy - view.y) * k / view.k;
    view.k = k;
    apply();
  }
  function fit() {
    const xs = Object.values(pos).map((p) => p[0]), ys = Object.values(pos).map((p) => p[1]);
    const w = Math.max(...xs) - Math.min(...xs) + W + 50, ht = Math.max(...ys) - Math.min(...ys) + H + 80;
    view.k = Math.min(1, Math.max(.45, Math.min(el.clientWidth / w, el.clientHeight / ht))) || 1;
    view.x = (w * view.k < el.clientWidth ? (el.clientWidth - w * view.k) / 2 : 0) + (25 - Math.min(...xs)) * view.k;
    view.y = (el.clientHeight - ht * view.k) / 2 + (30 - Math.min(...ys)) * view.k;
    apply();
  }

  let drag = null;
  el.addEventListener('pointerdown', (e) => {
    if (e.target.closest('.tools')) return;
    const node = e.target.closest('.node');
    const name = node && Object.keys(nodes).find((k) => nodes[k].el === node);
    drag = { name, x: e.clientX, y: e.clientY, from: name ? [...pos[name]] : [view.x, view.y], moved: false };
    el.setPointerCapture(e.pointerId);
  });
  el.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 4) drag.moved = true;
    if (!drag.moved) return;
    if (drag.name) place(drag.name, drag.from[0] + dx / view.k, drag.from[1] + dy / view.k);
    else { view.x = drag.from[0] + dx; view.y = drag.from[1] + dy; apply(); }
  });
  el.addEventListener('pointerup', () => { if (drag?.name && !drag.moved) onPick(drag.name); drag = null; });
  el.addEventListener('wheel', (e) => {
    if (!e.ctrlKey && !e.metaKey) return; // plain wheel keeps scrolling the page
    e.preventDefault();
    const box = el.getBoundingClientRect();
    zoom(e.deltaY < 0 ? 1.12 : .89, e.clientX - box.left, e.clientY - box.top);
  }, { passive: false });

  const layout = () => { for (const n of workflow.nodes) place(n.name, ...home[n.name]); };
  const tool = (label, title, run) => h('button', { type: 'button', class: 'btn ghost small', title, onclick: run }, label);
  el.append(h('div', { class: 'tools' }, tool('−', 'Zoom out', () => zoom(.8)), tool('+', 'Zoom in (or Ctrl + wheel)', () => zoom(1.25)),
    tool('Fit', 'Fit to view', fit), tool('Tidy', 'Restore layout', () => { layout(); fit(); })),
  h('div', { class: 'legend' }, Object.entries(KINDS).map(([kind, [, tone]]) => h('span', { class: 'chip', style: `color:${tone}` }, kind))));
  layout();
  requestAnimationFrame(fit);

  return {
    el, fit,
    set(name, state, note) {
      const n = nodes[name];
      if (!n) return;
      n.el.className = `node ${state}`;
      n.meta.textContent = note ? `${n.kind} · ${note}` : n.kind;
      for (const e of edges) if (e.to === name) {
        e.path.classList.toggle('hot', state === 'running');
        e.path.classList.toggle('done', state === 'ok' || state === 'fallback');
      }
    },
    pick(name) { for (const [k, v] of Object.entries(nodes)) v.el.classList.toggle('picked', k === name); },
    reset() { for (const n of workflow.nodes) this.set(n.name, ''); },
  };
}
