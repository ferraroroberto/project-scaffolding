// Drives the real recorder.js against a fake MediaRecorder and getUserMedia and
// asserts each take path; exits non-zero on the first failed assertion.
// Run by tests/unit/widgets/test_recorder.py with the recorder's path as argv[2].

import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';

const { createRecorder, createTakeFeed, createTakeTiming, pickAudioMime } =
  await import(pathToFileURL(process.argv[2]).href);

function fakeEnv() {
  const env = { stopped: 0, recorders: [], grant: null };
  env.mediaDevices = {
    getUserMedia: function () {
      return new Promise(function (resolve, reject) { env.grant = { resolve, reject }; });
    },
  };
  env.stream = function () {
    return { getTracks: function () { return [{ stop: function () { env.stopped += 1; } }]; } };
  };
  env.MediaRecorder = class {
    constructor(stream) {
      this.stream = stream;
      this.mimeType = 'audio/webm';
      this.listeners = {};
      this.started = null;
      env.recorders.push(this);
    }
    static isTypeSupported(t) { return t === 'audio/webm'; }
    addEventListener(name, fn) { this.listeners[name] = fn; }
    start(ms) { this.started = ms; }
    stop() { this.emit('data', 'tail'); this.listeners.stop(); }
    emit(_k, text) { this.listeners.dataavailable({ data: new Blob([text]) }); }
    chunk(text) { this.emit('data', text); }
  };
  return env;
}

async function text(blob) { return blob.text(); }
const tick = () => new Promise((r) => setTimeout(r, 0));

function harness(openSession) {
  const env = fakeEnv();
  const seen = { recording: 0, ends: [], errors: [], logs: [] };
  const rec = createRecorder({
    env, openSession,
    log: (m) => seen.logs.push(m),
    onRecording: () => { seen.recording += 1; },
    onEnd: (e) => seen.ends.push(e),
    onError: (exc, stage) => seen.errors.push([exc.message, stage]),
  });
  return { env, seen, rec };
}

// Recording starts when the mic is granted, before the session answers; the
// chunks recorded meanwhile are flushed to the sink in order, then new ones pass through.
{
  let answer;
  const sent = [];
  const { env, seen, rec } = harness(() => new Promise((r) => { answer = r; }));
  const started = rec.start();
  assert.equal(rec.state, 'arming');
  env.grant.resolve(env.stream());
  assert.equal(await started, true, 'start resolves with the session still unanswered');
  assert.equal(rec.state, 'recording');
  assert.equal(seen.recording, 1);
  assert.equal(env.recorders[0].started, 1000, 'always sliced at the chunk cadence');
  env.recorders[0].chunk('a');
  env.recorders[0].chunk('b');
  answer((c) => sent.push(c));
  await tick();
  assert.equal(sent.length, 2, 'chunks held before the session opened are flushed');
  assert.equal(await text(sent[0]), 'a');
  assert.equal(await text(sent[1]), 'b');
  env.recorders[0].chunk('c');
  assert.equal(await text(sent[2]), 'c');
  assert.equal(rec.stop(), true);
  assert.equal(env.stopped, 1, 'the mic is released');
  assert.equal(rec.state, 'idle');
  assert.equal(seen.ends.length, 1);
  assert.equal(seen.ends[0].streamed, true);
  assert.equal(seen.ends[0].blob, null, 'a streamed take has no single upload');
  assert.equal(await text(sent[3]), 'tail', 'the final chunk reaches the session');
  assert.match(seen.logs[0], /mic \d+ ms, recording \d+ ms, first chunk \d+ ms, session \d+ ms \(streamed\)/);
}

// A session that never opens: the whole take goes up as one blob, in order.
{
  const { env, seen, rec } = harness(async () => null);
  const started = rec.start();
  env.grant.resolve(env.stream());
  await started;
  env.recorders[0].chunk('a');
  await tick();
  env.recorders[0].chunk('b');
  rec.stop();
  const end = seen.ends[0];
  assert.equal(end.reason, 'stop');
  assert.equal(end.streamed, false);
  assert.equal(await text(end.blob), 'abtail');
  assert.equal(end.blob.type, 'audio/webm');
  assert.match(seen.logs[0], /session \d+ ms \(none, single upload\)/);
}

// A session that throws counts as not opened.
{
  const { env, seen, rec } = harness(async () => { throw new Error('down'); });
  const started = rec.start();
  env.grant.resolve(env.stream());
  await started;
  await tick();
  rec.stop();
  assert.equal(await text(seen.ends[0].blob), 'tail');
}

// A stop while the session is still opening aborts the open and sends one upload;
// an answer that arrives afterwards is dropped.
{
  let signal;
  let answer;
  const sent = [];
  const { env, seen, rec } = harness((s) => new Promise((r) => { signal = s; answer = r; }));
  const started = rec.start();
  env.grant.resolve(env.stream());
  await started;
  env.recorders[0].chunk('a');
  rec.stop();
  assert.equal(signal.aborted, true);
  answer((c) => sent.push(c));
  await tick();
  assert.deepEqual(sent, [], 'a late session gets nothing');
  assert.equal(await text(seen.ends[0].blob), 'atail');
  assert.match(seen.logs[0], /still opening at the stop, single upload/);
}

// No openSession at all is the single-upload recorder.
{
  const env = fakeEnv();
  const ends = [];
  const rec = createRecorder({ env, log() {}, onEnd: (e) => ends.push(e) });
  const started = rec.start();
  env.grant.resolve(env.stream());
  await started;
  rec.stop();
  assert.equal(await text(ends[0].blob), 'tail');
}

// Cancel while recording: the mic is released, the audio dropped, no upload.
{
  const { env, seen, rec } = harness(async () => null);
  const started = rec.start();
  env.grant.resolve(env.stream());
  await started;
  env.recorders[0].chunk('a');
  assert.equal(rec.cancel(), true);
  assert.equal(env.stopped, 1);
  assert.equal(seen.ends[0].reason, 'cancel');
  assert.equal(seen.ends[0].blob, null);
  assert.equal(rec.state, 'idle');
}

// Cancel while the permission prompt is up: the grant is handed back unused.
{
  const { env, seen, rec } = harness(async () => null);
  const started = rec.start();
  assert.equal(rec.cancel(), true);
  env.grant.resolve(env.stream());
  assert.equal(await started, false);
  assert.equal(env.stopped, 1, 'the late grant is released');
  assert.equal(env.recorders.length, 0, 'no recorder was built');
  assert.equal(seen.recording, 0);
  assert.equal(seen.ends[0].reason, 'cancel');
  assert.equal(rec.state, 'idle');
}

// Double taps: a second start, and a second stop or cancel, do nothing.
{
  const { env, seen, rec } = harness(async () => null);
  const first = rec.start();
  assert.equal(await rec.start(), false, 'start while arming is refused');
  assert.equal(rec.stop(), false, 'stop while arming is ignored');
  env.grant.resolve(env.stream());
  await first;
  assert.equal(await rec.start(), false, 'start while recording is refused');
  assert.equal(env.recorders.length, 1);
  assert.equal(rec.stop(), true);
  assert.equal(rec.stop(), false);
  assert.equal(rec.cancel(), false);
  assert.equal(env.stopped, 1, 'released once');
  assert.equal(seen.ends.length, 1, 'one end per take');
}

// A new take after one ended starts clean.
{
  const { env, seen, rec } = harness(async () => null);
  for (let i = 0; i < 2; i++) {
    const started = rec.start();
    env.grant.resolve(env.stream());
    assert.equal(await started, true);
    rec.stop();
  }
  assert.equal(seen.ends.length, 2);
  assert.equal(env.stopped, 2);
}

// A refused mic reports once and leaves the recorder ready for the next tap.
{
  const { env, seen, rec } = harness(async () => null);
  const started = rec.start();
  env.grant.reject(new Error('denied'));
  assert.equal(await started, false);
  assert.deepEqual(seen.errors, [['denied', 'mic']]);
  assert.equal(rec.state, 'idle');
  assert.equal(seen.ends.length, 0);
}

// A recorder that cannot be built releases the mic it was granted.
{
  const { env, seen, rec } = harness(async () => null);
  env.MediaRecorder = class { constructor() { throw new Error('no codec'); } static isTypeSupported() { return false; } };
  const started = rec.start();
  env.grant.resolve(env.stream());
  assert.equal(await started, false);
  assert.equal(env.stopped, 1);
  assert.deepEqual(seen.errors, [['no codec', 'recorder']]);
  assert.equal(rec.state, 'idle');
}

// The device ending the recording by itself ends the take like a stop.
{
  const { env, seen, rec } = harness(async () => null);
  const started = rec.start();
  env.grant.resolve(env.stream());
  await started;
  env.recorders[0].chunk('a');
  env.recorders[0].listeners.stop();
  assert.equal(env.stopped, 1);
  assert.equal(seen.ends[0].reason, 'stop');
  assert.equal(rec.state, 'idle');
}

// The feed holds in order, flushes once, passes through, and gives back what it held.
{
  const feed = createTakeFeed();
  feed.push('a');
  feed.push('b');
  const sent = [];
  assert.equal(feed.connect((c) => sent.push(c)), 2);
  feed.push('c');
  assert.deepEqual(sent, ['a', 'b', 'c']);
  assert.deepEqual(feed.take(), []);
  const lone = createTakeFeed();
  lone.push('x');
  assert.deepEqual(lone.take(), ['x']);
  assert.deepEqual(lone.take(), []);
}

// Timing: ms since the tap, first mark wins, unreached steps left out.
{
  let t = 1000;
  const timing = createTakeTiming(() => t);
  t = 1040;
  timing.mark('mic');
  t = 1045;
  timing.mark('recording');
  t = 1500;
  timing.mark('mic');
  t = 3100;
  timing.mark('session', 'streamed');
  assert.equal(timing.ms('mic'), 40);
  assert.equal(timing.ms('first chunk'), null);
  assert.equal(timing.line(),
    '[dictation] timing from tap: mic 40 ms, recording 45 ms, session 2100 ms (streamed)');
  assert.equal(createTakeTiming(() => 0).line(), '[dictation] timing from tap: no step reached');
}

// The MIME ladder takes the first supported entry and '' when none is.
{
  assert.equal(pickAudioMime({ isTypeSupported: (t) => t === 'audio/mp4' }), 'audio/mp4');
  assert.equal(pickAudioMime({ isTypeSupported: () => false }), '');
  assert.equal(pickAudioMime({}), '');
}

console.log('ok');
