// Upload and download helpers. Files are read in the browser; nothing is stored on the server.
import { h, toast } from './ui.js';

export const CSV_COLUMNS = ['ad_id', 'region', 'max_spend_usd', 'spend_usd', 'outcomes', 'numerator', 'denominator'];
const LIMIT = 1_000_000;

export function dropZone(label, accept, onText) {
  const input = h('input', { type: 'file', accept });
  async function take(file) {
    if (!file) return;
    try {
      if (file.size > LIMIT) throw new Error('File is larger than 1 MB.');
      onText(file.name, await file.text());
    } catch (e) { toast(e.message); }
    input.value = '';
  }
  input.addEventListener('change', () => take(input.files[0]));
  const zone = h('label', { class: 'drop' }, h('b', null, '⇪ Upload'), label, input);
  for (const type of ['dragenter', 'dragover']) zone.addEventListener(type, (e) => { e.preventDefault(); zone.classList.add('over'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('over'));
  zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('over'); take(e.dataTransfer.files[0]); });
  return zone;
}

function split(line) {
  const out = [''];
  let quoted = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (c === '"') { if (quoted && line[i + 1] === '"') { out[out.length - 1] += '"'; i++; } else quoted = !quoted; }
    else if (c === ',' && !quoted) out.push('');
    else out[out.length - 1] += c;
  }
  return out.map((v) => v.trim());
}

export function rowsFromCsv(text) {
  const lines = text.replace(/^﻿/, '').split(/\r?\n/).filter((l) => l.trim());
  const header = split(lines[0] || '');
  const missing = ['ad_id', 'region', 'spend_usd'].filter((c) => !header.includes(c));
  if (missing.length) throw new Error(`CSV needs the column(s): ${missing.join(', ')}`);
  return lines.slice(1).map((line, n) => {
    const row = Object.fromEntries(split(line).map((v, i) => [header[i], v]));
    for (const c of CSV_COLUMNS.slice(2)) {
      if (row[c] === undefined || row[c] === '') row[c] = null;
      else if (!Number.isFinite(Number(row[c])) || Number(row[c]) < 0) throw new Error(`Line ${n + 2}: ${c} must be a number, zero or more.`);
    }
    return row;
  });
}

export function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  h('a', { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
