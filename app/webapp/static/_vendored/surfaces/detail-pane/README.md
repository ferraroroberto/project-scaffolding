# `detail-pane` — a list and the detail of its open row

One list-to-detail pane: beside the list at the wide layout (1100px and a mouse), a sheet anywhere else. Contract: the fleet design system → Layout, "Master-detail". Use [`modal`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/surfaces/modal) alone for an editor that no list row opens.

## Files

| File | Role |
| --- | --- |
| `detail-pane.css` | The split, the pane, the sheet and the header that stays in view. References design tokens only. |
| `detail-pane.js` | ESM `bindDetailPane()`: opening, closing, the selected row, and the move between pane and sheet. |
| `detail-pane.html` | Markup skeleton to copy and adapt. |

## How to vendor

1. Copy this folder **verbatim** to `static/_vendored/surfaces/detail-pane/`. It needs `card/`, `modal/`, `icon-button/`, `empty-state/` and `icons/`.
2. Copy the markup, name what it shows, and give the sheet and its close their own `data-track-view` and `data-track`.
3. Bind it once, and open it from a row's tap:

```js
import { bindDetailPane } from '/static/_vendored/surfaces/detail-pane/detail-pane.js';

const pane = bindDetailPane(document.getElementById('jobsSplit'), { onClose: () => { openId = null; } });
pane.open(rowEl, { title: job.name, body: jobDetailEl(job) });
```

`rowEl` is the whole row, not the button in it. A list that is drawn again hands over the new element: `pane.update({ row: newRowEl })`. `update` also takes a new `title` or `body` and leaves the scroll and the focus outside the body alone.

## The two forms

| | Wide layout | Anywhere else |
| --- | --- | --- |
| Where | beside the list, 1 : 1.5, each side scrolling alone | a modal sheet, the full height on a phone |
| Nothing open | the pane's `empty-state` | the list alone |
| On open | focus stays on the row, to go on through the list | focus goes to the title |
| Close | the × or `Escape` in the pane | the × or `Escape` |

Closing puts the focus back on the row. Changing the layout with a detail open moves the same card across, with its state and its handlers; on a tab that is not showing it closes instead.

The split fills the window less one gap above and below. Set `--detail-split-h` when something else takes height, and lift the app's content measure on that tab: two regions side by side are two-dimensional content.

## The open row

The open row gets `is-open` and its control `aria-current="true"`. [`action-row`](https://github.com/ferraroroberto/project-scaffolding/tree/main/app/webapp/static/_vendored/controls/action-row) paints that as selected, the accent tint, and hover as the grey; a row of any other list needs its `row-hover` and `row-main` classes. Put the rows in `.card.action-list`, which clips every fill to its corners, and add no padding to the last one.

## Don't diverge

Change the contract **here in `project-scaffolding`** and re-vendor downstream.
