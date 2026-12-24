// The gallery's data structure group: a database with both kinds of link, one
// with none and one that could not be read, from stubbed answers (no server, no
// file). Imported by demo-settings.js; it links its own stylesheet.
import { initDataStructure } from '../data/data-structure/data-structure.js';

const link = document.createElement('link');
link.rel = 'stylesheet';
link.href = '../data/data-structure/data-structure.css';
document.head.appendChild(link);

const column = (name, type, extra) => ({ name, type, pk: 0, not_null: false, generated: false, ...extra });
const id = column('id', 'INTEGER', { pk: 1 });
const table = (name, ...columns) => ({ name, kind: 'table', columns: [id, ...columns], indexes: [] });
const join = (from, columnName, to, kind, extra) => ({
  from, columns: [columnName], to, to_columns: ['id'], kind, one: false, optional: false, known: true, ...extra,
});

const SHOP = {
  id: 'shop', label: 'Shop', state: 'ok', reason: null,
  tables: [
    table('categories', column('name', 'TEXT', { not_null: true }), column('parent_id', 'INTEGER')),
    table('customers', column('email', 'TEXT', { not_null: true })),
    table('order_items', column('order_id', 'INTEGER', { not_null: true }), column('product_id', 'INTEGER')),
    table('orders', column('customer_id', 'INTEGER', { not_null: true }), column('placed_at', 'TEXT')),
    { ...table('products', column('category_id', 'INTEGER'), column('title', 'TEXT')),
      indexes: [{ name: 'products_title', unique: true, origin: 'c', partial: false, columns: ['title'] }] },
    table('settings', column('value', 'TEXT')),
    { name: 'sales_by_day', kind: 'view', columns: [column('day', 'TEXT'), column('total', 'REAL')], indexes: [] },
  ],
  links: [
    join('categories', 'parent_id', 'categories', 'declared', { optional: true }),
    join('order_items', 'order_id', 'orders', 'declared'),
    join('order_items', 'product_id', 'products', 'inferred', { optional: true }),
    join('orders', 'customer_id', 'customers', 'declared'),
    join('products', 'category_id', 'categories', 'inferred', { optional: true }),
  ],
};
const NOTES = {
  id: 'notes', label: 'Notes', state: 'ok', reason: null,
  tables: [table('notes', column('body', 'TEXT')), table('tags', column('name', 'TEXT'))], links: [],
};
const GONE = { id: 'gone', label: 'Archive', state: 'unknown', reason: 'missing', tables: null, links: null };

const head = document.createElement('h3');
head.className = 'settings-group-label';
head.id = 'demoStructureHead';
head.textContent = 'Data structure';
const group = document.createElement('section');
group.className = 'card settings-group';
group.id = 'demoStructure';
group.setAttribute('aria-labelledby', head.id);
document.getElementById('demoSettings').append(head, group);

initDataStructure(group, {
  fetchJson: async () => ({ databases: [SHOP, NOTES, GONE] }),
  // The gallery keeps the copied text where the harness can read it.
  copyText: async (text) => { group.dataset.copied = text; },
}).refresh();
