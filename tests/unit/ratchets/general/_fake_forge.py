"""A `gh` and a `glab` for tests: real programs on PATH that keep one project's requests, issues and release files in a file.

`install` writes a launcher for each into a folder. The state is a JSON file; `calls` in it holds every command line.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

EMPTY: dict[str, Any] = {"calls": [], "issues": [], "files": {"gh": {}, "glab": {}}, "release": False, "corrupt": False, "hosts": [],
                         "requests": [], "drop_digest": False}


class FakeForge:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.write(**json.loads(json.dumps(EMPTY)))

    def read(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.path.read_text(encoding="utf-8"))
        return data

    def write(self, **changes: Any) -> None:
        now = self.read() if self.path.is_file() else {}
        self.path.write_text(json.dumps({**now, **changes}), encoding="utf-8")

    def verbs(self) -> list[str]:
        return [" ".join(call[:3]) for call in self.read()["calls"]]


def install(folder: Path, monkeypatch: pytest.MonkeyPatch) -> FakeForge:
    """Put both programs first on PATH; the state they share."""
    from pip._vendor.distlib.scripts import ScriptMaker  # an .exe on Windows, where a .cmd is not found by name

    folder.mkdir()
    maker = ScriptMaker(None, str(folder))
    maker.executable = sys.executable
    maker.variants = {""}
    maker.make_multiple(["gh = _fake_forge:main", "glab = _fake_forge:main"])
    monkeypatch.setenv("PATH", os.pathsep.join((str(folder), os.environ["PATH"])))
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).parent))
    monkeypatch.setenv("FAKE_FORGE_STATE", str(folder / "state.json"))
    monkeypatch.setenv("FLEET_HOME", str(folder / "no-machine-config"))
    return FakeForge(folder / "state.json")


def _flag(args: list[str], name: str) -> str:
    return args[args.index(name) + 1]


def _digest(state: dict[str, Any], sha: str) -> str:
    return "0" * 64 if state["corrupt"] else sha


def _store(state: dict[str, Any], forge: str, path: str, sha: str | None = None) -> None:
    """Keep the file under `sha`, or under the digest of its bytes when the forge works that out itself."""
    data = Path(path).read_bytes()
    state["files"][forge][Path(path).name] = [len(data), hashlib.sha256(data).hexdigest() if sha is None else sha]


def _issue(state: dict[str, Any], number: str) -> dict[str, Any]:
    return next(i for i in state["issues"] if str(i["number"]) == number)


def _gh(state: dict[str, Any], args: list[str]) -> Any:
    match args[:2]:
        case ["issue", "list"]:
            return [{**i, "comments": [{"body": c} for c in i["comments"]]} for i in state["issues"] if i["open"]]
        case ["issue", "create"]:
            state["issues"].append({"number": len(state["issues"]) + 1, "title": _flag(args, "--title"), "open": True,
                                    "body": _flag(args, "--body"), "comments": []})
            return "https://github.com/o/r/issues/1"
        case ["issue", "comment"]:
            return _issue(state, args[2])["comments"].append(_flag(args, "--body"))
        case ["issue", "close"]:
            return _issue(state, args[2]).update(open=False)
        case ["release", "view"]:
            return "" if state["release"] else sys.exit("release not found")
        case ["release", "create"]:
            state["release"] = True
            return ""
        case ["release", "upload"]:
            return [_store(state, "gh", a) for a in args[3:args.index("--repo")]] and ""
        case ["api", _]:
            if not state["release"]:
                sys.exit("HTTP 404")
            return {"assets": [{"name": n, "size": s, "digest": f"sha256:{_digest(state, d)}"}
                               for n, (s, d) in state["files"]["gh"].items()]}
    sys.exit(f"fake gh: {args}")


def _glab_api(state: dict[str, Any], args: list[str]) -> Any:
    path = next(a for a in args[1:] if a == "user" or a.startswith("projects/"))
    if path == "user":
        return {"username": "someone"}
    path = path.removeprefix("projects/group%2Fsub%2Fproj/")
    if "/notes" in path:
        notes = _issue(state, path.split("/")[1])["comments"]
        return [{"body": "added the label", "system": True}] + [{"body": n, "system": False} for n in reversed(notes)]
    if path == "packages/pypi":
        form = dict(a.split("=", 1) for a in args if "=" in a)
        sent = "" if state["drop_digest"] else form.get("sha256_digest", "")  # GitLab records what it is sent, or nothing
        return _store(state, "glab", form["content"].removeprefix("@"), sent)
    if path.startswith("packages?"):
        return [{"id": 5, "name": "fleet-ratchets", "version": "1.1.0"}] if state["files"]["glab"] else []
    return [{"file_name": n, "size": s, "file_sha256": _digest(state, d)} for n, (s, d) in state["files"]["glab"].items()]


def _glab(state: dict[str, Any], args: list[str]) -> Any:
    if os.environ.get("GITLAB_HOST", "").startswith("git.example") and args[0] != "auth":
        state["host_seen"] = os.environ["GITLAB_HOST"]
    match args[:2]:
        case ["auth", "status"]:
            return "" if _flag(args, "--hostname") in state["hosts"] else sys.exit("not logged in")
        case ["api", _]:
            return _glab_api(state, args)
        case ["issue", "list"]:
            return [{"iid": i["number"], "title": i["title"], "description": i["body"]} for i in state["issues"] if i["open"]]
        case ["issue", "create"]:
            state["issues"].append({"number": len(state["issues"]) + 1, "title": _flag(args, "--title"), "open": True,
                                    "body": _flag(args, "--description"), "comments": []})
            return "Creating issue\nhttps://git.example.invalid/group/sub/proj/-/issues/1"
        case ["issue", "note"]:
            return _issue(state, args[2])["comments"].append(_flag(args, "--message"))
        case ["issue", "close"]:
            return _issue(state, args[2]).update(open=False)
        case ["mr", "create"]:
            state["requests"].append({"iid": 3, "source_branch": _flag(args, "--source-branch"), "state": "opened",
                                      "source_project_id": 1, "target_project_id": 1})
            return "https://git.example.invalid/group/sub/proj/-/merge_requests/3"
        case ["mr", "list"]:
            return [r for r in state["requests"] if r["state"] == "opened"]
        case ["mr", "merge"] | ["mr", "close"]:
            return state["requests"][0].update(state={"merge": "merged", "close": "closed"}[args[1]])
        case ["mr", "view"]:
            return state["requests"][0]
        case ["mr", "note"]:
            return ""
    sys.exit(f"fake glab: {args}")


def main() -> None:
    forge = FakeForge.__new__(FakeForge)
    forge.path = Path(os.environ["FAKE_FORGE_STATE"])
    state, name, args = forge.read(), Path(sys.argv[0]).stem.lower(), sys.argv[1:]
    state["calls"].append([name, *args])
    try:
        answer = (_gh if name == "gh" else _glab)(state, args)
        print(answer if isinstance(answer, str) else json.dumps(answer))
    finally:
        forge.write(**state)
