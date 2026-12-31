// The action-row's opt-in parts: status marks, swipe actions and the whole-row states, on two lists and a table.
import { icon } from '../shell/icons/icons.js';
import { statusMark } from '../controls/action-row/status-mark.js';
import { attachSwipe, swipeInProgress } from '../controls/action-row/swipe.js';

const HOST = `
  <h2>action-row parts (status mark, swipe on touch; whole-row states: hover, press or tab to a row, open and selected at rest)</h2>
  <div class="card action-list" id="demoRowParts"><ul class="action-rows"></ul></div>
  <div class="card action-list" style="margin-top: var(--gap);">
    <table id="demoRowTable" style="width: 100%; border-collapse: collapse;"><tbody>
      <tr class="row-hover" id="demoTableRow"><td style="padding: 12px 14px;">Table row</td><td><span class="action-row-meta">12 rows</span></td></tr>
      <tr class="row-hover is-selected" id="demoTableSelected"><td style="padding: 12px 14px;">Selected</td><td><span class="action-row-meta">3 rows</span></td></tr>
    </tbody></table>
  </div>
  <ul class="card" style="margin-top: var(--gap); padding: 0; list-style: none; overflow: hidden;">
    <li class="row-hover" id="demoPlainRow" style="display: flex; align-items: center; padding: 0 14px;">
      <button type="button" class="row-main" data-track="demo.row-parts.plain" style="flex: 1; min-height: 44px; padding: 0; border: 0; background: none; color: inherit; font: inherit; text-align: left;">Another list's row <span class="action-row-meta">not an action-row</span></button>
      <button type="button" class="icon-button" data-track="demo.row-parts.plain-more" aria-label="More">${icon('ellipsis-vertical')}</button>
    </li>
  </ul>`;

const log = [];

function row(id, title, meta, state, className = '') {
  const li = document.createElement('li');
  li.className = `action-row ${className}`.trim();
  li.id = id;
  li.innerHTML = `
    <button type="button" class="action-row-main" data-track="demo.row-parts.open">
      <span class="action-row-title"></span><span class="action-row-meta"></span>
    </button>
    <button type="button" class="icon-button action-row-kebab" data-track="demo.row-parts.kebab"
            aria-haspopup="menu" aria-expanded="false"></button>`;
  li.querySelector('.action-row-title').textContent = title;
  li.querySelector('.action-row-meta').textContent = meta;
  li.querySelector('.action-row-kebab').innerHTML = icon('ellipsis-vertical');
  li.querySelector('.action-row-kebab').setAttribute('aria-label', `More actions for ${title}`);
  const mark = statusMark(state);
  if (mark) li.querySelector('.action-row-kebab').before(mark);
  li.querySelector('.action-row-main').addEventListener('click', () => log.push(`${id}:open`));
  return li;
}

// A row of facts: its main part is no control, so it has no states.
function facts(li) {
  const main = document.createElement('div');
  main.className = 'action-row-main';
  main.append(...li.querySelector('.action-row-main').children);
  li.querySelector('.action-row-main').replaceWith(main);
  return li;
}

function swipe(li, trailing = {}) {
  attachSwipe(li, {
    leading: { label: 'Resume', glyph: 'play', onCommit: (via) => log.push(`${li.id}:resume:${via}`) },
    trailing: { label: 'Stop', glyph: 'square', tone: 'danger', onCommit: (via) => log.push(`${li.id}:stop:${via}`), ...trailing },
  });
  return li;
}

const mount = document.getElementById('demoRowPartsMount');
mount.innerHTML = HOST;
const list = mount.querySelector('.action-rows');
list.append(
  swipe(row('demoPartRunning', 'Running lane', 'Started 2h ago', 'running')),
  swipe(row('demoPartWaiting', 'Waiting lane', 'Asked 5 min ago', 'waiting'),
    { label: 'New', glyph: 'plus', tone: 'neutral', disabled: true, reason: 'Not now' }),
  row('demoPartStopping', 'Stopping lane', 'Stop sent', 'stopping', 'is-open'),
  row('demoPartUnknown', 'Unread lane', 'Last seen 1h ago', 'unknown', 'is-selected'),
  facts(row('demoPartPlain', 'Plain lane', 'Opens nothing', '')),
  swipe(row('demoPartLast', 'Last lane', 'Rounded by its card', '', 'is-selected')),
);
window.demoRowParts = { log, busy: () => swipeInProgress(list) };
