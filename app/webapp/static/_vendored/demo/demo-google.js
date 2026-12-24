// The gallery's Google connection group: one row per state, appended to the demo
// settings page from stubbed answers (no server, no Google). Imported by
// demo-settings.js; it links its own stylesheet.
import { initGoogleConnection } from '../access/google-connection/google-connection.js';

const link = document.createElement('link');
link.rel = 'stylesheet';
link.href = '../access/google-connection/google-connection.css';
document.head.appendChild(link);

const COMMAND = 'python -m src.google_oauth --token data/token.json --scope calendar.events';
const answer = (id, label, state, extra) => ({
  id, label, state, account: null, scopes: [], last_success: null, consent_command: COMMAND, ...extra,
});
const CONNECTIONS = [
  answer('connected', 'Gmail', 'connected', {
    account: 's***e@example.com', scopes: ['gmail.readonly'], last_success: '2026-11-30T09:15:00',
  }),
  answer('missing', 'Calendar', 'missing'),
  answer('expired', 'Family calendar', 'expired', { scopes: ['calendar.events'] }),
  answer('unknown', 'Archive mail', 'unknown'),
];

const body = document.getElementById('demoSettings');
const head = document.createElement('h3');
head.className = 'settings-group-label';
head.id = 'demoGoogleHead';
head.textContent = 'Google';
const group = document.createElement('section');
group.className = 'card settings-group';
group.id = 'demoGoogle';
group.setAttribute('aria-labelledby', head.id);
body.append(head, group);

initGoogleConnection(group, {
  fetchJson: async () => ({ connections: CONNECTIONS }),
  glyphs: { missing: 'calendar-days', expired: 'calendar-days' },
}).refresh();
