// The detail pane over an invented list: one long detail, so its header is seen to stay.
import { bindDetailPane } from '../surfaces/detail-pane/detail-pane.js';

const HERBS = [
  { name: 'Basil', meta: '3 pots', lines: 40 },
  { name: 'Sage', meta: '1 pot', lines: 2 },
  { name: 'Mint', meta: 'None left', lines: 2 },
  { name: 'Thyme', meta: '2 pots', lines: 2 },
];

document.getElementById('demoDetailPaneHost').outerHTML = `
  <h2>detail-pane (beside the list when wide, a sheet otherwise)</h2>
  <div class="detail-split" id="demoDetailSplit" style="--detail-split-h: 360px;">
    <div class="detail-split-list">
      <div class="card action-list"><ul class="action-rows" id="demoDetailRows"></ul></div>
    </div>
    <aside class="card detail-pane" id="demoDetailPane" aria-label="Herb details">
      <div class="empty-state">
        <svg class="icon empty-state-icon" aria-hidden="true"><use href="#i-file-text"></use></svg>
        <p class="empty-state-message">Choose a herb to see its details</p>
      </div>
    </aside>
    <dialog class="detail-dialog detail-sheet" id="demoDetailSheet" aria-labelledby="demoDetailTitle" data-track-view="demo-herb">
      <div class="detail-card">
        <div class="detail-header">
          <h2 id="demoDetailTitle" tabindex="-1" autofocus></h2>
          <button type="button" class="icon-button detail-close" aria-label="Close" data-track="demo-herb-close">
            <svg class="icon" aria-hidden="true"><use href="#i-x"></use></svg>
          </button>
        </div>
        <div class="detail-body"></div>
      </div>
    </dialog>
  </div>`; // security-exempt: constant markup, no data in it

function el(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text || '';
  return node;
}

function bodyOf(herb) {
  const body = el('div', '');
  for (let i = 1; i <= herb.lines; i += 1) body.append(el('p', '', `${herb.name}, note ${i}`));
  return body;
}

const rows = document.getElementById('demoDetailRows');
const pane = bindDetailPane(document.getElementById('demoDetailSplit'));
window.__detailPane = pane;

for (const herb of HERBS) {
  const row = el('li', 'action-row');
  const main = el('button', 'action-row-main');
  main.type = 'button';
  main.dataset.track = 'demo-herb-open';
  main.append(el('span', 'action-row-title', herb.name), el('span', 'action-row-meta', herb.meta));
  main.addEventListener('click', () => pane.open(row, { title: herb.name, body: bodyOf(herb) }));
  row.append(main);
  rows.append(row);
}
