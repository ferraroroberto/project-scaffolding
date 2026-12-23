# Quick reference: how Project Scaffolding works

The scaffold is a starter for a Streamlit app with Python pipelines, and the fleet's source of the vendor-verbatim components, ratchets and conventions every other repo copies. Installing it: [start-here.md](start-here.md).

## Processes

| Process | Started by | Does |
|---|---|---|
| Streamlit app | `launch_app.bat` / `launch_app.sh` | serves the UI from `app/app.py`, one `render()` module per view under `app/views/` |
| Tunnel server | `launch_server.bat` / `launch_server.sh` | starts the app and exposes it through a Cloudflare Tunnel |
| Pipeline | `python -m src.pipelines.<job>` | runs one job from `src/pipelines/` with no UI |
| Gate | `scripts/verify-before-ship.ps1` | byte-compile, ruff, the ratchets, unit tests, routed e2e |

## Ports

| Port | Serves | Notes |
|---|---|---|
| Streamlit's default | the app | `launch_server.*` sets the port it tunnels; a derived web app reads its port from config, never from code |

## Where state lives

| State | Location | Kept across an update |
|---|---|---|
| Inputs, outputs, logs | `data/` | yes: its contents are ignored by git, only the `.gitkeep` files are tracked |
| Settings | `src/config.py` | yes: defaults live in code, so the app boots without a `.env` |
| Secrets | `.env` | yes, never committed |
| Ratchet baselines | `.ratchets/` | yes: committed, and a baseline only shrinks |

## Restart matrix

| You changed | Restart |
|---|---|
| a view or `src/` module used by the Streamlit app | nothing: Streamlit reruns on the next interaction or file save |
| `requirements.txt` | run the install again, then restart the app |
| a vendored component | re-vendor it in each adopter and restart that adopter, never from here |

The scaffold has no long-lived service of its own, so there is no build endpoint to compare; a derived web app serves `GET /api/version` and is compared with `git rev-parse HEAD` before a change is called live.

## Go deeper

- [layout.md](layout.md): where new code goes.
- [readme-and-docs.md](repo-standards/readme-and-docs.md): what the README and `docs/` hold.
- [ratchet-catalog.md](ratchets/general/ratchet-catalog.md): every gate rule, with a fix for each.
- [components.md](shared-code/components.md): the vendor-verbatim components and how adopters take them.
- [app-onboarding.md](webapp/app-onboarding.md): standing up a new app from the scaffold.
- [long-lived-process-conventions.md](processes/long-lived-process-conventions.md): the restart and self-heal rules for a derived app.
