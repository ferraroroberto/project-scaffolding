"""Hand one tagged release to its channels: every remote's git host and forge, and wheelhouse folders.

The files are built again from the tag and must have the digests the tag records, so every channel gets the same bytes
whichever machine publishes. For each channel it writes what is missing, then reads the result back: the tag object on
the remote, and each file's size and SHA-256 as the forge or the folder has it. A write that was acknowledged counts
for nothing by itself, and a read-back that does not match is `unknown`.

- a GitHub remote: the tag, and the files as assets of its release (`gh`);
- a GitLab remote: the tag, and the files in the project's PyPI package registry (`glab`);
- any other remote: the tag alone, which is enough for a `git+` pin;
- a folder: the files, for `pip install --find-links`.

Credentials are the command line tools' own logins or their environment variables; none is read or passed here.
Run through `ratchets_release.py --publish`. Prints one `PUBLISH=<published|tag-only|dry-run|unknown|failed>` line per
channel. Exit: 0 all confirmed; 1 the files do not match the tag; 2 there is no tag; 3 a channel is not confirmed.
"""

from __future__ import annotations

import shutil
import tempfile
import tomllib
from functools import partial
from pathlib import Path

from scripts.ratchets.update_bot import bump as bot
from scripts.ratchets.update_bot import forge as forges
from scripts.ratchets.update_bot import release_files


def configured_remotes(root: Path) -> list[str]:
    """The git remotes `[release] remotes` names, `origin` when it says nothing; ValueError on a bad value."""
    path = root / ".fleet.toml"
    table = tomllib.loads(path.read_text(encoding="utf-8")).get("release", {}) if path.is_file() else {}
    remotes = table.get("remotes", ["origin"])
    if not isinstance(remotes, list) or not all(isinstance(r, str) and r for r in remotes):
        raise ValueError("[release] remotes must be a list of git remote names")
    return remotes


def _wanted(files: list[Path]) -> dict[str, tuple[int, str]]:
    return {path.name: (path.stat().st_size, release_files.sha256(path)) for path in files}


def _unmatched(files: list[Path], found: dict[str, tuple[int, str]]) -> list[Path]:
    wanted = _wanted(files)
    return [path for path in files if found.get(path.name) != wanted[path.name]]


def push_tag(repo: Path, remote: str, tag: str) -> None:
    """Push the tag; StepError unless the remote then holds this very tag object."""
    ref = f"refs/tags/{tag}"
    why = ""
    try:
        bot.run(["git", "push", "-q", remote, ref], repo, step="push tag")
    except bot.StepError as exc:
        why = f" ({exc})"
    ours = bot.run(["git", "rev-parse", ref], repo, step="read tag").strip()
    theirs = bot.run(["git", "ls-remote", remote, ref], repo, step="read tag back").split()
    if theirs[:1] != [ours]:
        raise bot.StepError(f"the remote does not hold this tag{why}")


def to_remote(repo: Path, remote: str, package: bot.Package, ver: str, files: list[Path]) -> tuple[str, str]:
    """(state, detail) of one git remote: its tag, then its forge's files."""
    tag = f"{package.tag_prefix}{ver}"
    push_tag(repo, remote, tag)
    forge = forges.connect(repo, remote, runner=bot.run)
    if forge.kind == "none":
        return "tag-only", "the tag is there; the host has no package channel this step drives"
    try:
        missing = _unmatched(files, forge.released_files(package.name, ver, tag))
    except (bot.StepError, ValueError, KeyError, TypeError):
        missing = files  # no release there yet; the read-back below decides
    why = ""
    if missing:
        try:
            forge.upload_release(package.name, ver, tag, missing)
        except bot.StepError as exc:
            why = f" ({exc})"
    found = forge.released_files(package.name, ver, tag)
    left = _unmatched(files, found)
    if left:
        bare = [p.name for p in left if p.name in found and not found[p.name][1]]
        other = [p.name for p in left if p.name not in bare]
        faults = [f"{forge.kind} stored no digest for {', '.join(bare)}"] if bare else []
        faults += [f"{forge.kind} does not report {', '.join(other)} with the recorded size and SHA-256"] if other else []
        return "unknown", "; ".join(faults) + why
    return "published", f"{forge.kind} reports {len(files)} file(s) with the recorded size and SHA-256"


def to_folder(folder: Path, files: list[Path]) -> tuple[str, str]:
    """(state, detail) of one wheelhouse folder. A file already there is never overwritten."""
    folder.mkdir(parents=True, exist_ok=True)  # runtime-write-exempt: the wheelhouse the operator names
    for path in files:
        if not (folder / path.name).exists():
            shutil.copyfile(path, folder / path.name)  # runtime-write-exempt: a release file, in that wheelhouse
    left = _unmatched(files, _wanted([p for f in files if (p := folder / f.name).is_file()]))
    if left:
        return "unknown", f"the folder holds other bytes for {', '.join(p.name for p in left)}"
    return "published", f"the folder holds {len(files)} file(s) with the recorded size and SHA-256"


def publish(repo: Path, package: bot.Package, ver: str, remotes: list[str], folders: list[Path], *,
            dry_run: bool = False) -> int:
    """Publish the release tagged in `repo` to every channel; the exit code."""
    tag = f"{package.tag_prefix}{ver}"
    work = Path(tempfile.mkdtemp(prefix=f"{package.slug}-publish-"))
    try:
        try:
            record = release_files.tag_record(repo, tag)
        except bot.StepError as exc:
            print(f"PUBLISH=error {exc}", flush=True)
            return 2
        kinds = ["wheel", *(["sdist"] if package.sdist else [])]
        if not all(f"{kind}_sha256" in record for kind in kinds):
            print(f"PUBLISH=error {tag} records no digest for its files; tag releases with --tag", flush=True)
            return 2
        try:
            bot.fetch_release(str(repo), ver, work / "source", package)
            files = release_files.build(work / "source", package.folder, work / "dist", sdist=package.sdist)
        except bot.StepError as exc:
            print(f"PUBLISH=failed {exc}", flush=True)
            return 1
        if [release_files.sha256(path) for path in files] != [record[f"{kind}_sha256"] for kind in kinds]:
            print(f"PUBLISH=failed a build of {tag} does not match the digests the tag records", flush=True)
            return 1
        worst = 0
        channels = [(name, partial(to_remote, repo, name, package, ver, files)) for name in remotes]
        channels += [(f"folder {n}", partial(to_folder, folder, files)) for n, folder in enumerate(folders, 1)]
        for name, send in channels:
            try:
                state, detail = ("dry-run", "nothing written") if dry_run else send()
            except (bot.StepError, OSError, ValueError, KeyError, TypeError) as exc:
                state, detail = "unknown", f"{type(exc).__name__}: {exc}"
            print(f"PUBLISH={state} channel={name} version={ver} {detail}", flush=True)
            worst = 3 if state == "unknown" else worst
        return worst
    finally:
        bot.remove_tree(work)
