import * as vault from './vault.js';
// DOM, API and formatting helpers. All API text goes in as text nodes: ad copy and questions are untrusted.
const SVG = 'http://www.w3.org/2000/svg';

function build(el, props, kids) {
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false || k === 'value') continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(Infinity)) if (c != null && c !== false) el.append(c.nodeType ? c : String(c));
  if (props && props.value != null) el.value = props.value; // after children, so <select> options exist
  return el;
}
export const h = (tag, props, ...kids) => build(document.createElement(tag), props, kids);
export const s = (tag, props, ...kids) => build(document.createElementNS(SVG, tag), props, kids);

export async function api(path, opts = {}) {
  const res = await fetch('/api' + path, opts);
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.error || `HTTP ${res.status}`);
  return body;
}

let timer;
export function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(timer);
  timer = setTimeout(() => t.classList.remove('show'), 5000);
}

export const wsUrl = (path) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api${path}`;
export const usd = (n) => n == null ? '–' : '$' + Number(n).toLocaleString('en-US', { maximumFractionDigits: 2 });
export const int = (n) => Number(n).toLocaleString('en-US');
export const chip = (text, cls = '') => h('span', { class: 'chip ' + cls }, text);
export const verdictChip = (v) => v ? chip(v, v === 'PASS' ? 'good' : v === 'WARN' ? 'warn' : 'bad') : chip('not rated');
export const panel = (title, ...kids) => h('section', { class: 'panel' }, title && h('h2', null, title), ...kids);
export const head = (title, sub, ...actions) => h('header', { class: 'head' },
  h('div', null, h('h1', null, title), h('div', { class: 'sub' }, sub)), h('div', { class: 'row' }, actions));
/** Lucide icon by name, e.g. icon('Cpu'). */
export function icon(name) {
  const node = window.lucide?.icons?.[name];
  return node ? window.lucide.createElement(node, { class: 'lucide' }) : h('span');
}
export const card = (title, iconName, aside, ...kids) => h('section', { class: 'panel' },
  h('div', { class: 'card-head' }, h('h2', null, icon(iconName), title), aside), ...kids);
export const kpi = (label, value, note, iconName) => h('div', { class: 'stat' },
  h('div', { class: 'row' }, h('span', { class: 'label' }, label), iconName ? icon(iconName) : null), h('strong', null, value), h('span', { class: 'note' }, note));
export const bar = (label, value, max, text, cls = '') => h('div', { class: 'bar' }, h('span', { class: 'lab', title: label }, label),
  h('div', { class: 'track' }, h('div', { class: 'fill ' + cls, style: `width:${max > 0 ? Math.min(100, 100 * value / max) : 0}%` })),
  h('span', { class: 'val' }, text));
export const table = (cols, rows) => h('div', { class: 'scroll' }, h('table', null,
  h('thead', null, h('tr', null, cols.map((c) => h('th', null, c)))), h('tbody', null, rows)));
export const field = (label, control) => h('label', { class: 'field' }, h('span', null, label), control);
export const option = (v, text = v) => h('option', { value: v }, text);

// Held in memory only, so it never shows in the browser's storage panel. A reload forgets it.
let adminToken = '';
sessionStorage.removeItem('token');

/** Model mode, with the admin token or the visitor's own keys. `own: false` hides the second (batch runs). */
export function llmControls({ own = true } = {}) {
  const stored = sessionStorage.getItem('mode');
  const start = own && vault.unlocked() ? 'mine' : stored && stored !== 'mine' ? stored : 'off';
  const mode = h('select', null, option('off', 'Rules only (free)'), own ? option('mine', 'Rules + AI, my keys') : null,
    option('auto', 'Rules + AI, server keys'), option('required', 'AI required, server keys'));
  mode.value = start;
  const token = h('input', { type: 'password', placeholder: 'site owner only', autocomplete: 'off', value: adminToken });
  const tokenField = field('Admin token', token);
  const show = () => { tokenField.style.display = own && (mode.value === 'mine' || mode.value === 'off') ? 'none' : ''; };
  mode.addEventListener('change', () => { sessionStorage.setItem('mode', mode.value); show(); });
  token.addEventListener('input', () => { adminToken = token.value; });
  show();
  /** What a run sends. Throws when "my keys" is chosen but the vault is locked. */
  const params = () => {
    if (mode.value !== 'mine') return { llm_mode: mode.value, token: token.value };
    const keys = vault.keys();
    if (!keys) throw new Error('Unlock your keys first: open "API keys" in the sidebar.');
    return { llm_mode: 'auto', keys };
  };
  return { mode, token, params, nodes: [field('Engine mode', mode), tokenField] };
}
export const authHeaders = () => {
  const t = adminToken;
  return { 'Content-Type': 'application/json', ...(t ? { Authorization: 'Bearer ' + t } : {}) };
};
