// Loads the real vendored data-structure modules under Node and prints, as JSON,
// what answers read as, the Mermaid text and the diagram layouts;
// tests/unit/widgets/test_data_structure_view.py asserts on it.

import { pathToFileURL } from 'node:url';
import path from 'node:path';

const FOLDER = process.argv[2];
const load = (name) => import(pathToFileURL(path.join(FOLDER, name)).href);
console.warn = () => {};

function element(tag) {
  return {
    tagName: tag, children: [], attributes: {}, dataset: {}, style: {}, className: '', textContent: '', innerHTML: '',
    disabled: false,
    setAttribute(k, v) { this.attributes[k] = String(v); },
    append(...kids) { this.children.push(...kids); },
    replaceChildren(...kids) { this.children = kids; },
    insertAdjacentHTML() {},
    addEventListener() {},
  };
}
globalThis.document = { createElement: element };

const { describeDatabase, initDataStructure } = await load('data-structure.js');
const { mermaidText, schemaModel } = await load('schema-model.js');
const { layoutAll, layoutFocus } = await load('schema-diagram.js');

const table = (name, ...columns) => ({
  name, kind: 'table', indexes: [], columns: columns.map(([c, type, pk]) => ({ name: c, type, pk: pk || 0 })),
});
const link = (from, column, to, kind, extra) => ({
  from, columns: [column], to, to_columns: ['id'], kind, one: false, optional: false, known: true, ...extra,
});
const shop = {
  id: 'shop', label: 'Shop', state: 'ok',
  tables: [
    table('users', ['id', 'INTEGER', 1]),
    table('odd "name"', ['id', '', 1], ['2nd col', 'VARCHAR(20)'], ['user_id', 'INTEGER']),
    table('profiles', ['user', 'INTEGER', 1]),
    table('alone', ['v', 'TEXT']),
  ],
  links: [
    link('odd "name"', 'user_id', 'users', 'inferred', { optional: true }),
    link('profiles', 'user', 'users', 'declared', { one: true }),
    link('odd "name"', 'gone', 'nowhere', 'declared', { known: false }),
  ],
};
const model = schemaModel(shop);

// A dense schema: every kind of shape a layout must hold.
const names = Array.from({ length: 24 }, (_, i) => 'table_' + i);
const dense = schemaModel({
  tables: names.map((name) => table(name, ['id', 'INTEGER', 1])),
  links: [
    ...names.slice(1, 18).map((name, i) => link(name, 'p_id', names[Math.floor(i / 3)], 'declared')),
    ...names.slice(2, 12).map((name) => link(name, 'root_id', names[0], 'inferred')),
    link(names[0], 'loop_id', names[7], 'declared'),
    link(names[3], 'parent_id', names[3], 'declared'),
    link(names[5], 'other_id', names[0], 'declared'),
  ],
});
const picture = (layout) => ({
  width: layout.width, height: layout.height, boxes: layout.boxes,
  edges: layout.edges.map((edge) => ({ from: edge.link.from, to: edge.link.to, points: edge.points })),
});
const layouts = {};
for (const width of [280, 316, 736]) {
  for (const scale of [1, 1.25]) {
    layouts['all ' + width + ' ' + scale] = picture(layoutAll(dense, width, scale));
    layouts['focus ' + width + ' ' + scale] = picture(layoutFocus(dense, names[0], width, scale));
  }
}
layouts.none = picture(layoutAll(schemaModel({ tables: [], links: [] }), 316));

const shown = (group) => group.children.map((row) => ({
  label: row.children[0].textContent, word: row.children[1].textContent, state: row.dataset.state,
  disabled: row.disabled, track: row.attributes['data-track'],
}));
async function scenario(answers, options) {
  const group = element('section');
  let n = 0;
  const structure = initDataStructure(group, { fetchJson: () => answers[n++](), ...options });
  const seen = [];
  for (let i = 0; i < answers.length; i += 1) {
    const running = structure.refresh();
    const same = structure.refresh() === running;
    const during = shown(group);
    await running;
    seen.push({ same, during, after: shown(group) });
  }
  return seen;
}
const ok = () => Promise.resolve({ databases: [shop] });
const scenarios = {
  failsFirst: await scenario([() => Promise.reject(new Error('HTTP 500'))]),
  failsAfterGood: await scenario([ok, () => Promise.reject(new Error('HTTP 401'))]),
  throwsAtOnce: await scenario([() => { throw new Error('offline'); }]),
  emptyAnswer: await scenario([() => Promise.resolve({ databases: [] })]),
  notAnAnswer: await scenario([() => Promise.resolve('<html>')]),
  late: await scenario([() => new Promise(() => {})], { timeoutMs: 10 }),
};

const word = ({ state, word: said, note, model: has }) => ({ state, word: said, note, model: Boolean(has) });
console.log(JSON.stringify({
  views: {
    ok: word(describeDatabase(shop)),
    one: word(describeDatabase({ state: 'ok', tables: [shop.tables[0]], links: [] })),
    empty: word(describeDatabase({ state: 'ok', tables: [], links: [] })),
    halfAnswer: word(describeDatabase({ state: 'ok', tables: null, links: null })),
    newState: word(describeDatabase({ ...shop, state: 'stale' })),
    newReason: word(describeDatabase({ state: 'unknown', reason: 'toString' })),
    missing: word(describeDatabase({ state: 'unknown', reason: 'missing' })),
    nothing: word(describeDatabase(null)),
  },
  mermaid: mermaidText(model),
  focused: mermaidText(model, 'profiles'),
  layouts,
  scenarios,
}));
