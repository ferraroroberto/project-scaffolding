# The `[components]` catalog

`.fleet.toml`'s `[components]` table is the canonical `<manifest key> → <src path>` map of every vendor-verbatim component this scaffold publishes (an entry may add `dest`, the path an adopter keeps it at when it differs from `src`; the ratchet scripts sit in `scripts/ratchets/` here and flat in `scripts/` there), read by `scripts/vendored_catalog.py`. Only this repo carries it — an adopter declares what it copied in its own `[vendored]` table instead; this one declares what the scaffold publishes, and only the scaffold publishes.

## Why it exists

`/propagate-vendored <component>` builds its adopter list from adopters' `[vendored]` entries. A repo that carries a component without declaring it is invisible to that wave: the fan-out re-vendors the declared repos, reports success, and leaves the undeclared carrier stale.

It is load-bearing in two more places:

- `fleet-config`'s `vendored_drift.py` hashes every fleet repo's copy of a catalogued path to name repos carrying an undeclared component.
- `scripts/verify-before-ship.ps1` derives its `mypy --strict` gate list from the same declaration, rather than keeping a second hand-maintained list, so a new Python component is type-gated the day it lands.
- `scripts/tools/vendored_py39_check.py` reads the same Python list as Python 3.9 source, so a new Python component is held to the 3.9 floor the day it lands (below).

## Keeping it current

Add a component to the table in the same PR that adds it to the tree. `tests/unit/repo/test_vendored_catalog.py` is the anti-drift guard that fails otherwise.

A component that loads a sibling at run time declares it with `requires = ["<key>", ...]` on its entry. `/propagate-vendored` expands a named component with its `requires`, so a wave never re-vendors one without the other. Every `requires` name must be a declared key.

## The ratchets are not components

The gate ratchets in `scripts/ratchets/` ship as the versioned `fleet-ratchets` package ([ratchets-package.md](../ratchets/general/ratchets-package.md)): a repo pins a release and calls `python -m fleet_ratchets.<name>`, and an update is a version bump by the update bot. They have no `[components]` row and `/propagate-vendored` does not handle them; `tests/unit/repo/test_vendored_catalog.py` fails a ratchet script listed again. The catalog keeps three files the package also ships, `security_rules`, `security_contract` and `security_contract_template`, for `adopt_ratchets.py`, which copies them into a repo outside the fleet.

Each ratchet's rule doc stays a component (`<name>_ratchet_doc`, `src = "docs/<name>-ratchet.md"`, no `dest`, so an adopter keeps it at the same path): the script's failure output names that path, and an adopter's `CLAUDE.md` points at it rather than restating the rule. A published doc links by URL, never by a relative path, since an adopter copies it without the rest of this tree. `tests/unit/repo/test_vendored_catalog.py` holds all three: every packaged ratchet has its doc component, every doc's links work in an adopter, every script names its doc in its output.

## The `src/` helpers are a package too

The `src/` helpers ship as the versioned `fleet-helpers` package ([helpers-package.md](helpers-package.md)): a repo pins a release and keeps importing `src.<name>`. Their rows stay in the catalog for the repos that still hold copies and for the strict type and Python 3.9 gates. `tests/unit/helpers/test_helpers_package.py` fails when a `src/` component is neither in the wheel nor on that page's list of what stays a copy.

## Python 3.9 floor

Some adopters run Python 3.9, and the gate runs a newer interpreter that would never notice a construct 3.9 rejects. `scripts/tools/vendored_py39_check.py` (the `py39 (vendored)` gate stage, proven by `tests/unit/repo/test_vendored_py39.py`) reads every Python component with the stdlib `ast` module, so no 3.9 interpreter is needed, and fails on four things:

- **`syntax`** — source that does not parse with the 3.9 grammar (`match`, `except*`).
- **`annotation-union`** — an `X | Y` annotation in a module without `from __future__ import annotations`; 3.9 evaluates it when the definition runs.
- **`runtime-union`** — an `X | Y` evaluated at import, such as a module-level type alias (`Alias = int | None`, `Callable[[], Foo | None]`) or `isinstance(x, A | B)`. Write it with `Optional`/`Union` and a `# noqa: UP007, UP045` that says why, since the repo's own ruff target is 3.12 and would rewrite it back.
- **`newer-stdlib`** — `datetime.UTC`, `zip(strict=)`, or `tomllib` imported outside a function, checked only in the modules the script lists in `STDLIB_FLOOR` (`google_oauth`, `google_connection_routes`, `fleet_root`, `fleet_paths`, `safe_outbound`, `webhook_replay`, `safe_files/`). Ruff's `UP017` is ignored for `src/google_oauth/` in `pyproject.toml`, since it would rewrite `timezone.utc` back.

It ends on `PY39=clean`, `PY39=violations N` (exit 1) or `PY39=unknown` (exit 3, a failure, never a pass). It does not cover other standard-library names missing on 3.9 (`typing.Self`), any of them outside `STDLIB_FLOOR`, or a union of two names it cannot tell from a bitwise or; the ratchet scripts that read `.fleet.toml` already require Python 3.11 ([adopting-ratchets.md](../ratchets/general/adopting-ratchets.md)).

## Declaring a deliberate fork

A component is vendored byte-for-byte; a copy that differs is stale until proven otherwise. When an adopter needs something the component lacks, the fix is to offer it here (an issue, then a change to the component, then a re-vendor), not to keep a private edit. A fork is the exception, for the window before the upstream change lands or for a need that is genuinely one repo's.

An adopter records one in a `[vendored_forks]` table in its own `.fleet.toml`, beside `[vendored]`:

```toml
[vendored_forks]
no_window = { src = "src/no_window.py", reason = "adds a process-group flag", upstream = "<owner>/project-scaffolding#<issue>" }
```

- `src` is the forked path, as in `[vendored]`; `reason` says what differs and why; `upstream` is the issue offering the change here, so a fork without one is a smell.
- A forked key is not also listed in `[vendored]`; it leaves the table when the adopter re-vendors the upstream version.
- `fleet-config`'s `skills/_lib/vendored_drift.py` reads the table (the parsing lives in `skills/_lib/vendored_wave/forks.py`). A declared fork reports as `fork`, is counted in `coverage.declared_forks` rather than folded into the clean adopters, and is neither an undeclared carrier nor a re-vendor target. A component listed in both `[vendored]` and `[vendored_forks]`, or a fork entry missing `src` or `reason`, is reported as an error.

## The web-page (static site) set

A fleet **web page** is a public, static, content-first site served as a folder from a CDN. Its components are a separate set from the web-app ones, because the app set is app-shaped (a floating tab pill, light and dark, data and controls) and a site is not (a top header with a phone menu, the owner's brand, text and images, light only). They were extracted from the fleet's first web page without changing its look: every CSS and JS rule is a verbatim copy, and the Python keeps its behaviour with the site-specific constants turned into arguments.

| Manifest key | Source | What |
| --- | --- | --- |
| `site-tokens` | `app/site/static/_vendored/site-tokens/` | The token contract with the reference brand values; a site overrides only its brand tokens. |
| `site-base` | `app/site/static/_vendored/site-base/` | Reset, type by role, links, focus, one left edge, reduced motion. |
| `site-header` | `app/site/static/_vendored/site-header/` | Header, text nav, full-width phone menu (CSS + JS). |
| `site-section` | `app/site/static/_vendored/site-section/` | Bands, the drawn rule, rows with media columns at their role's width, the phone order. |
| `site-image` | `app/site/static/_vendored/site-image/` | One frame for every content image; drawings, photos and cut-outs. |
| `site-video` | `app/site/static/_vendored/site-video/` | A thumbnail until tapped (CSS + JS). |
| `site-button` | `app/site/static/_vendored/site-button/` | The button. |
| `site-card` | `app/site/static/_vendored/site-card/` | The card: framed square picture, words underneath, one stretched link. |
| `site-testimonial` | `app/site/static/_vendored/site-testimonial/` | The framed quote tile. |
| `site-carousel` | `app/site/static/_vendored/site-carousel/` | Whole-card carousel with centred arrows (CSS + JS). |
| `site-product` | `app/site/static/_vendored/site-product/` | Product grid and product page. |
| `site-pen` | `app/site/static/_vendored/site-pen/` | The drawn marker, underline and strike. |
| `site-footer` | `app/site/static/_vendored/site-footer/` | The dark footer band. |
| `site-consent` | `app/site/static/_vendored/site-consent/` | The non-modal consent bar: equal Accept and Reject, one cookie, a `consent:change` event (CSS + JS). |
| `site-theme` | `app/site/static/_vendored/site-theme/` | The light/dark switch: system default, saved choice before the first paint, static Lucide icons (CSS + JS + a blocking boot line). |
| `site_images` | `scripts/site_images.py` | Build-time WebP variants per role, a 1200 px social JPEG, cut-out and drawing detection, the grey-paper swap. Needs Pillow. |
| `site_routes` | `scripts/site_routes.py` | The static host's URL rules (`/about` from `about.html`, exact-match `_redirects`). |
| `site_serve` | `scripts/site_serve.py` | Preview server with those rules; `--host` for a phone over the tailnet. Needs `site_routes`. |
| `site_check` | `scripts/site_check.py` | Offline gate check: every sitemap URL resolves, no file names a `--forbid-host`, no broken local reference. Exit 3 is not confirmed. Needs `site_routes`. |

The CSS components load in the order of the table, then the site's own stylesheet last; `app/site/static/_vendored/README.md` has the load order, the brand split and what stays the site's own. `site_serve` and `site_check` import `site_routes` as `scripts.site_routes`, so the three go into the site's `scripts/` together. A built site's layout is the `static-site` shape in `docs/repo-standards/repo-layout.md`, and its `[e2e]` table is in `docs/testing/e2e-routing.md`. Moving a site off a hosted builder uses a separate kit: `docs/webapp/site-migration.md`.
