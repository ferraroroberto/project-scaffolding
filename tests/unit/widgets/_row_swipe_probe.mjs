// Runs the vendored swipe module's pure decisions under Node and prints them as
// JSON; tests/unit/widgets/test_row_swipe.py asserts on it.

import { pathToFileURL } from 'node:url';

const { SWIPE, lockAxis, startsInEdge, clampOffset, isArmed, release } =
  await import(pathToFileURL(process.argv[2]).href);

const FUNCS = { lockAxis, startsInEdge, clampOffset, isArmed, release };
const calls = JSON.parse(process.argv[3]);
console.log(JSON.stringify({ SWIPE, results: calls.map(([fn, ...args]) => FUNCS[fn](...args)) }));
