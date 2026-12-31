// Drives the vendored page-foot restart sheet under Node with stubbed browser
// globals and prints what it decided as JSON; tests/unit/shell/test_restart_sheet.py
// asserts on it.

import { pathToFileURL } from 'node:url';

const MODULE = process.argv[2];

function element(tag) {
  const el = {
    tagName: tag.toUpperCase(),
    children: [],
    attributes: {},
    dataset: {},
    listeners: {},
    classes: [],
    hidden: false,
    disabled: false,
    open: false,
    value: '',
    className: '',
    textContent: '',
    type: '',
    classList: { add(c) { el.classes.push(c); } },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    insertAdjacentHTML() {},
    append(...kids) {
      this.children.push(...kids);
      if (this.tagName === 'SELECT' && !this.value && kids.length) this.value = kids[0].value;
    },
    addEventListener(type, fn) { this.listeners[type] = fn; },
    showModal() { this.open = true; },
    close() { this.open = false; },
  };
  // As in a browser, writing innerHTML drops the children.
  Object.defineProperty(el, 'innerHTML', { get: () => '', set: () => { el.children = []; } });
  return el;
}

const body = element('body');
body.appendChild = (el) => { body.children.push(el); return el; };
let readout = null;
Object.defineProperty(globalThis, 'document', {
  value: {
    body,
    createElement: element,
    getElementById: () => readout,
  },
  configurable: true,
});

const mod = await import(pathToFileURL(MODULE).href);
const { outcome, initRestartSheet, RESTART_TIMEOUT_MS, POLL_INTERVAL_MS, updateText, shaMatches } = mod;

const before = { git_sha: 'aaa1111', built_at: '2026-11-21T10:00:00' };
const fresh = { git_sha: 'aaa1111', built_at: '2026-11-21T10:01:00' };
const T = 90000;
const outcomes = {
  waiting: outcome(before, null, null, 'r1', 1000, T),
  restarted: outcome(before, fresh, { id: 'r1', state: 'ok' }, 'r1', 5000, T),
  back_record_running: outcome(before, fresh, { id: 'r1', state: 'running' }, 'r1', 5000, T),
  failed: outcome(before, before, { id: 'r1', state: 'failed', exit_code: 1 }, 'r1', 5000, T),
  runner_gone: outcome(before, null, { id: 'r1', state: 'unknown' }, 'r1', 5000, T),
  other_run_failed: outcome(before, null, { id: 'r0', state: 'failed' }, 'r1', 5000, T),
  never_back: outcome(before, null, null, 'r1', T, T),
  same_process_at_timeout: outcome(before, before, { id: 'r1', state: 'running' }, 'r1', T, T),
  back_unrecorded_at_timeout: outcome(before, fresh, null, 'r1', T, T),
  ok_but_same_process_at_timeout: outcome(before, before, { id: 'r1', state: 'ok' }, 'r1', T, T),
  no_before_ok: outcome(null, fresh, { id: 'r1', state: 'ok' }, 'r1', 5000, T),
};

function descendants(el) {
  return (el.children || []).flatMap((c) => [c, ...descendants(c)]);
}

// One scripted run: `versions` and `records` are served in order (the last
// repeats); `post` is the POST answer; returns what the page showed.
async function scenario({ targets, post, versions, records, taps = 1, getFails = false, targetsAt = null, failAfter = null }) {
  readout = element('p');
  body.children = [];
  let clock = 0;
  let reloads = 0;
  let reloadedAt = null;
  let posted = null;
  let v = 0;
  let r = 0;
  let gets = 0;
  const fetchJson = async (url) => {
    if (url === '/api/restart') {
      gets += 1;
      if (getFails || (failAfter !== null && gets > failAfter)) {
        const e = new Error('HTTP 404'); e.status = 404; throw e;
      }
      const last = records ? records[Math.min(r++, records.length - 1)] : null;
      return { targets: targetsAt ? targetsAt(gets) : targets, last };
    }
    const next = versions[Math.min(v++, versions.length - 1)];
    if (next === null) throw new Error('down');
    return next;
  };
  const offered = await initRestartSheet({
    readout,
    fetchJson,
    postJson: async (url, payload) => { posted = payload; return post; },
    sleep: async (ms) => { clock += ms; },
    now: () => clock,
    reload: () => { reloads += 1; reloadedAt = clock; },
  });
  if (!offered) return { offered, readoutAttrs: readout.attributes, sheets: body.children.length };
  const dialog = body.children[0];
  const card = dialog.children[0];
  const confirm = card.children[card.children.length - 1].children[0];
  const note = card.children.find((c) => c.className === 'restart-sheet-note');
  const log = card.children.find((c) => c.className === 'restart-sheet-log');
  const steps = card.children.find((c) => c.className === 'restart-sheet-steps');
  const said = [];
  let shownText = '';
  Object.defineProperty(note, 'textContent', { get: () => shownText, set: (t) => { shownText = t; said.push(t); } });
  const opening = readout.listeners.click();
  const lockedWhileReading = confirm.disabled;
  await opening;
  const labels = [confirm.textContent];
  const notes = [];
  for (let i = 0; i < taps; i += 1) {
    confirm.listeners.click();
    labels.push(confirm.textContent);
    notes.push(note.textContent);
  }
  for (let i = 0; i < 200 && confirm.disabled; i += 1) await new Promise((res) => setImmediate(res));
  return {
    offered,
    open: dialog.open,
    trackView: dialog.dataset.trackView,
    surface: dialog.dataset.surface,
    readoutAttrs: readout.attributes,
    readoutClasses: readout.classes,
    tracks: descendants(card).map((c) => c.dataset.track).filter(Boolean),
    labels,
    lockedWhileReading,
    notes,
    note: note.textContent,
    tone: note.dataset.tone || null,
    log: log.hidden ? null : log.textContent,
    steps: steps.hidden ? [] : steps.children.map((c) => c.textContent),
    posted,
    said,
    reloads,
    reloadedAt,
    elapsed: clock,
  };
}

const app = [{ id: 'app', label: 'Restart app', warning: '' }];
const risky = [...app, { id: 'worker', label: 'Restart worker', warning: 'Stops the running jobs.' }];
const accepted = { status: 202, body: { restart_id: 'r1', target: 'app' } };

const settle = async () => { for (let i = 0; i < 50; i += 1) await new Promise((res) => setImmediate(res)); };

// One scripted update: `check` and `pull` are the POST answers for the check
// and the pull; with `restart`, the confirm is tapped after the pull and
// `versions`/`records` script the restart. Returns what the sheet showed.
async function updateScenario({ update = true, check, pull = null, restart = false, versions = [before], records = [null] }) {
  readout = element('p');
  body.children = [];
  let clock = 0;
  let v = 0;
  let r = 0;
  const posts = [];
  const fetchJson = async (url) => {
    if (url === '/api/restart') {
      const reply = { targets: app, last: records[Math.min(r++, records.length - 1)] };
      if (update !== 'absent') reply.update = update;
      return reply;
    }
    const next = versions[Math.min(v++, versions.length - 1)];
    if (next === null) throw new Error('down');
    return next;
  };
  const postJson = async (url, payload) => {
    posts.push(url);
    if (url === '/api/restart/check') return check;
    if (url === '/api/restart/pull') return pull;
    return accepted;
  };
  await initRestartSheet({
    readout, fetchJson, postJson,
    sleep: async (ms) => { clock += ms; }, now: () => clock, reload: () => {},
  });
  const card = body.children[0].children[0];
  const block = card.children.find((c) => c.className === 'restart-sheet-update');
  const [checkBtn, status, list, pullBtn] = block.children;
  const confirm = card.children[card.children.length - 1].children[0];
  const note = card.children.find((c) => c.className === 'restart-sheet-note');
  await readout.listeners.click();
  const shown = {
    hidden: block.hidden, checkLabel: checkBtn.textContent, opened: status.textContent, postsAtOpen: posts.length,
    idleNote: note.textContent,
  };
  if (block.hidden) return shown;
  await checkBtn.listeners.click();
  Object.assign(shown, {
    checked: status.textContent, checkTone: status.dataset.tone || null,
    commits: list.hidden ? [] : list.children.map((c) => c.textContent),
    pullOffered: !pullBtn.hidden, pullLabel: pullBtn.hidden ? null : pullBtn.textContent,
  });
  if (pull && !pullBtn.hidden) {
    await pullBtn.listeners.click();
    Object.assign(shown, { pulled: status.textContent, pullTone: status.dataset.tone || null, pullOfferedAfter: !pullBtn.hidden,
      noteAfterPull: note.textContent });
  }
  if (restart) {
    confirm.listeners.click();
    for (let i = 0; i < 200 && confirm.disabled; i += 1) await new Promise((res) => setImmediate(res));
    await settle();
    Object.assign(shown, { restartNote: note.textContent, restartTone: note.dataset.tone || null });
  }
  shown.posts = posts;
  return shown;
}

// A restart that installs two packages first, for longer than the page waits
// for a restart; `install` is how that ended.
const planned = ['fleet-helpers 1.0.1', 'hypercorn >=0.18'];
const runningInstall = { id: 'r1', state: 'running', install: { state: 'installing', packages: planned } };
const installScenario = (install, versions = [...Array(82).fill(before), fresh], ending = { state: 'ok', exit_code: 0 }) => scenario({
  targets: app, post: accepted, versions,
  records: [null, null, ...Array(80).fill(runningInstall), { id: 'r1', ...ending, install }],
});

// One sheet living across several restarts against a server whose checkout
// moves. `reportsHead` false is a server whose restart record names no commit.
// Each step: `{ pull: sha }`, `{ move: sha }` (the checkout moves outside the
// sheet), `{ check: state }` or `{ restart: servedSha }`.
async function lifeScenario(steps, { reportsHead = true, headUnreadable = false } = {}) {
  readout = element('p');
  body.children = [];
  let clock = 0;
  let head = 'aaa1111';
  let minute = 0;
  let live = { ...before };
  let last = null;
  let pending = null;
  let checkState = 'behind';
  await initRestartSheet({
    readout,
    fetchJson: async (url) => (url === '/api/restart' ? { targets: app, last, update: true } : live),
    postJson: async (url) => {
      if (url === '/api/restart/check') return { status: 200, body: { state: checkState, branch: 'main', behind: 1 } };
      if (url === '/api/restart/pull') {
        head = pending;
        return { status: 200, body: { state: 'pulled', sha: head, pulled: 1 } };
      }
      minute += 1;
      live = { git_sha: pending, built_at: '2026-11-21T10:0' + minute + ':00' };
      last = { id: 'r1', state: 'ok', exit_code: 0 };
      if (reportsHead) last.head = headUnreadable ? null : head;
      return accepted;
    },
    sleep: async (ms) => { clock += ms; }, now: () => clock, reload: () => {},
  });
  const card = body.children[0].children[0];
  const block = card.children.find((c) => c.className === 'restart-sheet-update');
  const [checkBtn, status, , pullBtn] = block.children;
  const confirm = card.children[card.children.length - 1].children[0];
  const note = card.children.find((c) => c.className === 'restart-sheet-note');
  const restarts = [];
  for (const step of steps) {
    await readout.listeners.click();
    if (step.pull) {
      checkState = 'behind';
      await checkBtn.listeners.click();
      pending = step.pull;
      await pullBtn.listeners.click();
    } else if (step.move) {
      head = step.move;
    } else if (step.check) {
      checkState = step.check;
      await checkBtn.listeners.click();
    } else {
      const opened = status.textContent;
      const openedNote = note.textContent;
      pending = step.restart;
      confirm.listeners.click();
      await settle();
      restarts.push({ opened, openedNote, note: note.textContent, tone: note.dataset.tone || null });
    }
  }
  return restarts;
}

const result = {
  constants: { timeout: RESTART_TIMEOUT_MS, poll: POLL_INTERVAL_MS },
  outcomes,
  no_targets: await scenario({ targets: [], post: accepted, versions: [before] }),
  no_route: await scenario({ targets: app, post: accepted, versions: [before], getFails: true }),
  restarted: await scenario({
    targets: app, post: accepted, versions: [before, null, fresh],
    records: [null, { id: 'r1', state: 'running' }, { id: 'r1', state: 'ok', exit_code: 0 }],
  }),
  failed: await scenario({
    targets: app, post: accepted, versions: [before],
    records: [null, { id: 'r1', state: 'failed', exit_code: 1, log_tail: ['ERROR: reclaim failed'] }],
  }),
  timed_out: await scenario({ targets: app, post: accepted, versions: [before, null], records: [null] }),
  refused: await scenario({ targets: app, post: { status: 401, body: null }, versions: [before] }),
  busy: await scenario({ targets: app, post: { status: 409, body: { restart_id: 'r0' } }, versions: [before] }),
  warned_once: await scenario({ targets: [risky[1]], post: accepted, versions: [before], records: [null], taps: 1 }),
  // The live count moves between the page load (read 1) and the open (read 2).
  warning_follows_live_state: await scenario({
    targets: [], post: accepted, versions: [before], records: [null], taps: 1,
    targetsAt: (read) => [{ id: 'hub', label: 'Restart hub', warning: 'This ends ' + (read * 3) + ' live sessions.' }],
  }),
  // A read that fails at open keeps the warning the page loaded with.
  warning_kept_when_the_reread_fails: await scenario({
    targets: [], post: accepted, versions: [before], records: [null], taps: 1, failAfter: 1,
    targetsAt: () => [{ id: 'hub', label: 'Restart hub', warning: 'This ends 3 live sessions.' }],
  }),
  picker: await scenario({ targets: risky, post: accepted, versions: [before, fresh],
    records: [null, { id: 'r1', state: 'ok', exit_code: 0 }] }),
  update_hidden_without_server_support: await updateScenario({ update: 'absent', check: null }),
  update_hidden_when_off: await updateScenario({ update: false, check: null }),
  update_in_sync: await updateScenario({ check: { status: 200, body: { state: 'up-to-date', branch: 'main', behind: 0, ahead: 0, subjects: [] } } }),
  update_behind_pull_restart: await updateScenario({
    check: { status: 200, body: { state: 'behind', branch: 'main', behind: 2, ahead: 0, subjects: ['fix b', 'add a'] } },
    pull: { status: 200, body: { state: 'pulled', sha: 'bbb2222', pulled: 2 } },
    restart: true,
    versions: [before, null, { git_sha: 'bbb2222', built_at: '2026-11-21T10:02:00' }],
    records: [null, null, { id: 'r1', state: 'ok', exit_code: 0 }],
  }),
  update_restart_on_the_wrong_sha: await updateScenario({
    check: { status: 200, body: { state: 'behind', branch: 'main', behind: 1, ahead: 0, subjects: ['x'] } },
    pull: { status: 200, body: { state: 'pulled', sha: 'bbb2222', pulled: 1 } },
    restart: true,
    versions: [before, fresh],
    records: [null, null, { id: 'r1', state: 'ok', exit_code: 0 }],
  }),
  update_pull_refused: await updateScenario({
    check: { status: 200, body: { state: 'behind', branch: 'main', behind: 1, ahead: 0, subjects: ['x'] } },
    pull: { status: 200, body: { state: 'refused', reason: 'a restart is running', recovery: 'wait for the restart to finish, then Pull again' } },
  }),
  update_pull_kept: await updateScenario({
    check: { status: 200, body: { state: 'behind', branch: 'main', behind: 1, ahead: 0, subjects: ['x'] } },
    pull: { status: 200, body: { state: 'pulled', sha: 'bbb2222', pulled: 1, restored: ['docs/map.md'] } },
  }),
  installed: await installScenario({ state: 'installed', packages: planned, reason: '' }),
  install_failed: await installScenario({ state: 'failed', packages: planned, reason: 'No matching distribution found for x.' }),
  install_failed_restart_failed: await installScenario(
    { state: 'failed', packages: planned, reason: 'boom' }, [before], { state: 'failed', exit_code: 1 }),
  install_refused: await scenario({ targets: app, post: accepted, versions: [before],
    records: [null, null, { ...runningInstall, steps: [{ id: 'install', state: 'running', text: 'Installing a 1' }] },
      { id: 'r1', state: 'failed', exit_code: null, log_tail: ['pip said no'],
        install: { state: 'failed', packages: planned, reason: 'boom', package: 'a 1', recovery: 'try again' },
        steps: [{ id: 'install', state: 'failed', text: 'Installing a 1 failed', package: 'a 1', reason: 'boom.', recovery: 'try again' }] }] }),
  runner_vanished_installing: await scenario({ targets: app, post: accepted, versions: [before],
    records: [null, null, { id: 'r1', state: 'unknown', steps: [{ id: 'install', state: 'unknown', text: 'Installing a 1' }] }] }),
  steps_done: await scenario({ targets: app, post: accepted, versions: [before, fresh],
    records: [null, null, { id: 'r1', state: 'ok', exit_code: 0, steps: [{ id: 'install', state: 'done', text: 'Installed a 1' }] }] }),
  steps_silent: await scenario({ targets: app, post: accepted, versions: [before, null],
    records: [null, null, { id: 'r1', state: 'running', steps: [{ id: 'install', state: 'running', text: 'Installing a 1' }] }] }),
  nothing_to_install: await scenario({ targets: app, post: accepted, versions: [before, fresh],
    records: [null, null, { id: 'r1', state: 'ok', exit_code: 0, install: { state: 'ok', packages: [], reason: '' } }] }),
  update_with_packages: await updateScenario({
    check: { status: 200, body: { state: 'behind', branch: 'main', behind: 1, ahead: 0, subjects: ['x'], packages: planned } },
    pull: { status: 200, body: { state: 'pulled', sha: 'bbb2222', pulled: 1, installed: ['fleet-helpers @ u'] } },
    restart: true,
    versions: [before, { git_sha: 'bbb2222', built_at: '2026-11-21T10:02:00' }],
    records: [null, null, { id: 'r1', state: 'ok', exit_code: 0, install: { state: 'installed', packages: [planned[1]], reason: '' } }],
  }),
  update_pull_kept_aside: await updateScenario({
    check: { status: 200, body: { state: 'behind', branch: 'main', behind: 1, ahead: 0, subjects: ['x'] } },
    pull: { status: 200, body: { state: 'kept-aside', sha: 'bbb2222', reason: 'could not put back docs/map.md; a copy is kept in T' } },
  }),
  update_states: {
    ahead: updateText({ state: 'ahead', branch: 'main', behind: 0, ahead: 3 }),
    diverged: updateText({ state: 'diverged', branch: 'main', behind: 2, ahead: 1 }),
    dirty: updateText({ state: 'dirty', branch: 'main', behind: 1, ahead: 0 }),
    wrong_branch: updateText({ state: 'wrong-branch', branch: 'main', current: 'feature' }),
    unknown: updateText({ state: 'unknown', branch: 'main', reason: 'git fetch did not finish within 30s' }),
    garbled: updateText({ state: 'synced?' }),
    missing: updateText(null),
    behind_one: updateText({ state: 'behind', branch: 'main', behind: 1 }),
    behind_no_packages: updateText({ state: 'behind', branch: 'main', behind: 1, packages: [] }),
    behind_packages_unknown: updateText({ state: 'behind', branch: 'main', behind: 1, packages: null, packages_reason: 'git show failed' }),
    behind_many_packages: updateText({ state: 'behind', branch: 'main', behind: 1, packages: ['a 1', 'b 1', 'c 1', 'd 1', 'e 1', 'f 1', 'g 1'] }),
  },
  update_check_unreachable: await updateScenario({ check: { status: 500, body: null } }),
  moved_then_checked: await lifeScenario([
    { pull: 'bbb2222' }, { restart: 'bbb2222' }, { move: 'ccc3333' }, { check: 'up-to-date' }, { restart: 'ccc3333' },
  ]),
  moved_after_pull_unchecked: await lifeScenario([{ pull: 'bbb2222' }, { move: 'ccc3333' }, { restart: 'ccc3333' }]),
  older_than_checkout: await lifeScenario([{ move: 'ccc3333' }, { restart: 'bbb2222' }]),
  head_unreadable: await lifeScenario([{ restart: 'aaa1111' }], { headUnreadable: true }),
  no_head_moved_then_checked: await lifeScenario([
    { pull: 'bbb2222' }, { restart: 'bbb2222' }, { move: 'ccc3333' }, { check: 'up-to-date' }, { restart: 'ccc3333' },
  ], { reportsHead: false }),
  no_head_after_a_matched_restart: await lifeScenario(
    [{ pull: 'bbb2222' }, { restart: 'bbb2222' }, { move: 'ccc3333' }, { restart: 'ccc3333' }], { reportsHead: false }),
  no_head_unknown_check_keeps_the_pull: await lifeScenario(
    [{ pull: 'bbb2222' }, { check: 'unknown' }, { restart: 'aaa1111' }], { reportsHead: false }),
  sha_matches: [shaMatches('bbb2222', 'bbb2222'), shaMatches('bbb22224', 'bbb2222'), shaMatches('aaa1111', 'bbb2222'), shaMatches('', 'b')],
};

process.stdout.write(JSON.stringify(result));
