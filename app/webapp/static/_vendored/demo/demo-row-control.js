// The row control's text, date, link and add rows on an edit surface, and the
// number rows of the gallery's Settings page wired to the shared check.
import { icon } from '../shell/icons/icons.js';
import { bindDateRow } from '../controls/row-control/date-row.js';
import { bindNumberRow } from '../controls/row-control/number-row.js';

const chevron = icon('chevron-down', 'settings-row-chevron');

const rows = document.createElement('div');
rows.id = 'demoRowControl';
rows.className = 'card';
rows.dataset.rowSurface = 'edit';
// security-exempt: constant sample markup, no value from outside this file
rows.innerHTML = `
  <div class="row-control-group">
    <label class="settings-row row-control" id="demoRowPick">${icon('folder', 'settings-row-icon')}
      <span class="settings-row-label">Project</span>
      <select data-track="demo.row.pick" class="settings-row-select"><option>Garden</option><option>Kitchen</option></select>${chevron}</label>
    <label class="settings-row row-control" id="demoRowText">${icon('code-xml', 'settings-row-icon')}
      <span class="settings-row-label">Code</span>
      <input data-track="demo.row.text" type="text" class="row-control-input" placeholder="None"></label>
    <label class="settings-row row-control" id="demoRowNumber">${icon('timer', 'settings-row-icon')}
      <span class="settings-row-label">Every</span>
      <span class="settings-row-number"><input data-track="demo.row.number" class="settings-row-input" type="text" inputmode="numeric"
        pattern="[0-9]*" data-min="1" data-max="99" value="2" aria-describedby="demoRowNumberError">
        <span class="settings-row-unit">weeks</span></span>
      <span class="row-control-error" id="demoRowNumberError" role="alert" hidden></span></label>
    <div class="settings-row row-control row-control-dated" id="demoRowDate">${icon('calendar-days', 'settings-row-icon')}
      <span class="settings-row-label">Starts</span>
      <input data-track="demo.row.date" type="text" class="row-control-input" placeholder="No date" aria-label="Starts">
      <button data-track="demo.row.date-pick" type="button" class="icon-button" aria-label="Pick a start date">${icon('calendar-days')}</button>
      <input data-track="demo.row.date-native" type="date" class="row-control-date" tabindex="-1" aria-hidden="true"></div>
    <button data-track="demo.row.add" type="button" class="settings-row row-control row-control-add" id="demoRowAdd">${icon('plus', 'settings-row-icon')}
      <span class="settings-row-label">Add blocker</span></button>
    <label class="settings-row row-control row-control-add" id="demoRowAddInput">${icon('plus', 'settings-row-icon')}
      <input data-track="demo.row.add-input" type="text" class="row-control-input" placeholder="Add child task" aria-label="Add child task"></label>
  </div>
  <h3 class="settings-group-label" style="margin: var(--space-md) var(--space-md) var(--space-sm)">Info</h3>
  <div class="row-control-group" id="demoRowInfo">
    <div class="settings-row" id="demoRowFact">${icon('clock', 'settings-row-icon')}
      <span class="settings-row-label">Created</span>
      <span class="settings-row-value">2 May</span></div>
    <div class="settings-row row-control" id="demoRowLinks">${icon('link', 'settings-row-icon')}
      <span class="settings-row-label">Links</span>
      <span class="row-control-links"><a data-track="demo.row.link-a" class="reference-link" href="#demoRowControl">Planting plan</a>
        <a data-track="demo.row.link-b" class="reference-link" href="#demoRowControl">Seed list</a></span></div>
  </div>`;

const title = document.createElement('h2');
title.textContent = 'row-control (picker, text, number, date and add rows on an edit surface, then its Info group)';
document.getElementById('demoSettingsPage').before(title, rows);

window.__rowSaves = [];
const save = (n) => window.__rowSaves.push(n);
['demoSettingsNumber', 'demoSettingsNumber2'].forEach((id) => bindNumberRow(document.getElementById(id), save));
bindNumberRow(rows.querySelector('.settings-row-input'), save);
bindDateRow(rows.querySelector('#demoRowDate'), (day) => window.__rowSaves.push(day));
