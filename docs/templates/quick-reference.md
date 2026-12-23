# Quick reference: how <APP NAME> works

<!-- Template: copy to docs/quick-reference.md in the app, replace every <ANGLE BRACKET> placeholder, delete this
     comment and the lines that do not apply. Convention: project-scaffolding docs/repo-standards/readme-and-docs.md
     ("Start here and quick reference"). One page. A fact with a deeper home is one line plus a link. -->

<ONE PARAGRAPH: what the app does and who uses it.> Installing it: [start-here.md](start-here.md).

## Processes

| Process | Started by | Does |
|---|---|---|
| <e.g. webapp> | <e.g. tray.bat> | <e.g. serves the UI and the API> |
| <e.g. worker> | <e.g. the webapp> | <e.g. runs the scheduled pipelines> |

## Ports

| Port | Serves | Notes |
|---|---|---|
| <PORT> | <WHAT> | <e.g. HTTPS, read from config, never hardcoded in code> |

## Where state lives

| State | Location | Kept across an update |
|---|---|---|
| <e.g. settings> | <e.g. config/config.json> | <yes: never overwritten by setup> |
| <e.g. database> | <e.g. the runtime data root, in a folder named for the app> | <yes> |
| <e.g. secrets> | `.env` | <yes, never committed> |
| <e.g. logs> | <e.g. data/logs/> | <yes> |

## Restart matrix

| You changed | Restart |
|---|---|
| <e.g. Python under src/ or app/webapp/> | <e.g. the webapp: python -m src.restart_check restart --port <PORT>> |
| <e.g. static files> | <e.g. nothing, a page reload picks them up> |
| <e.g. config> | <WHICH PROCESS READS IT AND WHEN> |

The build the running process serves: <e.g. `GET /api/version` returns the commit and build time>. Compare it with `git rev-parse HEAD` before calling a change live.

## Go deeper

- <e.g. the layout doc: where code goes.>
- <e.g. [install.md](install.md): update, migrate, uninstall.>
- <ONE LINE PER DEEPER DOC.>
