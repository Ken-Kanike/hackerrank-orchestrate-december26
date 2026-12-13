// The API keys page: save, unlock, test, lock and delete a visitor's own model keys.
import { h, api, toast, head, panel, chip, field, icon } from './ui.js';
import * as vault from './vault.js';

const NAMES = { groq: 'Groq', gemini: 'Gemini' };
const secret = (placeholder) => h('input', { type: 'password', placeholder, autocomplete: 'new-password', spellcheck: 'false', size: 44 });

export function keysPage() {
  const body = h('div');
  const guard = (work) => async (e) => {
    e.preventDefault();
    const button = e.submitter || e.currentTarget;
    button.disabled = true;
    try { await work(); } catch (err) { toast(err.message); }
    button.disabled = false;
  };

  function stored(box) {
    const open = vault.unlocked();
    const pass = secret('passcode'), report = h('div', { class: 'row', style: 'margin-top:10px' });
    const test = guard(async () => {
      const result = await api('/keys/check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(vault.keys()) });
      report.replaceChildren(...Object.entries(result).map(([name, state]) => chip(`${NAMES[name]}: ${state}`, state === 'ok' ? 'good' : state === 'rejected' ? 'bad' : 'warn')));
    });
    return panel('Saved in this browser',
      h('div', { class: 'row' }, Object.entries(box.hints).map(([name, hint]) => chip(`${NAMES[name]} ${hint}`, 'info')),
        chip(open ? 'unlocked' : 'locked', open ? 'good' : 'warn')),
      open
        ? h('div', { class: 'row', style: 'margin-top:14px' }, h('a', { class: 'btn', href: '#/console' }, icon('Play'), 'Run the agent with my keys'),
          h('button', { class: 'btn ghost', onclick: test }, 'Test keys'), h('button', { class: 'btn ghost', onclick: () => vault.lock() }, icon('Lock'), 'Lock'))
        : h('form', { class: 'row', style: 'margin-top:14px;align-items:flex-end', onsubmit: guard(() => vault.unlock(pass.value)) },
          field('Passcode', pass), h('button', { class: 'btn', type: 'submit' }, icon('LockOpen'), 'Unlock')),
      report,
      h('button', { class: 'btn ghost small', style: 'margin-top:14px', onclick: () => { if (confirm('Delete the saved keys from this browser?')) { vault.forget(); draw(); } } }, icon('Trash2'), 'Delete saved keys'));
  }

  function form(replacing) {
    const groq = secret('gsk_…'), gemini = secret('AIza…'), pass = secret('at least 8 characters'), again = secret('repeat the passcode');
    const save = guard(async () => {
      if (pass.value !== again.value) throw new Error('The two passcodes differ.');
      await vault.save({ groq: groq.value, gemini: gemini.value }, pass.value);
      toast('Keys encrypted and saved in this browser.');
    });
    return panel(replacing ? 'Replace the saved keys' : 'Add your keys',
      h('form', { onsubmit: save },
        h('div', { class: 'fields' }, field('Groq API key', groq), field('Gemini API key', gemini), field('Passcode', pass), field('Passcode again', again)),
        h('div', { class: 'row', style: 'margin-top:14px' }, h('button', { class: 'btn', type: 'submit' }, icon('Lock'), 'Encrypt and save'),
          h('small', { class: 'muted' }, 'One key is enough. A forgotten passcode cannot be recovered: save the keys again.'))));
  }

  function draw() {
    if (!vault.supported()) return body.replaceChildren(panel(null, h('p', null, 'The vault needs HTTPS or localhost. Open the site over a secure address.')));
    const box = vault.saved();
    body.replaceChildren(...[box ? stored(box) : null, form(Boolean(box)),
      panel('How your keys are handled', h('ul', { class: 'muted' }, [
        'Encrypted in this browser with AES-256-GCM. The key is derived from your passcode (PBKDF2, 600,000 rounds).',
        'Only the encrypted form is stored. Unlocked keys stay in memory and lock after 15 idle minutes or a page reload.',
        'When you run the agent, the keys go to this server over the same connection as the request, serve that one run and are dropped. They are not stored, logged or cached.',
        'Your keys are billed for your own runs. The site owner’s keys are never used for them. Revoke a key at its provider at any time.',
      ].map((text) => h('li', null, text))))].filter(Boolean));
  }
  draw();
  addEventListener('vault', draw);
  return { stop: () => removeEventListener('vault', draw), nodes: [
    head('API keys', 'Test the model steps with your own Groq or Gemini key. Without a key the agent runs on rules alone.'), body] };
}
