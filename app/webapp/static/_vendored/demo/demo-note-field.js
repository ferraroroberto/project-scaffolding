// The gallery's note-field section: a one-line input for height reference, then
// the note field empty, with one line of text and with text past the cap. Built
// here so demo.html stays under the file-size limit. A plain (non-awaiting)
// module, so it has run before the gallery's own ready script.
import { bindNoteFields } from '../controls/note-field/note-field.js';

const anchor = document.getElementById('demoSelectNative').closest('.card');
const heading = document.createElement('h2');
heading.textContent = 'note-field (one line at rest, grows as you type)';
const card = document.createElement('div');
card.className = 'card demo-note-stack';
card.innerHTML = `
  <input class="input-native" id="demoNoteRef" type="text" value="A single-line input" aria-label="Reference input">
  <textarea class="note-field" id="demoNoteEmpty" rows="1" placeholder="Add a note" aria-label="Empty note"></textarea>
  <textarea class="note-field" id="demoNoteOne" rows="1" aria-label="One-line note">Bring the ladder</textarea>
  <textarea class="note-field" id="demoNoteLong" rows="1" aria-label="Long note"></textarea>`;
card.querySelector('#demoNoteLong').value = Array.from({ length: 14 }, (_, i) => `Line ${i + 1}`).join('\n');
anchor.after(heading, card);
bindNoteFields(card);
