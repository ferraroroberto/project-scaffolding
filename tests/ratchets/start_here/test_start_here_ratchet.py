"""The start here ratchet: the two guide pages, the README link, the page's shape, no leftover template text.

Each rule runs on a throwaway repo, so a hit is the real one an adopter would see. The shipped templates
are held to the ratchet's shape rule, so the template and the check cannot drift apart.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from scripts.ratchets import start_here_ratchet as shr
from src.no_window import NO_WINDOW

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "scripts" / "ratchets" / "start_here_ratchet.py"
TEMPLATES = REPO_ROOT / "docs" / "templates"

START_HERE = """\
# Start here: install and run Demo

Intro line. How it works: [quick-reference.md](quick-reference.md).

## 1. Check the prerequisites

```powershell
git --version
```

- **Check:** it prints a version.
- **If it fails:** install git and open a new terminal.

## 2. Start the app

```powershell
.\\tray.bat
```

- **Check:** `/healthz` answers 200.
- **If it fails:** read `data/logs/`.

## For an agent

Work the steps in order and run each check first. Stop at every step marked **human**.
"""
QUICK_REFERENCE = "# Quick reference: how Demo works\n\nOne paragraph.\n\n## Ports\n\n| Port | Serves |\n|---|---|\n| 8130 | UI |\n"
README = "# Demo\n\n## Install\n\nSee [start-here](docs/start-here.md).\n"
FLEET = '[start_here_ratchet]\nenabled = true\n'


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo that follows the template: both pages, the README link, the closing block."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/start-here.md").write_text(START_HERE, encoding="utf-8")
    (tmp_path / "docs/quick-reference.md").write_text(QUICK_REFERENCE, encoding="utf-8")
    (tmp_path / "README.md").write_text(README, encoding="utf-8")
    (tmp_path / ".fleet.toml").write_text(FLEET, encoding="utf-8")
    return tmp_path


def settings(**kw: object) -> shr.Settings:
    parsed = shr.parse_config({"start_here_ratchet": {"enabled": True, **kw}})
    assert parsed is not None
    return parsed


def hits(root: Path) -> dict[str, str]:
    return shr.scan(root, settings())


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args], capture_output=True,
                          text=True, encoding="utf-8", timeout=60, check=False, creationflags=NO_WINDOW)


def test_a_repo_that_follows_the_template_has_no_hit(repo: Path) -> None:
    assert hits(repo) == {}
    assert run(repo, "--init").returncode == 0
    done = run(repo)
    assert done.returncode == 0, done.stdout
    assert "PASS (0 baselined hit(s), none new)" in done.stdout


@pytest.mark.parametrize("page", ["start-here.md", "quick-reference.md"])
def test_a_missing_page_is_a_hit(repo: Path, page: str) -> None:
    (repo / "docs" / page).unlink()
    assert list(hits(repo)) == [f"pages-present: docs/{page}"]


def test_a_readme_without_the_link_is_a_hit(repo: Path) -> None:
    (repo / "README.md").write_text("# Demo\n\n## Install\n\nRun setup.\n", encoding="utf-8")
    assert list(hits(repo)) == ["readme-link: README.md"]


def test_a_link_inside_a_code_fence_or_to_another_page_is_not_the_link(repo: Path) -> None:
    (repo / "README.md").write_text(
        "# Demo\n\n```md\n[start](docs/start-here.md)\n```\n\nSee [quick](docs/quick-reference.md).\n", encoding="utf-8")
    assert list(hits(repo)) == ["readme-link: README.md"]


@pytest.mark.parametrize("link", ["[s](./docs/start-here.md)", "[s](docs/start-here.md#2-start)",
                                  "[s](</docs/start-here.md>)", "[s]: docs/start-here.md",
                                  "[s](docs\\start-here.md)"])
def test_the_link_forms_that_reach_the_page_count(repo: Path, link: str) -> None:
    (repo / "README.md").write_text(f"# Demo\n\n{link}\n", encoding="utf-8")
    assert hits(repo) == {}


def test_a_link_to_a_url_with_the_same_tail_is_not_the_link(repo: Path) -> None:
    (repo / "README.md").write_text("# Demo\n\n[s](https://example.com/docs/start-here.md)\n", encoding="utf-8")
    assert list(hits(repo)) == ["readme-link: README.md"]


def test_a_missing_readme_is_a_hit(repo: Path) -> None:
    (repo / "README.md").unlink()
    assert list(hits(repo)) == ["readme-link: README.md"]


def test_a_page_without_the_for_an_agent_block_is_a_hit(repo: Path) -> None:
    page = repo / "docs/start-here.md"
    page.write_text(START_HERE.split("## For an agent")[0], encoding="utf-8")
    assert list(hits(repo)) == ["start-here-shape: docs/start-here.md for-an-agent"]


def test_the_for_an_agent_block_must_close_the_page(repo: Path) -> None:
    page = repo / "docs/start-here.md"
    page.write_text(START_HERE + "\n## Next\n\nMore.\n", encoding="utf-8")
    assert list(hits(repo)) == ["start-here-shape: docs/start-here.md for-an-agent"]


def test_a_step_without_a_check_or_a_fail_line_is_a_hit(repo: Path) -> None:
    page = repo / "docs/start-here.md"
    page.write_text(START_HERE.replace("- **Check:** it prints a version.\n", "")
                    .replace("- **If it fails:** read `data/logs/`.\n", ""), encoding="utf-8")
    assert sorted(hits(repo)) == ["start-here-shape: docs/start-here.md step 1 check",
                                  "start-here-shape: docs/start-here.md step 2 fail"]


def test_a_page_with_no_numbered_step_is_a_hit(repo: Path) -> None:
    (repo / "docs/start-here.md").write_text("# Start\n\n## Install\n\nRun it.\n\n## For an agent\n\nGo.\n",
                                             encoding="utf-8")
    assert list(hits(repo)) == ["start-here-shape: docs/start-here.md steps"]


def test_a_heading_inside_a_code_fence_is_not_a_step(repo: Path) -> None:
    page = repo / "docs/start-here.md"
    page.write_text(START_HERE.replace("git --version", "## 3. Not a step\ngit --version"), encoding="utf-8")
    assert hits(repo) == {}


@pytest.mark.parametrize("template", ["start-here.md", "quick-reference.md"])
def test_a_copied_template_is_a_placeholder_hit(repo: Path, template: str) -> None:
    (repo / "docs" / template).write_text((TEMPLATES / template).read_text(encoding="utf-8"), encoding="utf-8")
    found = [h for h in hits(repo) if h.startswith("placeholders:")]
    assert f"placeholders: docs/{template} template comment" in found
    assert f"placeholders: docs/{template} angle bracket" in found


def test_the_shipped_start_here_template_has_the_shape_the_ratchet_checks(repo: Path) -> None:
    """The template's own steps and closing block satisfy the shape rule once its placeholders are filled."""
    (repo / "docs/start-here.md").write_text((TEMPLATES / "start-here.md").read_text(encoding="utf-8"),
                                             encoding="utf-8")
    assert [h for h in hits(repo) if h.startswith("start-here-shape")] == []


def test_an_angle_bracket_in_a_command_is_not_a_placeholder(repo: Path) -> None:
    page = repo / "docs/quick-reference.md"
    page.write_text(QUICK_REFERENCE + "\nRestart: `restart --port <port>` or `--app <module:attr>`.\n",
                    encoding="utf-8")
    assert hits(repo) == {}


def test_a_baselined_hit_passes_and_a_new_one_fails(repo: Path) -> None:
    (repo / "docs/quick-reference.md").unlink()
    assert run(repo, "--init").returncode == 0
    assert run(repo).returncode == 0
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    failed = run(repo)
    assert failed.returncode == 1
    assert "[readme-link]" in failed.stdout


def test_the_baseline_only_shrinks(repo: Path) -> None:
    (repo / "docs/quick-reference.md").unlink()
    assert run(repo, "--init").returncode == 0
    (repo / "docs/quick-reference.md").write_text(QUICK_REFERENCE, encoding="utf-8")
    fixed = run(repo)
    assert fixed.returncode == 0 and "1 baselined hit(s) are fixed" in fixed.stdout
    assert run(repo, "--update-baseline").returncode == 0
    assert shr.read_baseline(repo / ".ratchets/start-here.json") == []
    (repo / "docs/start-here.md").unlink()
    refused = run(repo, "--update-baseline")
    assert refused.returncode == 1 and "nothing written" in refused.stdout
    assert shr.read_baseline(repo / ".ratchets/start-here.json") == []
    assert run(repo, "--update-baseline", "--allow-additions").returncode == 0
    assert shr.read_baseline(repo / ".ratchets/start-here.json") == ["pages-present: docs/start-here.md"]


def test_an_exemption_with_a_reason_passes_and_says_why(repo: Path) -> None:
    (repo / "docs/start-here.md").unlink()
    (repo / ".fleet.toml").write_text('[start_here_ratchet]\nenabled = true\nexempt = "a library, nothing to install"\n',
                                      encoding="utf-8")
    done = run(repo)
    assert done.returncode == 0
    assert "exempt: a library, nothing to install" in done.stdout
    assert run(repo, "--init").returncode == 2


@pytest.mark.parametrize("exempt", ["", "  ", 3])
def test_an_exemption_without_a_reason_is_a_config_error(exempt: object) -> None:
    with pytest.raises(shr.ConfigError):
        shr.parse_config({"start_here_ratchet": {"enabled": True, "exempt": exempt}})


def test_the_configuration_is_checked(repo: Path) -> None:
    with pytest.raises(shr.ConfigError):
        shr.parse_config({"start_here_ratchet": {"enabled": True, "rules": []}})
    with pytest.raises(shr.ConfigError):
        shr.parse_config({"start_here_ratchet": {"enabled": True, "readme": "../README.md"}})
    assert shr.parse_config({"start_here_ratchet": {"enabled": False}}) is None
    assert shr.parse_config({}) is None


def test_a_page_that_cannot_be_read_is_not_confirmed(repo: Path) -> None:
    assert run(repo, "--init").returncode == 0
    (repo / "docs/start-here.md").write_bytes(b"\xff\xfe\x00 not utf-8 \x80")
    done = run(repo)
    assert done.returncode == 3 and "NOT CONFIRMED" in done.stdout


def test_a_missing_baseline_fails(repo: Path) -> None:
    done = run(repo)
    assert done.returncode == 1 and "baseline .ratchets/start-here.json is missing" in done.stdout
