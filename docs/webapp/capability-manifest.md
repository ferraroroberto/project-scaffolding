# Capability manifest

The contract an app follows so the voice connector can drive it. The decision it implements is "Apps publish a capability manifest and the voice connector only routes" in [architecture-decisions.md](../architecture-decisions.md).

## What an app publishes

`GET /api/capabilities` on the app's own loopback port:

```json
{
  "contract": 1,
  "domain": "home",
  "capabilities": [
    {"id": "ac_off", "kind": "write", "description": "Turn the air conditioning off.",
     "method": "POST", "path": "/api/actions/ac_off", "args": {"type": "object", "properties": {}}}
  ]
}
```

- **`id`** matches `^[a-z0-9_.-]{1,64}$`.
- **`description`** is one line of at most 200 characters, written for a voice assistant. It is product text and is reviewed as such.
- **`kind`** fixes the method: a `read` is a `GET` with the arguments in the query, a `write` is a `POST` with them as a JSON body.
- **`path`** starts with `/api/`.
- **`args`** is a JSON Schema object.

## Opting in

A `[capabilities]` table in the app's `.fleet.toml`, with `domain` (a short lowercase name) and `summary` (one line on what the domain covers). The port is the card's `port`.

## What the connector does

- Calls `127.0.0.1` on that port, never a host named by a manifest.
- Validates arguments against the schema before sending, and sends `X-Automation-Source: voice`.
- Keeps writes behind its armed window and read-back, and keeps its own call log.
- Exposes one tool pair per domain switched on, `<domain>_list_actions` and `<domain>_run_action`, so an app adding a capability changes no tool.
- Pages lists at 25 and caps a manifest at 200 capabilities, truncated with a logged warning past that.
- Drops an entry that breaks the contract, with a log line, and never sends it.
- Holds a switch per domain, off by default.

The app keeps its own auth, audit, business logic and the wording of its write results.
