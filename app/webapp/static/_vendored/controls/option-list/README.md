# `option-list` — one choice from a list

The pick list of a picker, a sheet or a drawer: a rounded inset group of 44px rows, one of them selected. Contract: the fleet design system → "Interaction states". Use [`row-menu`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/controls/row-menu) for a list of actions, and [`segmented`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/controls/segmented) for 2–5 choices that fit on one line.

## Files

| File | Role |
| --- | --- |
| `option-list.css` | Visual contract: the group, the rows and their states. References design tokens only. |
| `option-list.js` | ESM `optionListEl()`, `bindOptionList()`, `setOptionValue()`: building, picking and the keyboard pattern. Imports `icons/`. |
| `option-list.html` | Markup skeleton to copy and adapt. |

## How to vendor

1. Copy this folder **verbatim** to `static/_vendored/controls/option-list/`, beside `shell/icons/` and `shell/tokens/`.
2. Link `option-list.css` after the tokens.
3. Build a list, or bind one already in the page:

```js
import { optionListEl } from '/static/_vendored/controls/option-list/option-list.js';

host.appendChild(optionListEl(
  [{ value: 'en', label: 'English', meta: 'Default', dataset: { track: 'pick-language' } },
   { value: 'it', label: 'Italiano', dataset: { track: 'pick-language' } }],
  { label: 'Language', value: 'en', onPick: (value) => save(value) },
));
```

## States

| State | Look |
| --- | --- |
| Hover | the whole row in `--state-hover`, only with a mouse |
| Selected (`aria-selected="true"`) | `--state-selected` fill, `--state-selected-text`, also under the pointer |
| Keyboard focus | the hover fill, no ring; a selected option keeps its accent text |
| Pressed | `--state-pressed` |
| Off (`aria-disabled="true"`) | muted text, no fill, still focusable; a tap does nothing |

The group clips its rows, so the first and last fill follow its corners. No row adds padding for the corners.

## Keyboard

Arrow keys move and wrap, `Home` / `End` jump, `Tab` leaves the list, `Enter` / `Space` pick. Moving does not pick. The tab stop is the selected option, else the first.

## Don't diverge

Change the contract **here in `project-scaffolding`** and re-vendor downstream.
