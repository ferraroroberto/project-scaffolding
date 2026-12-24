// The gallery's Security group: the real group markup from
// security-settings.html, bound with stubbed answers (no server). A save
// answers `restart_needed: true` when the group carries `data-restart`, and
// "Restart now" opens nothing. Imported by demo-settings.js; it links its own
// stylesheet.
import { bindSecuritySettings } from '../access/security-settings/security-settings.js';

const link = document.createElement('link');
link.rel = 'stylesheet';
link.href = '../access/security-settings/security-settings.css';
document.head.appendChild(link);

const body = document.getElementById('demoSettings');
const markup = await (await fetch('../access/security-settings/security-settings.html')).text();
const parsed = new DOMParser().parseFromString(markup, 'text/html');
const head = parsed.querySelector('.settings-group-label');
const group = parsed.querySelector('.settings-group');
group.id = 'demoSecurity';
body.append(head, group);

let stored = false;
await bindSecuritySettings(group.querySelector('#securityPasswordRow'), {
  fetchJson: async () => ({ configured: stored }),
  postJson: async () => {
    stored = true;
    return { status: 200, body: { restart_needed: 'restart' in group.dataset } };
  },
  restart: async () => {},
});
