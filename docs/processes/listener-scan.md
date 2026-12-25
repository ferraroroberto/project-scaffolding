# Listener scan

`src/ports_scan.py` (manifest key `ports_scan`) answers "who listens on a TCP port?". It exists because a scan that is refused, times out or is only partly answered looks like an idle machine to code that reads the rows and nothing else, and the app then reports a taken port as free.

## The contract

```python
from src.ports_scan import ScanUnknown, scan_listeners

result = scan_listeners(port=8000)   # or scan_listeners() for every port
if isinstance(result, ScanUnknown):
    ...  # not established: result.reason, result.detail
elif result:
    ...  # taken: [Listener(address, port, pid), ...]
else:
    ...  # established: nothing listens
```

- A `list` means the whole answer was read. An empty list means nothing listens.
- Anything else is a `ScanUnknown`. It is not a list, and testing its truth raises `TypeError`, so `if not result:` cannot read it as "the port is free". Test `isinstance` first.
- Every `ScanUnknown` is logged once, at info level, with its scope, reason and detail.
- When a row cannot be read, the detail shows the first such row's shape, with digits and letters masked, so the layout is diagnosable and no address reaches a log.
- When a command exits 0 without printing a listing, the detail gives its exit code, its line count, the first line's shape and the first line of its stderr.
- A caller carries the unknown through: it reports the port as unknown, and never as free, stopped or healthy.

| `Reason` | When |
| --- | --- |
| `refused` | The system denied the command or its scan. |
| `timeout` | A command gave no answer within `timeout` seconds (default 10, per command). |
| `unavailable` | A command could not be started, such as a missing `lsof` or `ss`. |
| `failed` | A command exited non-zero with nothing read, or the platform has no scan. |
| `unparseable` | The output is not a socket listing, or no row of it could be read. |
| `partial` | Some listeners were read and others were not: a cut row, a non-zero exit after rows, or a listening port whose owner is hidden. |

## Per platform

| Platform | Commands | Notes |
| --- | --- | --- |
| Windows | `netstat -ano` | One spawn, IPv4 and IPv6, every user's PIDs. A listening row is told by its foreign address (`0.0.0.0:0`, `[::]:0`), because the state column is translated on a localised Windows. |
| macOS | `netstat -an -p tcp` (`nettop` when it prints nothing), then `lsof` | See below. |
| Linux | `ss -ltn`, then `lsof` | See below. |

On macOS and Linux no single command is both complete and named. The socket table (`netstat` / `ss`) shows every user's listeners without owners; `lsof` names owners but skips other users' processes without saying so, and exits 1 both when nothing matches and when it could not read some processes. So the table decides what listens and `lsof` only supplies owners:

- No listener in the table (for the asked port, or at all): an empty list, and `lsof` is not run.
- Every listening port in the table has an owner from `lsof`: a list.
- Any listening port has no owner: `partial`.

A socket that `netstat`, `nettop`, `ss` or `lsof` prints with `*` for its port has no port, so it listens on none and is skipped. Any other row that cannot be read still makes the scan unknown.

## macOS: when `netstat` prints nothing

macOS 27 withholds the TCP table from a process with an ad-hoc signed process anywhere above it: `netstat -an -p tcp` exits 0 with no output and nothing on stderr. The self-hosted Actions runner's own processes are ad-hoc signed, and so is a Homebrew Python, so a job or an app started under either sees this, while a Terminal or SSH shell running Apple- or Developer-ID-signed programs does not. `lsof` still answers there but names only the user's own sockets, so it cannot stand in for the table.

In that case only (exit 0, nothing on stdout) the table is read from `nettop -L 1 -n -m tcp -J state`, which lists every user's listeners in both contexts. Owners still come from `lsof`, so the three outcomes above hold. `nettop`'s answer counts only when it carries the expected `,state,` columns and at least one TCP socket, or a listening row: anything less is unknown, never "nothing listens". An unknown from this path begins `netstat printed nothing (...)` and then says what `nettop` gave.

`nettop`'s output format is not documented by Apple. The scaffold's real-Mac test in the nightly ([Mac runner](../testing/mac-runner.md)) runs both paths against a live listener, so a macOS update that changes either one shows there.

Run without root, a machine-wide scan is therefore often `partial` (a system service holds a port), while `scan_listeners(port=...)` still answers for the app's own ports. Pass the port whenever one port is the question.

Coverage is judged per port: when two users each listen on one port at different addresses and only one is visible, the scan lists the visible one.

Every spawn passes the no-window flag. The macOS and Linux paths are pinned by fake command output in `tests/unit/tray/test_ports_scan.py`, which the nightly also runs on the Mac, where its live case reads the real tools; the Linux path has no live host in the gate.

## Adopting

Copy `src/ports_scan.py` byte for byte and list `ports_scan` under `[vendored]` (`/propagate-vendored ports_scan`). Replace the app's own listener scan with it; a hand-written `netstat`, `lsof` or `psutil.net_connections` reading beside it brings the defect back. A test fakes the scan through the `runner` and `platform` arguments, never by patching the module. An adopter that gates on the [probe fake ratchet](../ratchets/testing/probe-fake-ratchet.md) does not declare this module: the scaffold, its publisher, does.
