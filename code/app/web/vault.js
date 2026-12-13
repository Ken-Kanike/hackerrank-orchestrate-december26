// Key vault: a visitor's API keys, encrypted in this browser with their passcode.
// Stored: salt, IV and AES-GCM ciphertext. The passcode is never stored; open keys live in memory only.
const STORE = 'allocationDesk.vault';
const ITERATIONS = 600000;
const IDLE_MS = 15 * 60 * 1000;
export const MIN_PASSCODE = 8;

let open = null, timer;
const b64 = (bytes) => btoa(String.fromCharCode(...new Uint8Array(bytes)));
const bytes = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

export const supported = () => Boolean(globalThis.crypto?.subtle);
export function saved() {
  try { return JSON.parse(localStorage.getItem(STORE)); } catch { return null; }
}

async function derive(passcode, salt, iterations) {
  const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(passcode), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({ name: 'PBKDF2', salt, iterations, hash: 'SHA-256' }, base,
    { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
}

function hold(keys) {
  open = keys;
  clearTimeout(timer);
  timer = setTimeout(lock, IDLE_MS);
  dispatchEvent(new Event('vault'));
}

export function lock() {
  open = null;
  clearTimeout(timer);
  dispatchEvent(new Event('vault'));
}

/** The open keys, or null when locked. Using them restarts the idle timer. */
export function keys() {
  if (open) { clearTimeout(timer); timer = setTimeout(lock, IDLE_MS); }
  return open;
}
export const unlocked = () => open !== null;

export async function save(values, passcode) {
  if (passcode.length < MIN_PASSCODE) throw new Error(`Use a passcode of at least ${MIN_PASSCODE} characters.`);
  const clean = Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v.trim()]).filter(([, v]) => v));
  if (!Object.keys(clean).length) throw new Error('Enter a Groq or Gemini key.');
  if (Object.values(clean).some((v) => !/^[A-Za-z0-9_\-.]{20,200}$/.test(v))) throw new Error('That does not look like an API key.');
  const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await derive(passcode, salt, ITERATIONS),
    new TextEncoder().encode(JSON.stringify(clean)));
  const hints = Object.fromEntries(Object.entries(clean).map(([k, v]) => [k, `••••${v.slice(-4)}`]));
  localStorage.setItem(STORE, JSON.stringify({ v: 1, iterations: ITERATIONS, salt: b64(salt), iv: b64(iv), data: b64(data), hints }));
  hold(clean);
}

export async function unlock(passcode) {
  const box = saved();
  if (!box) throw new Error('No keys are saved in this browser.');
  let plain;
  try {
    plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: bytes(box.iv) }, await derive(passcode, bytes(box.salt), box.iterations), bytes(box.data));
  } catch { throw new Error('Wrong passcode.'); }
  hold(JSON.parse(new TextDecoder().decode(plain)));
}

export function forget() {
  localStorage.removeItem(STORE);
  lock();
}
