"""The data structure reader on real SQLite files: links, unknown states, no row and no write."""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from src import schema_routes
from src.schema_routes import SchemaDatabase, SchemaUnknown, database_payload, read_schema, schema_router


def _make(path: Path, *statements: str, wal: bool = False) -> Path:
    with closing(sqlite3.connect(path)) as conn:
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    return path


def _links(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    return {(link["from"], ",".join(link["columns"])): link for link in read_schema(path)["links"]}


def _files(folder: Path) -> dict[str, str]:
    return {entry.name: hashlib.sha256(entry.read_bytes()).hexdigest() for entry in folder.iterdir()}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    made = tmp_path / "db"
    made.mkdir()
    return made


def test_declared_links_carry_their_columns_and_how_many(folder: Path) -> None:
    path = _make(
        folder / "a.db",
        "CREATE TABLE Users (id INTEGER PRIMARY KEY, boss_id INTEGER REFERENCES Users(id))",
        "CREATE TABLE posts (id INTEGER PRIMARY KEY, author INTEGER NOT NULL REFERENCES users)",
        "CREATE TABLE profiles (user INTEGER PRIMARY KEY REFERENCES users(id))",
        "CREATE TABLE lines (a INTEGER, b INTEGER, PRIMARY KEY (a, b))",
        "CREATE TABLE notes (x INTEGER, y INTEGER, gone INTEGER REFERENCES nowhere(id), "
        "FOREIGN KEY (x, y) REFERENCES lines(a, b))",
    )
    links = _links(path)
    assert links[("posts", "author")] == {
        "from": "posts", "columns": ["author"], "to": "Users", "to_columns": ["id"],
        "kind": "declared", "one": False, "optional": False, "known": True,
    }
    assert links[("Users", "boss_id")]["optional"] is True
    assert links[("profiles", "user")]["one"] is True
    assert links[("notes", "x,y")]["to_columns"] == ["a", "b"]
    assert (links[("notes", "gone")]["to"], links[("notes", "gone")]["known"]) == ("nowhere", False)
    assert all(link["kind"] == "declared" for link in links.values())


def test_a_column_named_after_a_table_is_an_inferred_link(folder: Path) -> None:
    path = _make(
        folder / "a.db",
        "CREATE TABLE users (id INTEGER PRIMARY KEY)",
        "CREATE TABLE categories (category_id TEXT PRIMARY KEY)",
        "CREATE TABLE posts (id INTEGER PRIMARY KEY, user_id INTEGER, category_id TEXT, users_id INTEGER)",
    )
    links = _links(path)
    assert {key: (link["to"], link["to_columns"], link["kind"]) for key, link in links.items()} == {
        ("posts", "user_id"): ("users", ["id"], "inferred"),
        ("posts", "users_id"): ("users", ["id"], "inferred"),
        ("posts", "category_id"): ("categories", ["category_id"], "inferred"),
    }


def test_a_link_is_not_guessed_when_the_name_the_key_or_the_type_does_not_fit(folder: Path) -> None:
    path = _make(
        folder / "a.db",
        "CREATE TABLE box (id INTEGER PRIMARY KEY)",
        "CREATE TABLE tag (id INTEGER PRIMARY KEY)",
        "CREATE TABLE cat (id INTEGER PRIMARY KEY)",
        "CREATE TABLE cats (id INTEGER PRIMARY KEY)",
        "CREATE TABLE dogs (id INTEGER PRIMARY KEY)",
        "CREATE TABLE doges (id INTEGER PRIMARY KEY)",
        "CREATE TABLE pairs (a INTEGER, b INTEGER, PRIMARY KEY (a, b))",
        "CREATE TABLE plain (value TEXT)",
        "CREATE TABLE t (box_id INTEGER, tag_id TEXT, dog_id INTEGER, pair_id INTEGER, "
        "plain_id INTEGER, t_id INTEGER, nothing_id INTEGER, cat_id)",
    )
    links = _links(path)
    # The exact name wins over a plural; an untyped column agrees with any key;
    # `dog` may be `dogs` or `doges`, so it is neither.
    assert {key[1]: link["to"] for key, link in links.items()} == {"box_id": "box", "cat_id": "cat"}


def test_a_declared_column_is_not_inferred_again(folder: Path) -> None:
    path = _make(
        folder / "a.db",
        "CREATE TABLE users (id INTEGER PRIMARY KEY)",
        "CREATE TABLE posts (USER_ID INTEGER REFERENCES users(id))",
    )
    (link,) = read_schema(path)["links"]
    assert link["kind"] == "declared"


def test_tables_views_columns_and_indexes(folder: Path) -> None:
    path = _make(
        folder / "a.db",
        "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(20) NOT NULL UNIQUE, "
        "low TEXT AS (lower(name)))",
        "CREATE INDEX t_low ON t (low, lower(name)) WHERE name <> 'x'",
        "CREATE VIEW v AS SELECT name FROM t",
        "CREATE VIEW broken AS SELECT * FROM not_there",
    )
    tables = {table["name"]: table for table in read_schema(path)["tables"]}
    assert list(tables) == ["broken", "t", "v"]  # no sqlite_sequence
    assert [(c["name"], c["type"], c["pk"], c["not_null"], c["generated"]) for c in tables["t"]["columns"]] == [
        ("id", "INTEGER", 1, False, False), ("name", "VARCHAR(20)", 0, True, False), ("low", "TEXT", 0, False, True),
    ]
    indexes = {index["name"]: index for index in tables["t"]["indexes"]}
    assert indexes["t_low"] == {
        "name": "t_low", "unique": False, "origin": "c", "partial": True, "columns": ["low", None],
    }
    assert indexes["sqlite_autoindex_t_1"]["unique"] is True
    assert (tables["v"]["kind"], tables["v"]["columns"][0]["name"]) == ("view", "name")
    assert (tables["broken"]["kind"], tables["broken"]["columns"]) == ("view", None)


def test_a_virtual_table_hides_its_storage_tables(folder: Path) -> None:
    path = _make(folder / "a.db", "CREATE VIRTUAL TABLE found USING fts5(body)")
    (table,) = read_schema(path)["tables"]
    assert (table["name"], table["kind"], [c["name"] for c in table["columns"]]) == ("found", "virtual", ["body"])


def test_no_relationships_and_no_tables_are_known_and_empty(folder: Path) -> None:
    unlinked = database_payload(SchemaDatabase("a", "A", _make(folder / "a.db", "CREATE TABLE t (v TEXT)")))
    assert (unlinked["state"], len(unlinked["tables"]), unlinked["links"]) == ("ok", 1, [])
    (folder / "empty.db").write_bytes(b"")
    empty = database_payload(SchemaDatabase("e", "E", folder / "empty.db"))
    assert (empty["state"], empty["tables"], empty["links"]) == ("ok", [], [])


def test_a_file_that_was_not_read_is_unknown_and_says_why(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (folder / "text.db").write_text("not a database at all, only text", encoding="utf-8")
    (folder / "dir.db").mkdir()
    torn = _make(folder / "torn.db", "CREATE TABLE t (v TEXT)")
    torn.write_bytes(torn.read_bytes()[:100] + b"\xff" * 4000)
    crashed = _make(folder / "crashed.db", "CREATE TABLE t (v TEXT)", wal=True)
    (folder / "crashed.db-wal").write_bytes(b"left behind")
    locked = _make(folder / "locked.db", "CREATE TABLE t (v TEXT)")
    monkeypatch.setattr(schema_routes, "_TIMEOUT_SECONDS", 0.05)
    with closing(sqlite3.connect(locked)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        reasons = {
            name: database_payload(SchemaDatabase(name, name, folder / name))
            for name in ("nope.db", "text.db", "dir.db", "torn.db", crashed.name, locked.name)
        }
    assert {name: entry["reason"] for name, entry in reasons.items()} == {
        "nope.db": "missing", "text.db": "not-a-database", "dir.db": "unreadable", "torn.db": "unreadable",
        "crashed.db": "needs-recovery", "locked.db": "busy",
    }
    assert all((entry["state"], entry["tables"], entry["links"]) == ("unknown", None, None) for entry in reasons.values())


def _reads_of(monkeypatch: pytest.MonkeyPatch, after_first: Callable[[], None] = lambda: None) -> list[str]:
    """Record each look at the file, running *after_first* once the first one has answered."""
    open_uri = schema_routes._open_uri
    reads: list[str] = []

    def spy(path: Path) -> str:
        reads.append(path.name)
        try:
            return open_uri(path)
        finally:
            if len(reads) == 1:
                after_first()

    monkeypatch.setattr(schema_routes, "_open_uri", spy)
    return reads


def test_a_wal_without_its_shm_for_one_read_is_read_again(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _make(folder / "a.db", "CREATE TABLE t (v TEXT)", wal=True)
    # What a writer opening or closing the file shows for an instant.
    log = folder / "a.db-wal"
    log.write_bytes(b"")
    reads = _reads_of(monkeypatch, after_first=log.unlink)
    payload = database_payload(SchemaDatabase("a", "A", path))
    assert (payload["state"], payload["reason"]) == ("ok", None)
    assert [table["name"] for table in payload["tables"]] == ["t"]
    assert len(reads) == 2


def test_a_wal_that_stays_without_its_shm_needs_recovery_after_bounded_reads(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _make(folder / "a.db", "CREATE TABLE t (v TEXT)", wal=True)
    (folder / "a.db-wal").write_bytes(b"left behind")
    before = _files(folder)
    reads = _reads_of(monkeypatch)
    payload = database_payload(SchemaDatabase("a", "A", path))
    assert (payload["state"], payload["reason"], payload["tables"]) == ("unknown", "needs-recovery", None)
    assert len(reads) == 5
    assert _files(folder) == before


def test_a_missing_file_is_not_created(folder: Path) -> None:
    with pytest.raises(SchemaUnknown):
        read_schema(folder / "nope.db")
    assert list(folder.iterdir()) == []


@pytest.mark.parametrize("wal", [False, True])
def test_a_read_changes_no_byte_and_leaves_no_file(folder: Path, wal: bool) -> None:
    path = _make(folder / "a.db", "CREATE TABLE t (id INTEGER PRIMARY KEY)", wal=wal)
    before = _files(folder)
    assert list(before) == ["a.db"]
    assert [table["name"] for table in read_schema(path)["tables"]] == ["t"]
    assert _files(folder) == before


def test_a_database_in_use_is_read_with_what_its_writer_committed(folder: Path) -> None:
    path = _make(folder / "a.db", "CREATE TABLE t (id INTEGER PRIMARY KEY)", wal=True)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("CREATE TABLE later (id INTEGER)")
        writer.commit()
        names = sorted(entry.name for entry in folder.iterdir())
        main, log = path.read_bytes(), (folder / "a.db-wal").read_bytes()
        assert [table["name"] for table in read_schema(path)["tables"]] == ["later", "t"]
        assert sorted(entry.name for entry in folder.iterdir()) == names
        assert (path.read_bytes(), (folder / "a.db-wal").read_bytes()) == (main, log)


def test_every_connection_refuses_a_write(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[str] = []
    collect = schema_routes._collect

    def spy(conn: sqlite3.Connection) -> dict[str, Any]:
        with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
            conn.execute("CREATE TABLE written (id INTEGER)")
        opened.append("tried")
        return collect(conn)

    monkeypatch.setattr(schema_routes, "_collect", spy)
    read_schema(_make(folder / "a.db", "CREATE TABLE t (v TEXT)"))
    read_schema(_make(folder / "b.db", "CREATE TABLE t (v TEXT)", wal=True))
    assert opened == ["tried", "tried"]


def test_a_writer_that_arrives_during_a_lock_free_read_is_read_again(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _make(folder / "a.db", "CREATE TABLE t (v TEXT)", wal=True)
    collect = schema_routes._collect
    reads: list[int] = []

    def late_writer(conn: sqlite3.Connection) -> dict[str, Any]:
        found = collect(conn)
        reads.append(len(found["tables"]))
        if len(reads) == 1:
            _make(path, "CREATE TABLE arrived (v TEXT)")
        return found

    monkeypatch.setattr(schema_routes, "_collect", late_writer)
    assert [table["name"] for table in read_schema(path)["tables"]] == ["arrived", "t"]
    assert reads == [1, 2]


def _guard(request: Request) -> None:
    if request.headers.get("authorization") != "Bearer ok":
        raise HTTPException(status_code=401, detail="sign in")


@pytest.fixture
def client(folder: Path) -> Iterator[TestClient]:
    _make(
        folder / "a.db",
        "CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT DEFAULT 'SECRET-default' "
        "CHECK (name <> 'SECRET-check'))",
        "CREATE INDEX people_name ON people (name, name || 'SECRET-expression') WHERE name <> 'SECRET-partial'",
        "CREATE VIEW v AS SELECT name FROM people WHERE name = 'SECRET-view'",
        "INSERT INTO people (name) VALUES ('SECRET-row')",
    )
    app = FastAPI()
    app.include_router(schema_router(
        [SchemaDatabase("a", "People", folder / "a.db"), SchemaDatabase("b", "Gone", folder / "gone.db")],
        guard=_guard,
    ))
    with TestClient(app) as made:
        yield made


def test_the_route_lists_every_database_and_sends_no_value_and_no_path(client: TestClient, folder: Path) -> None:
    reply = client.get("/api/schema", headers={"authorization": "Bearer ok"})
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "no-store"
    first, second = reply.json()["databases"]
    assert (first["label"], first["state"], [t["name"] for t in first["tables"]]) == ("People", "ok", ["people", "v"])
    assert (second["label"], second["state"], second["reason"]) == ("Gone", "unknown", "missing")
    assert "SECRET" not in reply.text
    assert folder.name + "/" not in reply.text and "a.db" not in reply.text


def test_the_route_is_behind_the_guard(client: TestClient) -> None:
    assert client.get("/api/schema").status_code == 401


def test_databases_must_be_declared_with_their_own_ids(folder: Path) -> None:
    one = SchemaDatabase("a", "A", folder / "a.db")
    for databases in ([], [one, one]):
        with pytest.raises(ValueError, match="its own id"):
            schema_router(databases, guard=_guard)
