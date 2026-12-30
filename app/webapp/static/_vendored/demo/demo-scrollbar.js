// The page scrollbar's inner cases: a full-bleed list, a rounded list and a textarea.
const lines = Array.from({ length: 8 }, (_, i) => i + 1);

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

function list(id, className, label) {
  const rows = lines.map((i) => el('li', {}, `Row ${i}`));
  return el('ul', { id, class: className, tabindex: '0', 'aria-label': label }, ...rows);
}

document.getElementById('demoScrollbar').replaceWith(
  el('h2', {}, 'scrollbar (the page, a full-bleed list, a rounded list and a textarea)'),
  list('demoScrollBleed', 'demo-scroll', 'Full-bleed list'),
  list('demoScrollInset', 'card demo-scroll', 'Rounded list'),
  el(
    'textarea',
    { id: 'demoScrollTextarea', rows: '3', 'aria-label': 'Scrolling textarea' },
    lines.map((i) => `Line ${i}`).join('\n'),
  ),
);
