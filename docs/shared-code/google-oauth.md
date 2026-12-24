# Google: one shared OAuth client, one token per app

`src/google_oauth/` (manifest key `google_oauth`, vendored together with `src/fleet_root.py`, which brings `src/fleet_paths.py`) is the one code path from a fleet app to Gmail and Google Calendar. The fleet has one Google Cloud project and one OAuth client; every app uses that client and holds its own token with the narrowest scopes it needs.

The package and what it is vendored with import and run on Python 3.9; the `py39 (vendored)` gate stage holds that ([components](components.md#python-39-floor)).

## The shared client

The client file lives outside every repo, at `~/.config/fleet/google/oauth_client.json` (`$XDG_CONFIG_HOME/fleet/google/oauth_client.json` when that variable is set): the folder `fleet_root.py` already uses for this machine's fleet config. It is a Google Cloud **Desktop app** client, downloaded once per machine.

- `FLEET_GOOGLE_OAUTH_CLIENT` names another absolute path.
- A path inside a git checkout is refused, whatever `.gitignore` says.
- No app carries a copy. Only the consent reads this file: Google's token format holds what a refresh needs.

## Adopting it in an app

1. Vendor `google_oauth`, and add its libraries to `requirements.txt`: `google-api-python-client>=2.100`, `google-auth-httplib2>=0.2`, `google-auth-oauthlib>=1.2`. They are imported only when a real client is built, so a test with fakes needs none of them.
2. Choose the token's path: a git-ignored file in the app. Never copy a token from another app, because revoking one app's access must not stop another's.
3. Choose the scopes from the table and put the app's consent command in its README.
4. Build clients with `build_gmail_client(token_path)` or `build_calendar_client(token_path, app=..., scopes=..., backup_root=...)`.

| Scope | Allows | Ask for it when |
| --- | --- | --- |
| `gmail.readonly` | reading mail | the app reads mail |
| `calendar.readonly` | reading every calendar, its name and the account's role on it | the app reads calendars and creates nothing |
| `calendar.events` | reading, creating and deleting events | the app creates events; it also covers listing events, so add `calendar.readonly` only for calendar names or roles |

Nothing broader is offered: no sending, no mailbox changes, no calendar management.

## The consent, once per app

The owner runs it, because it is a browser sign-in. From the app's own folder, with the app's own interpreter:

```
.venv\Scripts\python.exe -m src.google_oauth --token <the app's token file> --scope calendar.events
```

`--scope` repeats for several scopes. The token is saved only when Google granted every scope asked for, and it refreshes itself from then on. Run the same command again when the connection shows `expired`, or when the app needs another scope.

An OAuth consent screen left in Google's **Testing** state issues refresh tokens that stop after seven days; set it to **In production** for a lasting one.

## Connection status

`connection_status(token_path, required_scopes)` makes one read-only call and returns the state, the masked account, the granted scopes and the last successful use. It never raises and holds no secret.

| State | Means |
| --- | --- |
| `connected` | Google answered just now, with every required scope granted |
| `missing` | confirmed: there is no token, or it was not granted a scope the app needs |
| `expired` | Google refused the grant: expired or revoked |
| `unknown` | anything that could not be established: an unreadable token, no network, a timeout, an API error, missing libraries |

- The probe is not a use: `last_success` is the app's own last call, kept beside the token in `<token>.last-use.json` and written at most once a minute.
- `account` is `None` when the grant cannot name it. A `calendar.events` token learns it from an event the account created or organizes.
- The probe takes a network call, so do not run it on a poll.

## Showing it in Settings

Every app that holds a grant shows it in its own Settings through the vendored [`google-connection`](../../app/webapp/static/_vendored/access/google-connection/README.md) group (manifest key `google-connection`), served by `src/google_connection_routes.py` (`google_connection_routes`): `google_connection_router(connections, guard=...)` on `GET /api/google/connection`. The app declares each connection's token path, scopes and consent command; the reply holds the state, the masked account, the short scope names, the last use and that command, and never a token, a token path of its own or an error's text. The component's README has the recipe.

## Creating and deleting events

`insert_event` always adds the private properties `fleet_event=1` and `fleet_app=<app>`. `MARKER_FILTER` passed to `list_events` lists only events that carry the marker.

`delete_event(event, calendar_id=..., reason=...)` takes the event resource, not an id, and runs in this order:

1. The resource carries the marker, or it raises `MarkerGuardError` before any API call.
2. The event is read again. Google's own copy must be the same event and carry the marker, so a resource built by hand proves nothing.
3. That copy is saved whole under `backup_root` and read back, or it raises `BackupFailedError`.
4. The delete is sent, once, with no retry.

`dry_run=True` runs steps 1 and 2, returns where the backup would go, and writes and deletes nothing. `backup_root` holds real calendar content, so it is the app's git-ignored or runtime-data folder. An event created before its app adopted this package has no marker and cannot be deleted through it.

## Secrets

Never log, print or commit the client file or a token. Every failure of a Google call leaves the package as one of its own error types, carrying a status class or an exception name and never Google's text, with the original dropped from the traceback. Show errors through `safe_error_detail`.

Build one client per thread: the HTTP transport underneath is not thread-safe.

## Tests

Pass fakes for `credential_loader`, `request_factory`, `service_builder` and `flow_loader`. A test never reads a real client file or token and never runs a consent.
