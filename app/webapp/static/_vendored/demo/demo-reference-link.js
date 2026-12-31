// The reference link in its three places: running text, one per row, and a truncating name.
import { icon } from '../shell/icons/icons.js';

const LONG_NAME = 'a-very-long-model-name-that-cannot-fit-the-cell';

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

function link(text, attrs = {}) {
  return el('button', { type: 'button', class: 'reference-link', ...attrs }, text);
}

function row(child, style = '') {
  return el('li', { style: `display: flex; align-items: center; min-height: var(--row-sm);${style}` }, child);
}

const prose = el(
  'p',
  { id: 'demoRefProse', style: 'margin: 0;' },
  'This report is grounded on ',
  link('Net revenue'),
  ' and refreshes nightly.',
);

const truncated = el(
  'button',
  { type: 'button', class: 'reference-link', id: 'demoRefTruncate', title: LONG_NAME },
  el('span', { class: 'reference-link-text reference-link-text--truncate' }, LONG_NAME),
);

const list = el(
  'ul',
  { id: 'demoRefList', style: 'list-style: none; margin: 0; padding: 0;' },
  row(link('monthly_close.py')),
  row(el('a', { class: 'reference-link', href: '#demoRefProse' }, 'Issue 12')),
  row(truncated, ' max-width: 14rem;'),
);

truncated.insertAdjacentHTML('afterbegin', icon('file-text'));

document.getElementById('demoReferenceLink').replaceWith(
  el('h2', {}, 'reference-link (a name that opens what it names: in running text, in rows, truncating)'),
  el('div', { class: 'card', style: 'display: flex; flex-direction: column;' }, prose, list),
);
