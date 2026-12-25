// Loads the real vendored google-connection.js under Node and prints, as JSON,
// what each state reads as and what the group shows after scripted answers;
// tests/unit/widgets/test_google_connection_row.py asserts on it.

import { pathToFileURL } from 'node:url';

const MODULE = process.argv[2];

function element(tag) {
  return {
    tagName: tag.toUpperCase(),
    children: [],
    attributes: {},
    dataset: {},
    className: '',
    textContent: '',
    innerHTML: '',
    disabled: false,
    setAttribute(k, v) { this.attributes[k] = String(v); },
    append(...kids) { this.children.push(...kids); },
    replaceChildren(...kids) { this.children = kids; },
    insertAdjacentHTML() {},
    addEventListener() {},
  };
}
globalThis.document = { createElement: element };
console.warn = () => {};

const { describeConnection, initGoogleConnection } = await import(pathToFileURL(MODULE).href);

const base = { id: 'gmail', label: 'Gmail', consent_command: 'consent-command' };
const views = {};
for (const state of ['connected', 'missing', 'expired', 'unknown', 'something-new', 'toString']) {
  views[state] = describeConnection({ ...base, state });
}
views.nothing = describeConnection(null);
views.full = describeConnection({
  ...base, state: 'connected', account: 's***@example.com', scopes: ['gmail.readonly'],
  last_success: '2026-11-30T09:15:00',
});

const shown = (group) => group.children.map((row) => ({
  label: row.children[0].textContent,
  word: row.children[1].textContent,
  cls: row.children[1].className,
  tone: row.children[1].dataset.tone || '',
  state: row.dataset.state,
  disabled: row.disabled,
  track: row.attributes['data-track'],
}));

const connected = { connections: [{ ...base, state: 'connected' }] };

// Each script is the answers served in order; the group is read after each one.
async function scenario(answers, options) {
  const group = element('section');
  let n = 0;
  const google = initGoogleConnection(group, {
    fetchJson: () => answers[n++](),
    ...options,
  });
  const seen = [];
  for (let i = 0; i < answers.length; i += 1) {
    const running = google.refresh();
    const same = google.refresh() === running;
    seen.push({ during: shown(group), same });
    await running;
    seen[i].after = shown(group);
  }
  return { reads: n, seen };
}

const ok = () => Promise.resolve(connected);
const scenarios = {
  failsFirst: await scenario([() => Promise.reject(new Error('HTTP 500'))]),
  failsAfterGood: await scenario([ok, () => Promise.reject(new Error('HTTP 401'))]),
  throwsAtOnce: await scenario([() => { throw new Error('offline'); }]),
  emptyAnswer: await scenario([() => Promise.resolve({ connections: [] })]),
  notAnAnswer: await scenario([() => Promise.resolve('<html>')]),
  late: await scenario([() => new Promise(() => {})], { timeoutMs: 10 }),
};

console.log(JSON.stringify({ views, scenarios }));
