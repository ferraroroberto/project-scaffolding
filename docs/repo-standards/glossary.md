# Glossaries: one name per thing

Every fleet repo names things from two glossaries, read before naming anything (a variable, a button, a data model, a doc heading, an issue title):

- **The fleet glossary**, [`docs/fleet-glossary.md`](../fleet-glossary.md): the words every repo shares. It is a vendored component (manifest key `fleet_glossary`), edited here and re-vendored, never edited in an adopter.
- **The repo glossary**, `GLOSSARY.md` at the repo root: the app's own words. It never defines a fleet term again; it uses it. Start one from [`templates/GLOSSARY.md`](../templates/GLOSSARY.md).

The practice is Domain-Driven Design's ubiquitous language: one glossary per bounded context, each term defined by what it is, with the synonyms it replaces listed so nobody reaches for them again.

## Entry format

```
**Widget pane**: The panel that shows one widget. It opens from the home view.\
_Avoid_: gizmo panel, doohickey view\
_Spellings_: widget sheet
```

- **The term** in bold, followed by a colon, on the first line of the entry.
- **The definition** on the same line: one or two sentences saying what the thing is, not how it is built. It may continue on the following lines.
- **`_Avoid_:`** (optional): the rejected synonyms, comma-separated. These are the words the ratchet flags.
- **`_Spellings_:`** (optional): other accepted names for the same thing, such as a script name.
- A trailing `\` is a Markdown line break, so each field renders on its own line.
- An entry ends at the next `**Term**:` line or the next heading. Headings group entries; text before the first entry is the introduction.
- Text inside an HTML comment (`<!-- … -->`) is not read, so a commented-out entry defines and avoids nothing. A comment that is never closed hides nothing.

Casing variants are derived, never listed: `widget pane`, `widget_pane`, `WidgetPane`, `WIDGET_PANE` and `widget-pane` are one term, and the same holds for every avoided word.

## Writing terms

- **Written while deciding.** A term or an `_Avoid_` entry goes in when a decision settles it (an issue grilling, a review, a rename), in the same PR that applies it, and the owner reviews it there. Never in a batch of guesses.
- **One name per thing.** When two words name one thing, pick one as the term and put the other under `_Avoid_`. When one word names two things, the repo glossary needs a second word.
- **Fleet or repo.** A word two or more repos use for the same thing belongs in the fleet glossary: propose it in project-scaffolding. A word only this app uses belongs in its `GLOSSARY.md`.

## What the ratchet checks

The [glossary ratchet](../ratchets/writing/glossary-ratchet.md) fails a new avoided word anywhere in tracked text (counted per file against a baseline), a malformed entry, an avoided word that is also defined, and a repo glossary that defines a fleet term again. What it cannot check (a word used in the wrong sense, a wrong definition, a synonym nobody listed) is left to review and the weekly audit.
