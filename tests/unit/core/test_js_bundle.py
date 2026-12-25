"""The vendored ES-module bundle: built once per source state, every chunk import stamped, its graph preloaded."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from src.js_bundle import (
    BUNDLE_DIR,
    BundleError,
    JsBundle,
    JsBundleHost,
    Runner,
    build_js_bundle,
    bundle_closure,
    bundle_key,
    expand_preloads,
    link_js_bundle,
    run_esbuild,
    static_import_closure,
)

_FLEET = "0123abcd"


def _tree(tmp_path: Path) -> Path:
    """main.js -> a.js statically, -> views/lazy.js lazily; lazy.js -> a.js."""
    static = tmp_path / "static"
    (static / "views").mkdir(parents=True)
    (static / "main.js").write_text(
        "import { a } from './a.js';\nimport('./views/lazy.js').then((m) => m.run(a));\n", encoding="utf-8")
    (static / "a.js").write_text("export const a = import.meta.url;\n", encoding="utf-8")
    (static / "views" / "lazy.js").write_text(
        "import { a } from '../a.js';\nexport function run(x) { return [a, x]; }\n", encoding="utf-8")
    return static


def _fake_esbuild(calls: list[Path]) -> Runner:
    """Writes what esbuild writes for ``_tree``: an entry, a shared chunk, a lazy chunk, a map, a metafile."""

    def run(static_dir: Path, out_dir: Path, entry: str) -> None:
        calls.append(out_dir)
        out_dir.mkdir(parents=True)
        (out_dir / "main.js").write_text(
            'import {\n  a\n} from "./chunk-AAAA.js";\nimport("./lazy-BBBB.js");\n'
            "//# sourceMappingURL=main.js.map\n", encoding="utf-8")
        (out_dir / "chunk-AAAA.js").write_text("var a = import.meta.url;\nexport { a };\n", encoding="utf-8")
        (out_dir / "lazy-BBBB.js").write_text('import "./chunk-AAAA.js";\n', encoding="utf-8")
        rel = Path("..") / ".." / static_dir.name / "main.js"
        (out_dir / "main.js.map").write_text(
            json.dumps({"version": 3, "sources": [rel.as_posix()], "mappings": ""}), encoding="utf-8")
        out = "../cache/x"
        static_import = {"kind": "import-statement", "path": f"{out}/chunk-AAAA.js"}
        (out_dir / "meta.json").write_text(json.dumps({"outputs": {
            f"{out}/main.js": {"entryPoint": "main.js", "imports": [
                static_import, {"kind": "dynamic-import", "path": f"{out}/lazy-BBBB.js"}]},
            f"{out}/lazy-BBBB.js": {"entryPoint": "views/lazy.js", "imports": [static_import]},
            f"{out}/chunk-AAAA.js": {"imports": []},
            f"{out}/main.js.map": {"imports": []},
        }}), encoding="utf-8")

    return run


def _build(tmp_path: Path, calls: list[Path] | None = None) -> JsBundle:
    bundle = build_js_bundle(_tree(tmp_path), tmp_path / "cache", _FLEET,
                             run=_fake_esbuild(calls if calls is not None else []))
    assert bundle is not None
    return bundle


def test_the_source_closure_follows_static_imports_only(tmp_path: Path) -> None:
    static = _tree(tmp_path)
    (static / "b.js").write_text("export const b = 1;\n", encoding="utf-8")
    (static / "c.js").write_text("export * from './b.js';\nimport './missing.js';\n", encoding="utf-8")
    (static / "main.js").write_text(
        "import { a } from './a.js?v=old';\nimport './c.js';\nimport('./views/lazy.js');\n", encoding="utf-8")
    # Breadth first, the stamp ignored, the lazy view left out, a missing file skipped.
    assert static_import_closure(static, "main.js") == ["main.js", "a.js", "c.js", "b.js"]
    assert static_import_closure(static, "views/lazy.js") == ["views/lazy.js", "a.js"]


def test_markers_expand_to_the_source_graph_minus_excluded_entries(tmp_path: Path) -> None:
    static = _tree(tmp_path)
    shell = ('<head>\n  <!-- @modulepreload main.js -->\n</head>\n'
             '<template>\n    <!-- @modulepreload views/lazy.js -main.js -->\n</template>')
    assert expand_preloads(shell, static) == (
        '<head>\n  <link rel="modulepreload" href="/static/main.js">\n'
        '  <link rel="modulepreload" href="/static/a.js">\n</head>\n'
        '<template>\n    <link rel="modulepreload" href="/static/views/lazy.js">\n</template>')


def test_link_js_bundle_points_the_entry_script_at_the_bundle() -> None:
    shell = ('<script src="/static/vendor/x.js"></script>\n'
             '<script type="module" src="/static/main.js?v=12345678"></script>\n')
    assert link_js_bundle(shell) == (
        '<script src="/static/vendor/x.js"></script>\n'
        f'<script type="module" src="/static/{BUNDLE_DIR}/main.js"></script>\n')
    assert link_js_bundle('<script type="module" src="/s/app.js"></script>', "app.js", "/s/") == (
        f'<script type="module" src="/s/{BUNDLE_DIR}/app.js"></script>')


def test_the_cache_key_moves_with_the_sources_and_the_entry() -> None:
    assert bundle_key("a") != bundle_key("b")
    assert bundle_key("a") != bundle_key("a", "app.js")


def test_every_chunk_import_carries_the_stamp_and_maps_name_the_served_sources(tmp_path: Path) -> None:
    files = _build(tmp_path).files
    main = files["main.js"][0].decode()
    assert f'from "./chunk-AAAA.js?v={_FLEET}"' in main
    assert f'import("./lazy-BBBB.js?v={_FLEET}")' in main
    # A bare import is a load too: unstamped, the chunk would load twice under two URLs.
    assert files["lazy-BBBB.js"][0].decode() == f'import "./chunk-AAAA.js?v={_FLEET}";\n'
    assert files["main.js"][1] == "text/javascript"
    assert json.loads(files["main.js.map"][0])["sources"] == ["/static/main.js"]
    assert "meta.json" not in files


def test_the_chunk_graph_preloads_what_each_entry_needs(tmp_path: Path) -> None:
    """A lazy view's markers name its chunk and the shared chunks, never another entry's."""
    bundle = _build(tmp_path)
    assert bundle.closure("main.js") == ["main.js", "chunk-AAAA.js"]
    assert bundle.closure("./views/lazy.js") == ["lazy-BBBB.js", "chunk-AAAA.js"]
    assert bundle.closure("a.js") == []
    shell = "<template>\n  <!-- @modulepreload views/lazy.js -main.js -->\n</template>"
    assert expand_preloads(shell, tmp_path, bundle_closure(bundle)) == (
        f'<template>\n  <link rel="modulepreload" href="/static/{BUNDLE_DIR}/lazy-BBBB.js">\n</template>')


def test_a_restart_on_the_same_sources_reads_the_cache(tmp_path: Path) -> None:
    calls: list[Path] = []
    first = _build(tmp_path, calls)
    assert build_js_bundle(tmp_path / "static", tmp_path / "cache", _FLEET, run=_fake_esbuild(calls)) == first
    assert len(calls) == 1
    build_js_bundle(tmp_path / "static", tmp_path / "cache", "feedf00d", run=_fake_esbuild(calls))
    assert len(calls) == 2
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == [bundle_key("feedf00d")]


def test_a_failed_build_leaves_no_cache_and_nothing_to_bundle_is_none(tmp_path: Path) -> None:
    def broken(static_dir: Path, out_dir: Path, entry: str) -> None:
        out_dir.mkdir(parents=True)
        raise BundleError("esbuild exited 1")

    with pytest.raises(BundleError):
        build_js_bundle(_tree(tmp_path), tmp_path / "cache", _FLEET, run=broken)
    assert list((tmp_path / "cache").iterdir()) == []
    assert build_js_bundle(tmp_path, tmp_path / "none", _FLEET, run=broken) is None  # no entry
    assert build_js_bundle(tmp_path / "static", tmp_path / "none", "", run=broken) is None  # no hash


def test_a_build_that_writes_no_metafile_is_a_failure(tmp_path: Path) -> None:
    def no_meta(static_dir: Path, out_dir: Path, entry: str) -> None:
        out_dir.mkdir(parents=True)
        (out_dir / "main.js").write_text("", encoding="utf-8")

    with pytest.raises(BundleError, match="meta.json"):
        build_js_bundle(_tree(tmp_path), tmp_path / "cache", _FLEET, run=no_meta)


def test_the_host_serves_separate_modules_until_the_build_lands(tmp_path: Path) -> None:
    static = _tree(tmp_path)
    release = threading.Event()
    fake = _fake_esbuild([])

    def slow(static_dir: Path, out_dir: Path, entry: str) -> None:
        release.wait(timeout=10)
        fake(static_dir, out_dir, entry)

    host = JsBundleHost(static, tmp_path / "cache", _FLEET, run=slow)
    thread = host.start()
    shell = ('<!-- @modulepreload main.js -->\n'
             '<script type="module" src="/static/main.js"></script>')
    try:
        assert host.file("main.js") is None
        assert host.render_shell(shell) == (
            '<link rel="modulepreload" href="/static/main.js">\n'
            '<link rel="modulepreload" href="/static/a.js">\n'
            '<script type="module" src="/static/main.js"></script>')
    finally:
        release.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    hit = host.file("main.js")
    assert hit is not None and hit[1] == "text/javascript"
    assert host.file("nope.js") is None
    assert host.render_shell(shell) == (
        f'<link rel="modulepreload" href="/static/{BUNDLE_DIR}/main.js">\n'
        f'<link rel="modulepreload" href="/static/{BUNDLE_DIR}/chunk-AAAA.js">\n'
        f'<script type="module" src="/static/{BUNDLE_DIR}/main.js"></script>')
    # Opting out (a test sharing a live module instance) keeps the source graph.
    assert f"/static/{BUNDLE_DIR}/" not in host.render_shell(shell, bundled=False)


@pytest.mark.parametrize("error", [BundleError("npx not found"), RuntimeError("boom")])
def test_a_failed_or_crashing_build_stays_inside_its_thread(tmp_path: Path, error: Exception) -> None:
    def fail(static_dir: Path, out_dir: Path, entry: str) -> None:
        raise error

    host = JsBundleHost(_tree(tmp_path), tmp_path / "cache", _FLEET, run=fail)
    thread = host.start()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert host.bundle is None and host.file("main.js") is None


def test_no_npx_is_a_bundle_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(BundleError, match="npx not found"):
        run_esbuild(tmp_path, tmp_path / "out", "main.js")


def test_the_build_never_lets_npx_inherit_stdin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # An app started with an open, empty stdin pipe would otherwise leave npx waiting until the timeout.
    seen: dict[str, object] = {}

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(shutil, "which", lambda name: "npx")
    monkeypatch.setattr(subprocess, "run", fake_run)
    run_esbuild(tmp_path, tmp_path / "out", "main.js")
    assert seen.get("stdin") == subprocess.DEVNULL
