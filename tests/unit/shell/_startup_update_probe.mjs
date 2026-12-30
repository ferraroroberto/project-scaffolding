// Drives the vendored page-foot startup-update toast and the auto-update
// Settings row under Node with stubbed browser globals and scripted server
// answers, and prints what they did as JSON; tests/unit/shell/test_startup_update.py
// asserts on it.

import { pathToFileURL } from 'node:url';

const STARTUP_MODULE = process.argv[2];
const AUTO_UPDATE_MODULE = process.argv[3];

function element(tag) {
  const el = {
    tagName: tag.toUpperCase(),
    children: [],
    attributes: {},
    dataset: {},
    listeners: {},
    hidden: false,
    disabled: false,
    id: '',
    className: '',
    textContent: '',
    innerHTML: '',
    type: '',
    title: '',
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return k in this.attributes ? this.attributes[k] : null; },
    append(...kids) { this.children.push(...kids); },
    addEventListener(type, fn) { this.listeners[type] = fn; },
  };
  return el;
}

const body = element('body');
body.appendChild = (el) => { body.children.push(el); return el; };
const store = {};
function define(name, value) {
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
}
define('document', { body, createElement: element });
define('localStorage', {
  getItem: (k) => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
});

const { startupPrompt, initStartupUpdate, STARTUP_RETRY_MS, STARTUP_WAIT_MS } =
  await import(pathToFileURL(STARTUP_MODULE).href);
const { bindAutoUpdate } = await import(pathToFileURL(AUTO_UPDATE_MODULE).href);

const prompts = {
  upToDate: startupPrompt({ state: 'up-to-date' }),
  checking: startupPrompt({ state: 'checking' }),
  notStarted: startupPrompt({ state: 'not-started' }),
  none: startupPrompt(null),
  behind: startupPrompt({ state: 'behind', behind: 2 }),
  pulled: startupPrompt({ state: 'behind', pull: { state: 'pulled', sha: 'bbb2222' } }),
  behindPackages: startupPrompt({ state: 'behind', behind: 2, packages: ['a 1.0'] }),
  pulledPackages: startupPrompt({ state: 'behind', packages: ['a 1.0', 'b 2.0', 'c 3.0'], pull: { state: 'pulled', sha: 'bbb2222' } }),
  keptPackages: startupPrompt({ state: 'behind', packages: ['a 1.0', 'b 2.0'], pull: { state: 'pulled', sha: 'bbb2222', restored: ['docs/map.md'] } }),
  untoldPackages: startupPrompt({ state: 'behind', packages: null, packages_reason: 'offline' }),
  pulledKept: startupPrompt({ state: 'behind', pull: { state: 'pulled', sha: 'bbb2222', restored: ['docs/map.md'] } }),
  keptAside: startupPrompt({ state: 'behind', pull: { state: 'kept-aside', reason: 'could not put back docs/map.md; a copy is kept in T' } }),
  refused: startupPrompt({ state: 'behind', pull: { state: 'refused', reason: 'a restart is running' } }),
  failed: startupPrompt({ state: 'behind', pull: { state: 'failed', reason: 'git merge failed: boom' } }),
  dirtyOff: startupPrompt({ state: 'dirty', auto_update: false }),
  dirtyOn: startupPrompt({ state: 'dirty', auto_update: true, behind: 1, branch: 'main' }),
  unknownOn: startupPrompt({ state: 'unknown', auto_update: true, reason: 'git fetch failed: offline' }),
  unknownOff: startupPrompt({ state: 'unknown', reason: 'git fetch failed: offline' }),
  strangeOn: startupPrompt({ state: 'sideways', auto_update: true }),
};

const before = { git_sha: 'aaa1111', built_at: '2026-11-21T10:00:00' };
const fresh = { git_sha: 'bbb2222', built_at: '2026-11-21T10:01:00' };

// One scripted boot: `answers` are the startup-check reads in order (the last
// repeats; an Error rejects); `pull` and `restart` are the POST answers.
async function scenario({ answers, pull = null, restart = { status: 202, body: { restart_id: 'r1' } },
  targets = [{ id: 'app', label: 'Restart app', warning: '' }], taps = 1, dismiss = false, install = undefined, installingReads = 0 }) {
  body.children = [];
  let clock = 0;
  let reloads = 0;
  let a = 0;
  let v = 0;
  const reads = [];
  const posts = [];
  const versions = [before, null, fresh];
  let installing = installingReads;
  const said = [];
  const fetchJson = async (url) => {
    reads.push(url);
    if (url === '/api/restart/startup-check') {
      const next = answers[Math.min(a++, answers.length - 1)];
      if (next instanceof Error) throw next;
      return next;
    }
    if (url === '/api/restart') {
      const last = posts.some((p) => p.url === '/api/restart') ? { id: 'r1', state: 'ok', head: 'bbb2222', install } : null;
      if (last && installing > 0) {
        installing -= 1;
        return { targets, last: { id: 'r1', state: 'running', install: { state: 'installing', packages: ['a 1.0', 'b 2.0'] } } };
      }
      return { targets, last };
    }
    const next = versions[Math.min(v++, versions.length - 1)];
    if (next === null) throw new Error('down');
    return next;
  };
  const postJson = async (url, payload) => {
    posts.push({ url, payload });
    return url === '/api/restart/pull' ? pull : restart;
  };
  const shown = await initStartupUpdate({
    fetchJson, postJson,
    sleep: async (ms) => { clock += ms; },
    now: () => clock,
    reload: () => { reloads += 1; },
  });
  const toast = body.children[0] || null;
  if (!toast) return { shown, toast: null, reads: reads.length, waitedMs: clock };
  const [text, action, close] = toast.children;
  let line = text.textContent;
  Object.defineProperty(text, 'textContent', { get: () => line, set: (v) => { line = v; said.push(v); } });
  const texts = [text.textContent];
  const labels = [action.hidden ? null : action.textContent];
  for (let i = 0; i < taps; i += 1) {
    await action.listeners.click();
    texts.push(text.textContent);
    labels.push(action.hidden ? null : action.textContent);
  }
  if (dismiss) close.listeners.click();
  return {
    shown,
    toast: {
      id: toast.id,
      className: toast.className,
      role: toast.attributes.role,
      surface: toast.dataset.surface,
      tracks: [action.dataset.track, close.dataset.track],
      hidden: toast.hidden,
    },
    texts,
    labels,
    posts: posts.map((p) => [p.url, p.payload]),
    reloads,
    said,
  };
}

const answerBehind = { state: 'behind', behind: 1, auto_update: false, checked_at: 't1', target: 'app' };
const answerPulled = { state: 'behind', behind: 1, auto_update: true, checked_at: 't2', target: 'app',
  pull: { state: 'pulled', sha: 'bbb2222', pulled: 1 } };

const runs = {
  upToDate: await scenario({ answers: [{ state: 'up-to-date', checked_at: 't0', target: 'app' }] }),
  unreadable: await scenario({ answers: [new Error('HTTP 404')] }),
  checkingThenBehind: await scenario({ answers: [{ state: 'checking' }, { state: 'checking' }, answerBehind], taps: 0 }),
  checkingForever: await scenario({ answers: [{ state: 'checking' }] }),
  pullAndRestart: await scenario({
    answers: [answerBehind], pull: { status: 200, body: { state: 'pulled', sha: 'bbb2222', pulled: 1 } },
  }),
  pullRefused: await scenario({
    answers: [answerBehind], pull: { status: 200, body: { state: 'refused', reason: 'the checkout is dirty' } },
  }),
  installFailed: await scenario({
    answers: [answerPulled], install: { state: 'failed', packages: ['a 1.0'], reason: 'boom' },
  }),
  pulledRestart: await scenario({ answers: [answerPulled] }),
  installing: await scenario({ answers: [answerPulled], installingReads: 2 }),
  warned: await scenario({
    answers: [answerPulled], targets: [{ id: 'app', label: 'Restart app', warning: 'Ends 2 live sessions.' }],
  }),
  otherTarget: await scenario({ answers: [answerPulled], targets: [{ id: 'host', label: 'Restart host', warning: '' }] }),
  dirtyOn: await scenario({ answers: [{ state: 'dirty', auto_update: true, behind: 1, branch: 'main', checked_at: 't3' }] }),
  dismissed: await scenario({ answers: [answerBehind], taps: 0, dismiss: true }),
};
runs.afterDismiss = await scenario({ answers: [answerBehind], taps: 0 });
runs.nextProcess = await scenario({ answers: [{ ...answerBehind, checked_at: 't9' }], taps: 0 });

// The Settings row.
function row() {
  const r = element('label');
  r.hidden = true;
  const toggle = element('button');
  toggle.dataset.track = 'settings.auto-update';
  const hint = element('span');
  hint.textContent = 'Pulls a new version when the app starts.';
  r.querySelector = (sel) => (sel === '[data-auto-update-toggle]' ? toggle : sel === '[data-auto-update-hint]' ? hint : null);
  return { r, toggle, hint };
}

async function settings({ read, answers }) {
  const { r, toggle, hint } = row();
  const posted = [];
  let n = 0;
  const shown = await bindAutoUpdate(r, {
    fetchJson: async () => { if (read instanceof Error) throw read; return read; },
    postJson: async (url, payload) => { posted.push([url, payload]); return answers[n++]; },
  });
  const states = [toggle.getAttribute('aria-checked')];
  const hints = [hint.textContent];
  for (let i = 0; i < answers.length; i += 1) {
    await toggle.listeners.click();
    states.push(toggle.getAttribute('aria-checked'));
    hints.push(hint.textContent);
  }
  return { shown, hidden: r.hidden, states, hints, posted, track: toggle.dataset.track };
}

const rows = {
  saved: await settings({
    read: { enabled: false },
    answers: [{ status: 200, body: { enabled: true } }, { status: 403, body: { error: 'origin' } },
      { status: 500, body: null }, { status: 200, body: { enabled: false } }],
  }),
  noRoute: await settings({ read: new Error('HTTP 404'), answers: [] }),
};

console.log(JSON.stringify({
  constants: { retry: STARTUP_RETRY_MS, wait: STARTUP_WAIT_MS },
  prompts, runs, rows,
}));
