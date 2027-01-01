// The option list as a picker: built from data, with a glyph, a meta, a selected and an off row.
import { optionListEl } from '../controls/option-list/option-list.js';

function el(tag, text, attrs = {}) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.textContent = text;
  return node;
}

const chosen = el('p', 'Chosen: sage', {
  id: 'demoOptionChosen',
  style: 'margin: 0; color: var(--muted); font-size: var(--font-body-sm);',
});

const list = optionListEl(
  [
    { value: 'basil', label: 'Basil', meta: '3 pots', glyph: 'file-text' },
    { value: 'sage', label: 'Sage', meta: '1 pot', glyph: 'file-text' },
    { value: 'mint', label: 'Mint', meta: 'none left', glyph: 'file-text', disabled: true },
    { value: 'thyme', label: 'Thyme', meta: '2 pots', glyph: 'file-text' },
  ],
  { label: 'Herb', value: 'sage', onPick: (value) => { chosen.textContent = `Chosen: ${value}`; } },
);
list.id = 'demoOptionList';

const card = el('div', '', { class: 'card', style: 'display: flex; flex-direction: column; gap: var(--space-sm);' });
card.append(list, chosen);

document.getElementById('demoOptionListHost').replaceWith(
  el('h2', 'option-list (one choice from a list: arrows move, Enter picks)'),
  card,
);
