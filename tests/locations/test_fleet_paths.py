"""Unit tests for the fleet-paths resolver.

One test per resolution step and per precedence edge, plus the unresolved
cases. The load-bearing ones are the "set but wrong" tests: a bad variable or
``fleet.toml`` value must come back ``unknown`` with its reason, never fall
through to a later step, or a typo silently points fleet code at another tree.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from src.fleet_paths import (
    CONFIG_HOME_ENV,
    FLEET_HOME_ENV,
    FLEET_ROOT_ENV,
    UNKNOWN,
    config_home,
    config_python,
    fleet_home,
    fleet_root,
    main,
    repo,
)
from tests.host._synthetic_host import SyntheticHost


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No ambient override or real ``~/.fleet`` leaks in from the developer's machine."""
    monkeypatch.delenv(CONFIG_HOME_ENV, raising=False)
    monkeypatch.delenv(FLEET_ROOT_ENV, raising=False)
    monkeypatch.setenv(FLEET_HOME_ENV, str(tmp_path / "fleet-home"))


def _dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_fleet_file(text: str) -> Path:
    fleet_file = _dir(fleet_home()) / "fleet.toml"
    fleet_file.write_text(text, encoding="utf-8")
    return fleet_file


def _toml_fields(**fields: Path) -> str:
    lines = ["version = 1", "config_kind = 'fleet-config'"]
    lines += [f"{key} = '{value.as_posix()}'" for key, value in fields.items()]
    return "\n".join(lines) + "\n"


def _marked_module(tmp_path: Path) -> Path:
    """A module inside ``<tmp>/marked-root/repo`` whose repo carries a ``.fleet.toml``."""
    repo_dir = _dir(tmp_path / "marked-root" / "repo" / "src")
    (repo_dir.parent / ".fleet.toml").write_text("layer = 'enabling'\n", encoding="utf-8")
    module = repo_dir / "fleet_paths.py"
    module.write_text("", encoding="utf-8")
    return module


def _unmarked_module(tmp_path: Path) -> Path:
    module = _dir(tmp_path / "loose") / "fleet_paths.py"
    module.write_text("", encoding="utf-8")
    return module


# ------------------------------------------------------------ fleet home

def test_fleet_home_honours_override(tmp_path: Path) -> None:
    assert fleet_home() == tmp_path / "fleet-home"


def test_fleet_home_defaults_under_home(monkeypatch: pytest.MonkeyPatch, synthetic_host: SyntheticHost) -> None:
    monkeypatch.delenv(FLEET_HOME_ENV)
    assert fleet_home() == synthetic_host.home / ".fleet"


# ---------------------------------------------------------- environment

def test_env_wins_over_fleet_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env_config, file_config = _dir(tmp_path / "env-config"), _dir(tmp_path / "file-config")
    env_root, file_root = _dir(tmp_path / "env-root"), _dir(tmp_path / "file-root")
    _write_fleet_file(_toml_fields(config_home=file_config, fleet_root=file_root))
    monkeypatch.setenv(CONFIG_HOME_ENV, str(env_config))
    monkeypatch.setenv(FLEET_ROOT_ENV, str(env_root))
    assert config_home().path == env_config
    assert config_home().source == f"env:{CONFIG_HOME_ENV}"
    assert fleet_root(anchor=_marked_module(tmp_path)).path == env_root


def test_env_not_a_directory_is_unknown_not_fallthrough(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _write_fleet_file(_toml_fields(fleet_root=_dir(tmp_path / "file-root")))
    monkeypatch.setenv(FLEET_ROOT_ENV, str(tmp_path / "absent"))
    result = fleet_root(anchor=_marked_module(tmp_path))
    assert result.path is None and result.source == UNKNOWN
    assert "not an existing directory" in result.reason


def test_env_relative_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CONFIG_HOME_ENV, "relative/config")
    assert "not an absolute path" in config_home().reason


# ----------------------------------------------------------- fleet.toml

def test_fleet_file_answers_both(tmp_path: Path) -> None:
    config, root = _dir(tmp_path / "config"), _dir(tmp_path / "root")
    fleet_file = _write_fleet_file(_toml_fields(config_home=config, fleet_root=root))
    assert config_home().path == config
    assert config_home().source == f"file:{fleet_file}"
    assert fleet_root(anchor=_marked_module(tmp_path)).path == root


def test_fleet_file_bad_value_is_unknown_not_fallthrough(tmp_path: Path) -> None:
    _write_fleet_file(_toml_fields(fleet_root=tmp_path / "absent"))
    result = fleet_root(anchor=_marked_module(tmp_path))
    assert result.path is None and "key 'fleet_root'" in result.reason


def test_fleet_file_wrong_version_is_unknown(tmp_path: Path) -> None:
    _write_fleet_file(f"version = 2\nconfig_home = '{_dir(tmp_path / 'c').as_posix()}'\n")
    assert "version 2" in config_home().reason


def test_fleet_file_unparsable_is_unknown() -> None:
    _write_fleet_file("version = = 1\n")
    assert "cannot read" in config_home().reason


def test_fleet_file_without_key_falls_through_to_marker(tmp_path: Path) -> None:
    _write_fleet_file("version = 1\n")
    result = fleet_root(anchor=_marked_module(tmp_path))
    assert result.path == tmp_path / "marked-root"
    assert result.source.startswith("marker:")


# --------------------------------------------------------- marker walk

def test_marker_gives_the_root_only(tmp_path: Path) -> None:
    assert fleet_root(anchor=_marked_module(tmp_path)).path == tmp_path / "marked-root"
    home = config_home()
    assert home.path is None and CONFIG_HOME_ENV in home.reason


def test_nothing_answers_is_unknown(tmp_path: Path) -> None:
    result = fleet_root(anchor=_unmarked_module(tmp_path))
    assert result.path is None and result.source == UNKNOWN
    assert "no .fleet.toml" in result.reason


# ------------------------------------------------------- derived paths

def test_repo_under_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root = _dir(tmp_path / "root")
    sibling = _dir(root / "sibling")
    monkeypatch.setenv(FLEET_ROOT_ENV, str(root))
    assert repo("sibling").path == sibling


def test_repo_missing_folder_is_unknown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(FLEET_ROOT_ENV, str(_dir(tmp_path / "root")))
    result = repo("absent")
    assert result.path is None and "not an existing directory" in result.reason


def test_repo_unknown_root_is_unknown(tmp_path: Path) -> None:
    result = repo("sibling", anchor=_unmarked_module(tmp_path))
    assert result.path is None and result.reason.startswith("fleet root unknown")


def test_config_python_from_config_venv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    config = _dir(tmp_path / "config")
    bin_dir = "Scripts" if sys.platform == "win32" else "bin"
    python = _dir(config / ".venv" / bin_dir) / ("python.exe" if sys.platform == "win32" else "python")
    python.write_text("", encoding="utf-8")
    monkeypatch.setenv(CONFIG_HOME_ENV, str(config))
    assert config_python().path == python


def test_config_python_missing_is_unknown(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(CONFIG_HOME_ENV, str(_dir(tmp_path / "config")))
    assert "does not exist" in config_python().reason


def test_resolution_is_per_call(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    first, second = _dir(tmp_path / "first"), _dir(tmp_path / "second")
    monkeypatch.setenv(CONFIG_HOME_ENV, str(first))
    assert config_home().path == first
    monkeypatch.setenv(CONFIG_HOME_ENV, str(second))
    assert config_home().path == second


# ------------------------------------------------------------------- CLI

def test_cli_json_all_resolved_exits_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config, root = _dir(tmp_path / "config"), _dir(tmp_path / "root")
    bin_dir = "Scripts" if sys.platform == "win32" else "bin"
    (_dir(config / ".venv" / bin_dir) / ("python.exe" if sys.platform == "win32" else "python")).write_text("")
    _write_fleet_file(_toml_fields(config_home=config, fleet_root=root))
    assert main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["config_home"]["path"] == str(config)
    assert payload["fleet_root"]["path"] == str(root)


def test_cli_unknown_exits_three(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 3
    assert f"config_home={UNKNOWN} reason=" in capsys.readouterr().out
