// The agent drawn as a chip with its tool modules wired to it. Read-only: it shows what is running.
import { h, s, icon } from './ui.js';

// [id, title, icon, graph nodes behind the module]. First four sit left of the chip, the rest right.
const MODULES = [
  ['request', 'Request reader', 'MessageSquareText', ['load_request', 'regex_reader', 'llm_reader', 'constraint_merge', 'family_router']],
  ['brief', 'Campaign brief', 'BookOpenText', ['load_brief']],
  ['data', 'Performance data', 'Database', ['note_interpreter', 'case_facts']],
  ['creative', 'Creative inspector', 'Eye', ['vision', 'creative']],
  ['policy', 'Allocation policy', 'Scale', ['policy']],
  ['compare', 'A/B comparisons', 'FlaskConical', ['comparisons']],
  ['write', 'Evidence and writer', 'FileText', ['evidence', 'template_writer', 'assemble_row', 'writer']],
  ['check', 'Validator', 'ShieldCheck', ['reviewer', 'validator']],
];
export const TOTAL_STEPS = MODULES.reduce((a, m) => a + m[3].length, 0);
const RANK = { error: 3, fallback: 2, ok: 1, skipped: 0 };

export function agentBoard(onPick) {
  const svg = s('svg', { viewBox: '0 0 1000 540', preserveAspectRatio: 'none', 'aria-hidden': 'true' });
  const count = h('strong', null, '0');
  const now = h('div', { class: 'now' }, 'Waiting for a task');
  const core = h('div', { class: 'core' }, h('span', { class: 'label' }, 'Agent core'), count, h('span', { class: 'label' }, 'steps'), now);
  const el = h('div', { class: 'board' }, svg);
  const modules = {}, byNode = {};

  MODULES.forEach(([id, title, ico, nodes], i) => {
    const left = i < 4, y = 70 + (i % 4) * 133;
    const x = left ? 270 : 730, cx = left ? 400 : 600, cy = 225 + (i % 4) * 30;
    const d = `M${x} ${y}C${(x + cx) / 2} ${y} ${(x + cx) / 2} ${cy} ${cx} ${cy}`;
    const trace = s('path', { class: 'trace', d }), pulse = s('path', { class: 'pulse', d });
    svg.append(trace, pulse);
    const sub = h('small', null, 'idle');
    const button = h('button', { type: 'button', class: 'module', style: `top:${y / 5.4}%;${left ? 'left' : 'right'}:2.5%`, onclick: () => onPick(id) },
      h('span', { class: 'ico' }, icon(ico)), h('span', null, h('b', null, title), sub), h('span', { class: 'led' }));
    el.append(button);
    modules[id] = { id, title, nodes, button, sub, trace, pulse, done: {}, lookups: 0, ms: 0 };
    for (const n of nodes) byNode[n] = modules[id];
  });
  el.append(core);

  function paint(m, running) {
    const states = Object.values(m.done);
    const state = running ? 'running' : states.length ? states.sort((a, b) => RANK[b] - RANK[a])[0] : '';
    m.button.classList.remove('running', 'ok', 'error', 'fallback');
    if (state) m.button.classList.add(state);
    m.pulse.classList.toggle('on', running);
    m.trace.classList.toggle('done', !running && states.length > 0);
    m.sub.textContent = running ? 'working…' : states.length
      ? `${states.length}/${m.nodes.length} steps · ${m.lookups ? m.lookups + ' lookups · ' : ''}${m.ms.toFixed(1)} ms` : 'idle';
  }
  const steps = () => Object.values(modules).reduce((a, m) => a + Object.keys(m.done).length, 0);

  return {
    el,
    module: (id) => modules[id],
    start(node) { const m = byNode[node]; if (!m) return; paint(m, true); core.classList.add('live'); now.textContent = `${m.title}: ${node.replaceAll('_', ' ')}`; },
    finish(node, status, ms) { const m = byNode[node]; if (!m) return; m.done[node] = status; m.ms += ms || 0; paint(m, false); count.textContent = steps(); },
    lookup(node) { const m = byNode[node]; if (m) m.lookups++; },
    idle(text) { core.classList.remove('live'); now.textContent = text; },
    pick(id) { for (const m of Object.values(modules)) m.button.classList.toggle('picked', m.id === id); },
    /** Batch mode: every module is busy at once and the chip counts finished cases. */
    batch(done, total, busy) {
      count.textContent = done;
      core.querySelectorAll('.label')[1].textContent = `of ${total} cases`;
      core.classList.toggle('live', busy);
      now.textContent = busy ? 'Solving cases in parallel' : 'Batch finished';
      for (const m of Object.values(modules)) {
        m.pulse.classList.toggle('on', busy);
        m.button.classList.toggle('running', busy);
        m.button.classList.toggle('ok', !busy && done > 0);
        m.trace.classList.toggle('done', !busy && done > 0);
        m.sub.textContent = busy ? 'working…' : 'done';
      }
    },
    reset() {
      for (const m of Object.values(modules)) { m.done = {}; m.lookups = 0; m.ms = 0; paint(m, false); }
      count.textContent = '0';
      core.querySelectorAll('.label')[1].textContent = 'steps';
      this.pick(null);
    },
  };
}
