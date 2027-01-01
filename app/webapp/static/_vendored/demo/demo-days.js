// The day-row and day-marks demos, with invented dates and states.
import { dayRow } from '../controls/day-row/day-row.js';
import { legendEl, markHtml } from '../controls/day-marks/day-marks.js';

export function fillDayDemos() {
  // day-row: the vendored builder, with invented dates and states. `locale` is
  // pinned so the weekday text is the same on every machine.
  const dayRows = document.getElementById('demoDayRows');
  const dayOpened = [];
  window.__dayOpened = dayOpened;
  [
    { day: '2026-09-14', status: 'booked', title: 'Booked', meta: 'Spot 12 · until 18:00', today: true,
      onOpen: (row) => dayOpened.push(row.dataset.day) },
    { day: '2026-09-15', status: 'no_spot', title: 'Booked', meta: 'No spot assigned yet',
      exception: { text: 'No spot', tone: 'danger' }, onOpen: (row) => dayOpened.push(row.dataset.day) },
    { day: '2026-09-16', status: 'to_cancel', title: 'Not needed', meta: 'Still booked, cancel it elsewhere',
      exception: { text: 'To cancel', tone: 'attention' }, onOpen: (row) => dayOpened.push(row.dataset.day) },
    { day: '2026-09-17', status: 'looking', title: 'Looking for a spot', meta: 'Checked 2 min ago',
      exception: { text: 'Searching', tone: 'accent' }, onOpen: (row) => dayOpened.push(row.dataset.day) },
    { day: '2026-09-18', status: 'holiday', title: 'Holiday', meta: "Founders' day" },
    { day: '2026-09-21', status: 'usual', title: 'A title long enough that it has to be cut with an ellipsis on a phone',
      meta: 'A reason long enough that this one line needs its own ellipsis too, never a second line',
      onOpen: (row) => dayOpened.push(row.dataset.day) },
  ].forEach((o) => dayRows.appendChild(dayRow({ ...o, locale: 'en-GB' })));

  // day-marks: one cell per mark, two ringed exceptions and one day with no
  // mark (its slot is kept), then the legend built by the vendored builder.
  const dayWeek = document.getElementById('demoDayWeek');
  [
    { n: 14, mark: 'booked', today: true },
    { n: 15, mark: 'booked', ring: 'danger' },
    { n: 16, mark: 'booked', ring: 'attention' },
    { n: 17, mark: 'will' },
    { n: 18, mark: 'extra' },
    { n: 19, mark: 'looking' },
    { n: 20, mark: 'off' },
    { n: 21, mark: '' },
  ].forEach((c) => {
    const cell = document.createElement('div');
    cell.className = 'demo-day-cell' + (c.today ? ' today' : '') + (c.ring ? ' day-ring' : '');
    if (c.ring) cell.dataset.ring = c.ring;
    cell.innerHTML = '<span class="demo-day-num">' + c.n + '</span>' + markHtml(c.mark);
    dayWeek.appendChild(cell);
  });
  document.getElementById('demoDayLegendHost').appendChild(legendEl());
}
