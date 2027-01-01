"""The one place the update bot, the weekly sweep, the post-merge check and the release step meet a forge.

A forge is `github` (through `gh`), `gitlab` (through `glab`) or `none` (plain git only). Which one a remote is comes
from its host, never from a default: see `kind_of`. Each write is confirmed by reading it back, and a caller that gets
no confirmation reports the result as unknown. Credentials stay in the forge's own command line tool.

It also holds what every step shares: running a command, the step errors, and this machine's `~/.fleet/fleet.toml`.
Standard library only. Reference: docs/ratchets/general/ratchets-package.md in project-scaffolding.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

#: Network git and forge calls; a hung one is reported as a failed step, never waited on forever.
CALL_TIMEOUT_S = 300
FORGES = ("github", "gitlab", "none")
#: Tables of open items read in one call.
PAGE = 100

# no-window-exempt: ships in the fleet-ratchets wheel, which cannot import this repo's src/
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class StepError(RuntimeError):
    """A git, pip or forge step failed; the message names the step and its exit."""


class Unconfirmed(StepError):
    """A step ended without establishing its result: reported unknown, never failed and never a pass."""


class StepTimeout(Unconfirmed):
    """A step did not answer in time, so whether it took effect is unknown."""


class NoForge(StepError):
    """The remote's host has no forge this machine can drive."""


Run = Callable[..., str]


def run(cmd: list[str], cwd: Path | None = None, *, timeout: int = CALL_TIMEOUT_S,
        env: dict[str, str] | None = None, step: str = "", ok: tuple[int, ...] = (0,)) -> str:
    """Run a command; its stdout, or StepError naming the step, the exit and the last error line."""
    try:
        res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=timeout, env=env, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, check=False)
    except subprocess.TimeoutExpired as exc:
        raise StepTimeout(f"{step or cmd[0]}: no answer in {timeout} s") from exc
    except OSError as exc:
        raise StepError(f"{step or cmd[0]}: {type(exc).__name__}: {exc}") from exc
    if res.returncode not in ok:
        last = (res.stderr.strip() or res.stdout.strip()).splitlines()[-1:] or [""]
        raise StepError(f"{step or cmd[0]}: exit {res.returncode}: {last[0]}")
    return res.stdout


def machine_config() -> dict[str, Any]:
    """This machine's `fleet.toml` (in `$FLEET_HOME`, else `~/.fleet`); empty when there is none, ValueError when unreadable."""
    home = os.environ.get("FLEET_HOME", "").strip()
    path = (Path(home).expanduser() if home else Path.home() / ".fleet") / "fleet.toml"
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"the machine's fleet.toml cannot be read: {type(exc).__name__}") from exc


def remote_slug(url: str) -> tuple[str, str]:
    """(host, owner/name) of a forge remote URL, https or scp-style."""
    m = re.match(r"^(?:https?://(?:[^@/]+@)?([^/]+)/|ssh://(?:[^@/]+@)?([^:/]+)(?::\d+)?/|[^@/\\]+@([^:/]+):/?)"
                 r"(.+?)(?:\.git)?/?$", url)
    if not m:
        raise StepError("cannot read a forge project from the remote URL")
    return m[1] or m[2] or m[3], m[4]


def kind_of(host: str) -> str:
    """The forge a host runs: its name says so, this machine's `gitlab_hosts` lists it, or `glab` is logged in to it."""
    name = host.lower()
    if "github" in name:
        return "github"
    if "gitlab" in name:
        return "gitlab"
    listed = machine_config().get("gitlab_hosts", [])
    if isinstance(listed, list) and name in [str(h).lower() for h in listed]:
        return "gitlab"
    if shutil.which("glab"):
        try:
            run(["glab", "auth", "status", "--hostname", host], step="glab auth status")
            return "gitlab"
        except StepError:
            pass  # glab does not know the host either
    return "none"


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    body: str = ""
    comments: tuple[str, ...] = ()


@dataclass(frozen=True)
class Forge:
    """One project on one forge. `run` is the command runner, so a caller's own is used throughout."""

    kind: str
    root: Path  # the checkout the commands run in
    remote: str
    host: str = ""
    slug: str = ""
    run: Run = run

    def _gh(self, *args: str) -> str:
        return self.run(["gh", *args], self.root, step=" ".join(("gh", *args[:2])))

    def _glab(self, *args: str, step: str = "") -> str:
        return self.run(["glab", *args], self.root, env={**os.environ, "GITLAB_HOST": self.host},
                        step=step or " ".join(("glab", *args[:2])))

    def _api(self, path: str, *args: str) -> str:
        return self._glab("api", "--hostname", self.host, f"projects/{quote(self.slug, safe='')}/{path}", *args,
                          step=f"glab api {path.partition('?')[0]}")

    def need(self) -> Forge:
        """This forge, or NoForge when there is none to act through."""
        if self.kind == "none":
            raise NoForge(f"no forge to act through ({self.host or self.remote} is not known as GitHub or GitLab)")
        return self

    # ---- pull and merge requests

    def open_request(self, branch: str, base: str, title: str, body: str) -> str:
        """Open the pull (merge) request; its URL."""
        if self.need().kind == "github":
            return self._gh("pr", "create", "--repo", self.slug, "--head", branch, "--base", base,
                            "--title", title, "--body", body).strip()
        out = self._glab("mr", "create", "-R", self.slug, "--source-branch", branch, "--target-branch", base,
                         "--title", title, "--description", body, "--yes", "--no-editor")
        urls = re.findall(r"https?://\S+", out)
        return urls[-1] if urls else out.strip()

    def merge_request(self, branch: str) -> bool:
        """Squash-merge the request; True only once the forge reports it merged."""
        if self.need().kind == "github":
            self._gh("pr", "merge", branch, "--repo", self.slug, "--squash", "--delete-branch")
            return self._gh("pr", "view", branch, "--repo", self.slug, "--json", "state", "-q", ".state").strip() == "MERGED"
        self._glab("mr", "merge", branch, "-R", self.slug, "--squash", "--remove-source-branch", "--yes")
        view = self._glab("mr", "view", branch, "-R", self.slug, "--output", "json")
        return re.search(r'"state"\s*:\s*"merged"', view) is not None

    def open_requests(self, base: str) -> list[tuple[int, str]]:
        """(number, branch) of the open requests aimed at `base` from this project's own branches."""
        if self.need().kind == "github":
            rows = json.loads(self._gh("pr", "list", "--repo", self.slug, "--state", "open", "--base", base, "--limit", "200",
                                       "--json", "number,headRefName,isCrossRepository"))
            return [(row["number"], row["headRefName"]) for row in rows if not row["isCrossRepository"]]
        rows = json.loads(self._glab("mr", "list", "-R", self.slug, "--target-branch", base, "--per-page", str(PAGE),
                                     "--output", "json"))
        return [(row["iid"], row["source_branch"]) for row in rows if row["source_project_id"] == row["target_project_id"]]

    def close_request(self, number: int, note: str) -> bool:
        """Close the request with a note; True only once the forge reports it closed."""
        if self.need().kind == "github":
            self._gh("pr", "close", str(number), "--repo", self.slug, "--comment", note)
            view = self._gh("pr", "view", str(number), "--repo", self.slug, "--json", "state")
        else:
            self._glab("mr", "note", str(number), "-R", self.slug, "--message", note)
            self._glab("mr", "close", str(number), "-R", self.slug)
            view = self._glab("mr", "view", str(number), "-R", self.slug, "--output", "json")
        return bool(json.loads(view)["state"].lower() == "closed")

    # ---- issues

    def open_issues(self, title: str, label: str = "") -> list[Issue]:
        """The open issues of exactly that title; `label` narrows the search."""
        if self.need().kind == "github":
            rows = json.loads(self._gh("issue", "list", "--repo", self.slug, "--state", "open",
                                       *(["--label", label] if label else []), "--limit", "200",
                                       "--json", "number,title,body,comments"))
            return [Issue(r["number"], title, str(r.get("body", "")),
                          tuple(str(c.get("body", "")) for c in r.get("comments") or [])) for r in rows if r["title"] == title]
        rows = json.loads(self._glab("issue", "list", "-R", self.slug, "--search", title, "--in", "title",
                                     *(["--label", label] if label else []), "--per-page", str(PAGE), "--output", "json"))
        return [Issue(r["iid"], title, str(r.get("description") or ""), self._notes(r["iid"]))
                for r in rows if r["title"] == title]

    def _notes(self, number: int) -> tuple[str, ...]:
        """The newest comments on a GitLab issue, oldest first, without the lines GitLab adds itself."""
        rows = json.loads(self._api(f"issues/{number}/notes?sort=desc&order_by=created_at&per_page={PAGE}"))
        return tuple(str(row["body"]) for row in reversed(rows) if not row.get("system"))

    def comment_issue(self, number: int, body: str) -> None:
        if self.need().kind == "github":
            self._gh("issue", "comment", str(number), "--repo", self.slug, "--body", body)
        else:
            self._glab("issue", "note", str(number), "-R", self.slug, "--message", body)

    def create_issue(self, title: str, body: str, label: str) -> str:
        """Open an issue assigned to the person running this; its URL. GitLab makes a missing label by itself."""
        if self.need().kind == "gitlab":
            user = json.loads(self._glab("api", "--hostname", self.host, "user"))["username"]
            out = self._glab("issue", "create", "-R", self.slug, "--title", title, "--description", body,
                             "--assignee", user, "--label", label, "--yes")
            urls = re.findall(r"https?://\S+", out)
            return urls[-1] if urls else out.strip()
        create = ["issue", "create", "--repo", self.slug, "--title", title, "--body", body, "--assignee", "@me", "--label", label]
        try:
            return self._gh(*create).strip()
        except StepTimeout:
            raise  # the issue may exist: a second create could file it twice
        except StepError:
            self.run(["gh", "label", "create", label, "--repo", self.slug], self.root, step="gh label create", ok=(0, 1))
            return self._gh(*create).strip()

    def close_issue(self, number: int, note: str) -> None:
        if self.need().kind == "github":
            self._gh("issue", "close", str(number), "--repo", self.slug, "--comment", note)
        else:
            self._glab("issue", "note", str(number), "-R", self.slug, "--message", note)
            self._glab("issue", "close", str(number), "-R", self.slug)

    # ---- release files

    def upload_release(self, package: str, version: str, tag: str, files: list[Path]) -> None:
        """Hand the files to the forge: a GitHub release's assets, or the GitLab project's package index."""
        if self.need().kind == "github":
            try:
                self._gh("release", "view", tag, "--repo", self.slug)
            except StepTimeout:
                raise
            except StepError:
                self._gh("release", "create", tag, "--repo", self.slug, "--verify-tag", "--title", tag,
                         "--notes", f"{package} {version}. The tag message is the release record.")
            self._gh("release", "upload", tag, *map(str, files), "--repo", self.slug)
            return
        for path in files:
            # GitLab may record only the digest it is sent, and a file without one can never be checked against the tag.
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self._api("packages/pypi", "--method", "POST", "--form", f"content=@{path}", "--form", f"name={package}",
                      "--form", f"version={version}", "--form", f"sha256_digest={digest}")

    def released_files(self, package: str, version: str, tag: str) -> dict[str, tuple[int, str]]:
        """name -> (size, SHA-256) of the release's files as the forge itself reports them; the digest is empty when it stored none."""
        if self.need().kind == "github":
            data = json.loads(self._gh("api", f"repos/{self.slug}/releases/tags/{tag}"))
            return {a["name"]: (a["size"], str(a.get("digest") or "").removeprefix("sha256:")) for a in data["assets"]}
        found: dict[str, tuple[int, str]] = {}
        for row in json.loads(self._api(f"packages?package_type=pypi&package_name={quote(package)}&per_page={PAGE}")):
            if row["name"] == package and row["version"] == version:
                for f in json.loads(self._api(f"packages/{row['id']}/package_files?per_page={PAGE}")):
                    found[f["file_name"]] = (f["size"], str(f.get("file_sha256") or ""))
        return found


def connect(root: Path, remote: str, kind: str = "", runner: Run = run) -> Forge:
    """The forge behind a git remote of `root`; `kind` is a configured answer, empty to derive it from the host."""
    if kind == "none":
        return Forge("none", root, remote, run=runner)
    url = runner(["git", "remote", "get-url", remote], root, step="read remote").strip()
    try:
        host, slug = remote_slug(url)
    except StepError:
        if kind:
            raise
        return Forge("none", root, remote, run=runner)  # a folder or a file URL: plain git, no forge
    return Forge(kind or kind_of(host), root, remote, host, slug, runner)
