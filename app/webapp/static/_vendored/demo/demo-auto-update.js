// The gallery's "Update automatically" row: the real row markup from
// auto-update.html, bound with stubbed answers (no server). A check sets
// `data-answer` on the group to the status the next save should get.
// Imported by demo-settings.js; it links its own stylesheet.
import { bindAutoUpdate } from '../shell/auto-update/auto-update.js';

const link = document.createElement('link');
link.rel = 'stylesheet';
link.href = '../shell/auto-update/auto-update.css';
document.head.appendChild(link);

const body = document.getElementById('demoSettings');
const head = document.createElement('h3');
head.className = 'settings-group-label';
head.id = 'demoAutoUpdateHead';
head.textContent = 'Updates';
const group = document.createElement('section');
group.className = 'card settings-group';
group.id = 'demoAutoUpdate';
group.setAttribute('aria-labelledby', head.id);
body.append(head, group);

const markup = await (await fetch('../shell/auto-update/auto-update.html')).text();
const row = new DOMParser().parseFromString(markup, 'text/html').getElementById('autoUpdateRow');
group.append(row);

await bindAutoUpdate(row, {
  fetchJson: async () => ({ enabled: false }),
  postJson: async () => {
    const status = Number(group.dataset.answer || 200);
    return { status, body: status === 200 ? { enabled: true } : {} };
  },
});
