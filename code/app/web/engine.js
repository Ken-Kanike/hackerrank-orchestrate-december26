// Live engine view: the workflow graph, a console of what the agent does, and the result, fed by a WebSocket.
import { h, api, wsUrl, toast, panel, chip, field, option } from './ui.js';
import { flowCanvas } from './flow.js';
import { recordView, traceView, gates } from './record.js';

let workflow;

/** Builds the engine panels. run(payload, budget) streams one case; pacing only slows the display. */
export async function liveEngine() {
  workflow ||= await api('/workflow');
  const outputs = {};
  const detail = h('div', null, h('small', null, 'Select a step in the graph to see what it read and produced.'));
  const graph = flowCanvas(workflow, (name) => {
    graph.pick(name);
    const n = workflow.nodes.find((x) => x.name === name), rec = outputs[name];
    detail.replaceChildren(h('h3', null, name), h('p', null, `Reads ${n.requires.join(', ')} · writes ${n.provides}`),
      h('pre', null, rec ? JSON.stringify(rec.error ? { error: rec.error } : rec.output, null, 2) : 'Not run yet.'));
  });
  const log = h('div', { class: 'console', role: 'log', 'aria-label': 'Agent activity' }, h('div', null, h('b', null, 'idle'), h('span', null, 'Start a run to watch the agent work.')));
  const stats = h('div', { class: 'row' });
  const result = h('div');
  const pace = h('select', { value: '120' }, option('0', 'Full speed'), option('120', 'Watchable'), option('450', 'Step by step'));
  let socket, timer = null, queue = [], trace = [], count = {}, budget = null;

  const line = (cls, tag, text) => {
    log.append(h('div', { class: cls }, h('b', null, tag), h('span', null, text)));
    log.scrollTop = log.scrollHeight;
  };
  const tally = () => stats.replaceChildren(chip(`${count.steps} steps`, 'good'), chip(`${count.tools} data lookups`, 'info'),
    chip(`${count.llm} model calls`, 'ai'), chip(`${count.tokens} tokens`, 'ai'));

  const handlers = {
    case_start: (e) => line('node-l', 'start', `${e.case_id} on graph "${e.graph}"`),
    node_start: (e) => { graph.set(e.node, 'running'); line('node-l', e.kind, `▶ ${e.node} reads ${e.requires.join(', ')}`); },
    tool: (e) => { count.tools++; line('tool', 'lookup', `${e.node}: ${e.tool}(${e.args.join(', ')}) returned ${e.rows} row(s) from ${e.table}`); },
    llm: (e) => {
      count.llm += e.cached ? 0 : 1;
      count.tokens += (e.input_tokens || 0) + (e.output_tokens || 0);
      line('ai', 'model', `${e.role}: ${e.provider}/${e.model} ${e.cached ? 'cache hit' : `${e.input_tokens} in, ${e.output_tokens} out`}`);
    },
    node: (e) => {
      count.steps++;
      outputs[e.node] = e;
      graph.set(e.node, e.status, e.status === 'ok' ? `${e.ms} ms` : e.status);
      line(e.status === 'error' ? 'err' : 'node-l', e.status, `✓ ${e.node}${e.error ? ': ' + e.error : ` (${e.ms} ms)`}`);
    },
    decision_log: (e) => { line('think', 'policy', `family ${e.family}, mode ${e.mode}`); [...e.log, ...e.notes].forEach((l) => line('think', 'decide', String(l))); },
    validator_findings: (e) => line(e.errors.length ? 'err' : 'node-l', 'check', e.errors.length ? e.errors.join('; ') : 'output contract check passed'),
    case_end: (e) => line(e.status === 'error' || e.status === 'timeout' ? 'err' : 'node-l', 'end', `status ${e.status}${e.ms ? ` in ${e.ms} ms` : ''}`),
    result: (e) => result.replaceChildren(...[gates(trace), recordView(e.record, budget, e.ads), traceView(trace)].filter(Boolean)),
    error: (e) => { line('err', 'error', e.message); toast(e.message); },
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

  function run(payload, caseBudget) {
    stop();
    budget = caseBudget ?? null;
    trace = [];
    count = { steps: 0, tools: 0, llm: 0, tokens: 0 };
    for (const k of Object.keys(outputs)) delete outputs[k];
    graph.reset();
    log.replaceChildren();
    result.replaceChildren();
    socket = new WebSocket(wsUrl('/ws/plan'));
    socket.onopen = () => { line('node-l', 'socket', 'connected'); socket.send(JSON.stringify(payload)); };
    socket.onmessage = (m) => {
      const e = JSON.parse(m.data);
      if (['node', 'case_start', 'case_end', 'decision_log', 'validator_findings'].includes(e.type)) trace.push(e);
      queue.push(e);
      if (!timer) timer = setTimeout(drain, 0);
    };
    socket.onerror = () => toast('WebSocket failed. Is the server running?');
  }

  const el = h('div', null,
    h('div', { class: 'studio' },
      panel(null, h('div', { class: 'row', style: 'justify-content:space-between;margin-bottom:10px' },
        h('h2', { style: 'margin:0' }, 'Agent workflow'), h('div', { class: 'row' }, stats, field('Playback', pace))), graph.el),
      h('section', { class: 'panel inspector' }, h('h2', null, 'Node inspector'), detail)),
    panel('Activity: tool calls, model calls and decisions', log),
    result);
  return { el, run, stop };
}
