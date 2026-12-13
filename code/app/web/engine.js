// One case, live: agent board, activity feed, then validation, confirmation, plan and trace. Fed by a WebSocket.
import { h, wsUrl, toast, chip, card, icon, field, option, usd } from './ui.js';
import { agentBoard } from './hub.js';
import { download } from './files.js';
import { recordView, traceView, gates } from './record.js';
import { reportView } from './report.js';

function checks(e, trace) {
  const rec = e.record, cents = (n) => Math.round(Number(n) * 100);
  const spent = rec.allocations.reduce((a, x) => a + cents(x.allocation_usd), 0);
  const contract = trace.find((r) => r.type === 'validator_findings');
  const by = {};
  for (const a of rec.allocations) by[a.scope.scope_id] = (by[a.scope.scope_id] || 0) + cents(a.allocation_usd);
  const overCap = Object.entries(by).filter(([id, v]) => e.placements[id]?.cap != null && v > cents(e.placements[id].cap));
  const closed = Object.keys(by).filter((id) => e.placements[id] && e.placements[id].eligible !== true);
  const funded = new Set(rec.allocations.map((a) => `${a.ad_variant_id}@${a.scope.scope_id}`));
  const failing = rec.decision_metrics.filter((m) => funded.has(`${m.ad_variant_id}@${m.scope.scope_id}`) && m.secondary.meets_limit === false);
  const late = trace.find((r) => r.node === 'case_facts')?.output?.rows.reduce((a, r) => a + r.post_cutoff_ignored.length, 0) || 0;
  return [
    ['Output contract', contract && !contract.errors.length, contract?.errors.join('; ') || 'Every column and cited ID is valid.'],
    ['Budget reconciles', spent + cents(rec.unallocated_budget_usd) === cents(e.budget_usd), `${usd(spent / 100)} funded + ${usd(rec.unallocated_budget_usd)} held = ${usd(e.budget_usd)}`],
    ['Placement caps and eligibility', !overCap.length && !closed.length, overCap.length || closed.length ? `Problem at ${[...overCap.map((x) => x[0]), ...closed].join(', ')}` : 'No funded placement is closed or over its cap.'],
    ['Secondary limit', !failing.length, failing.length ? `${failing.map((m) => m.ad_variant_id).join(', ')} funded despite failing the limit` : 'No funded ad is known to break the limit.'],
    ['Evidence attached', rec.evidence_refs.length > 0, `${rec.evidence_refs.length} source records cited; ${late} report(s) dated after the cutoff were ignored.`],
  ];
}

function confirmPanel(e, trace) {
  const list = checks(e, trace);
  const ok = list.every((c) => c[1]);
  const state = h('span', null, chip('awaiting your confirmation', 'warn'));
  const save = h('button', { class: 'btn ghost', disabled: true, onclick: () => download(`${e.record.case_id}_plan.json`, JSON.stringify(e.record, null, 2), 'application/json') }, icon('Download'), 'Download plan');
  const approve = h('button', { class: 'btn', onclick: () => {
    state.replaceChildren(chip(`approved ${new Date().toLocaleTimeString()}`, 'good'));
    approve.disabled = true;
    save.disabled = false;
  } }, icon('Check'), ok ? 'Approve plan' : 'Approve despite failed checks');
  return card('Validation and confirmation', 'ShieldCheck', chip(ok ? `${list.length}/${list.length} checks passed` : 'needs attention', ok ? 'good' : 'bad'),
    list.map(([name, pass, text]) => h('div', { class: 'check ' + (pass ? 'good' : 'bad') }, icon(pass ? 'CircleCheck' : 'TriangleAlert'), h('div', null, h('b', null, name), h('div', { class: 'muted' }, text)))),
    h('div', { class: 'row between', style: 'margin-top:14px' }, state, h('div', { class: 'row' }, save, approve)),
    h('small', { class: 'muted' }, 'Approval stays in this browser session; nothing is sent to an ad platform.'));
}

/** run(payload) streams one case. Pacing only slows the display, never the agent. */
export function liveEngine() {
  const outputs = {};
  const detail = h('div', { class: 'inspect' }, h('p', { class: 'muted' }, 'Select a module on the board to see what it received and produced.'));
  const board = agentBoard((id) => {
    board.pick(id);
    const m = board.module(id);
    detail.replaceChildren(h('h3', null, m.title), ...m.nodes.map((n) => h('details', { open: m.nodes.length === 1, class: 'step' },
      h('summary', { style: 'display:flex;justify-content:space-between' }, h('b', null, n.replaceAll('_', ' ')), chip(outputs[n]?.status || 'not run', outputs[n]?.status === 'ok' ? 'good' : '')),
      h('pre', null, outputs[n] ? JSON.stringify(outputs[n].error ? { error: outputs[n].error } : outputs[n].output, null, 2) : 'Not run yet.'))));
  });
  const log = h('div', { class: 'console', role: 'log', 'aria-label': 'Agent activity' }, h('div', null, h('b', null, 'idle'), h('span', null, 'Give the agent a task to see its work here.')));
  const stats = h('div', { class: 'row' });
  const result = h('div');
  const pace = h('select', { value: '160' }, option('0', 'Instant'), option('160', 'Watchable'), option('500', 'Slow'));
  let socket, timer = null, queue = [], trace = [], count = {};

  const line = (cls, tag, text) => {
    log.append(h('div', { class: cls }, h('b', null, tag), h('span', null, text)));
    log.scrollTop = log.scrollHeight;
  };
  const tally = () => stats.replaceChildren(chip(`${count.tools} data lookups`, 'info'), chip(`${count.llm} model calls`, 'ai'), chip(`${count.tokens} tokens`, 'ai'));

  const handlers = {
    case_start: (e) => line('node-l', 'start', `${e.case_id} accepted`),
    node_start: (e) => board.start(e.node),
    tool: (e) => { count.tools++; board.lookup(e.node); line('tool', 'lookup', `${e.tool}(${e.args.join(', ')}) returned ${e.rows} row(s) from ${e.table}`); },
    llm: (e) => {
      count.llm += e.cached ? 0 : 1;
      count.tokens += (e.input_tokens || 0) + (e.output_tokens || 0);
      line('ai', 'model', `${e.role}: ${e.provider}/${e.model} ${e.cached ? 'cache hit' : `${e.input_tokens} in, ${e.output_tokens} out`}`);
    },
    node: (e) => {
      outputs[e.node] = e;
      board.finish(e.node, e.status, e.ms);
      line(e.status === 'error' ? 'err' : 'node-l', e.status, `${e.node.replaceAll('_', ' ')}${e.error ? ': ' + e.error : ` (${e.ms} ms)`}`);
    },
    decision_log: (e) => [...e.log, ...e.notes].forEach((l) => line('think', 'decide', String(l))),
    validator_findings: (e) => line(e.errors.length ? 'err' : 'node-l', 'check', e.errors.length ? e.errors.join('; ') : 'output contract check passed'),
    result: (e) => {
      board.idle('Plan ready for review');
      result.replaceChildren(...[reportView(e.report), confirmPanel(e, trace), recordView(e.record, e.budget_usd, e.ads), gates(trace), traceView(trace)].filter(Boolean));
    },
    key_status: (e) => { e.errors.forEach((x) => line('err', 'key', x)); toast('A model step fell back to rules. Check your key in the activity log.'); },
    error: (e) => { board.idle('Stopped'); line('err', 'error', e.message); toast(e.message); },
  };

  function drain() {
    const delay = Number(pace.value);
    for (let e = queue.shift(); e; e = queue.shift()) {
      handlers[e.type]?.(e);
      if (delay && e.type !== 'tool') break; // lookups arrive in bursts; do not pace each one
    }
    tally();
    timer = queue.length ? setTimeout(drain, delay) : null;
  }

  function stop() {
    if (socket) socket.onmessage = socket.onerror = null;
    socket?.close();
    clearTimeout(timer);
    timer = null;
    queue = [];
  }

  function run(payload) {
    stop();
    trace = [];
    count = { tools: 0, llm: 0, tokens: 0 };
    for (const k of Object.keys(outputs)) delete outputs[k];
    board.reset();
    log.replaceChildren();
    result.replaceChildren();
    socket = new WebSocket(wsUrl('/ws/plan'));
    socket.onopen = () => socket.send(JSON.stringify(payload));
    socket.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (['node', 'case_start', 'case_end', 'decision_log', 'validator_findings'].includes(e.type)) trace.push(e);
      queue.push(e);
      if (!timer) timer = setTimeout(drain, 0);
    };
    socket.onerror = () => toast('WebSocket failed. Is the server running?');
  }

  const el = h('div', null,
    card('Agent at work', 'Cpu', h('div', { class: 'row' }, stats, field('Playback', pace)), board.el),
    h('div', { class: 'grid g21' }, card('Activity', 'SquareTerminal', null, log), card('Module inspector', 'ScanSearch', null, detail)),
    result);
  return { el, run, stop };
}
