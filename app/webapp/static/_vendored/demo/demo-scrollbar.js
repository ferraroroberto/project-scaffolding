// The page scrollbar's inner cases: a full-bleed list, a rounded list and a textarea.
const lines = Array.from({ length: 8 }, (_, i) => i + 1);
const rows = lines.map((i) => `<li>Row ${i}</li>`).join('');
document.getElementById('demoScrollbar').innerHTML = `
  <h2>scrollbar (the page, a full-bleed list, a rounded list and a textarea)</h2>
  <ul class="demo-scroll" id="demoScrollBleed" tabindex="0" aria-label="Full-bleed list">${rows}</ul>
  <ul class="card demo-scroll" id="demoScrollInset" tabindex="0" aria-label="Rounded list">${rows}</ul>
  <textarea id="demoScrollTextarea" rows="3" aria-label="Scrolling textarea">${lines.map((i) => `Line ${i}`).join('\n')}</textarea>`;
