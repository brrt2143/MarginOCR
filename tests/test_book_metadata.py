"""Migración y edición de fichas sobre una biblioteca de prueba."""

from contextlib import closing
import sqlite3
import uuid

import pytest

from test_book_notes_web import _photo_named, _plain_processor, _process

from marginocr.inbox import Inbox
from marginocr.review import Review

OLD_ID = "c" * 32
OLD_CREATED_AT = "2026-12-05T20:00:00Z"


def _seed_schema2(root):
    """Estado antiguo: solo las tablas books y settings del esquema 2."""
    with closing(sqlite3.connect(root / "inbox.sqlite3")) as conn, conn:
        conn.execute(
            "CREATE TABLE books ("
            "id TEXT PRIMARY KEY, title TEXT NOT NULL,"
            " author TEXT NOT NULL DEFAULT '',"
            " language TEXT NOT NULL DEFAULT 'spa+eng', created_at TEXT NOT NULL)"
        )
        conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute(
            "INSERT INTO books (id, title, author, language, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (OLD_ID, "Libro original", "Ana", "eng", OLD_CREATED_AT),
        )
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('active_book', ?)", (OLD_ID,)
        )
        conn.execute("PRAGMA user_version = 2")


def test_schema2_migration_backfills_and_keeps_old_fields(tmp_path):
    _seed_schema2(tmp_path)

    inbox = Inbox(tmp_path)
    book, = inbox.books()
    assert book["id"] == OLD_ID
    assert book["title"] == "Libro original"
    assert book["author"] == "Ana"
    assert book["language"] == "eng"
    assert book["created_at"] == OLD_CREATED_AT
    assert book["original_title"] == "Libro original"
    assert book["edition"] == ""
    assert book["isbn"] == ""
    assert book["tags"] == []
    assert inbox.active_book() == OLD_ID

    inbox.update_book(OLD_ID, "Libro corregido", "Ana García")
    updated, = inbox.books()
    assert updated["title"] == "Libro corregido"
    assert updated["id"] == OLD_ID
    assert updated["author"] == "Ana García"
    assert updated["original_title"] == "Libro original"
    assert updated["language"] == "eng"
    assert updated["created_at"] == OLD_CREATED_AT
    assert updated["edition"] == ""
    assert updated["isbn"] == ""
    assert updated["tags"] == []

    reopened = Inbox(tmp_path)
    kept, = reopened.books()
    assert kept["title"] == "Libro corregido"
    assert kept["original_title"] == "Libro original"
    assert reopened.active_book() == OLD_ID

    with closing(sqlite3.connect(tmp_path / "inbox.sqlite3")) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        assert {"books", "settings", "jobs", "sources", "rejections"} <= tables


def test_same_title_books_get_distinct_uuids_and_edits_stay_isolated(tmp_path):
    inbox = Inbox(tmp_path)
    first_id = inbox.add_book(
        "Vida de don Quijote", "Primera voz", edition=" 1ª ", isbn=" 978-0-306-40615-7 "
    )
    second_id = inbox.add_book("Vida de don Quijote", "Segunda voz", edition="2ª")
    assert first_id != second_id
    uuid.UUID(first_id)
    uuid.UUID(second_id)

    records = {book["id"]: book for book in inbox.books()}
    first = records[first_id]
    assert first["edition"] == "1ª"
    assert first["isbn"] == "9780306406157"
    assert first["original_title"] == "Vida de don Quijote"
    assert first["tags"] == []
    snapshot = dict(first)

    inbox.update_book(
        second_id,
        "Vida de don Quijote (revisada)",
        "Segunda voz",
        edition="2ª revisada",
        isbn="0-8044-2957-x",
        tags=" Lectura, ensayo, lectura, , ENSAYO, México ",
    )
    records = {book["id"]: book for book in inbox.books()}
    assert records[first_id] == snapshot
    edited = records[second_id]
    assert edited["title"] == "Vida de don Quijote (revisada)"
    assert edited["original_title"] == "Vida de don Quijote"
    assert edited["author"] == "Segunda voz"
    assert edited["edition"] == "2ª revisada"
    assert edited["isbn"] == "080442957X"
    assert edited["tags"] == ["Lectura", "ensayo", "México"]


INVALID_METADATA = [
    pytest.param("title", "Título\ncon salto", id="title-newline"),
    pytest.param("title", "Título\r\ncon retorno", id="title-crlf"),
    pytest.param("author", "Ana\nGarcía", id="author-newline"),
    pytest.param("edition", "1ª\nedición", id="edition-newline"),
    pytest.param("tags", "Lectura\nEnsayo", id="tags-newline"),
    pytest.param("isbn", "9780306406158", id="isbn-bad-check-digit"),
    pytest.param("isbn", "ABCDEFGHI", id="isbn-not-digits"),
    pytest.param("tags", ", ".join(f"t{i}" for i in range(21)), id="too-many-tags"),
    pytest.param("tags", "x" * 49, id="tag-over-48"),
    pytest.param("tags", "a" + " " * 1000, id="tag-text-over-1000"),
    pytest.param("title", "x" * 181, id="title-over-180"),
    pytest.param("author", "x" * 181, id="author-over-180"),
    pytest.param("edition", "x" * 181, id="edition-over-180"),
    pytest.param("title", "", id="title-empty"),
]


@pytest.mark.parametrize(("field", "value"), INVALID_METADATA)
def test_add_book_rejects_invalid_metadata(tmp_path, field, value):
    inbox = Inbox(tmp_path)
    with pytest.raises(ValueError):
        if field == "title":
            inbox.add_book(value)
        else:
            inbox.add_book("Título válido", **{field: value})
    assert not inbox.books()


@pytest.mark.parametrize(("field", "value"), INVALID_METADATA)
def test_update_book_rejects_invalid_metadata(tmp_path, field, value):
    inbox = Inbox(tmp_path)
    book_id = inbox.add_book("Título válido")
    before = inbox.books()
    changes = {field: value}
    if field != "title":
        changes["title"] = "Título válido"
    with pytest.raises(ValueError):
        inbox.update_book(book_id, **changes)
    assert inbox.books() == before


def test_update_book_unknown_id_raises_keyerror(tmp_path):
    inbox = Inbox(tmp_path)
    with pytest.raises(KeyError):
        inbox.update_book(uuid.uuid4().hex, "Título válido", "Autora")


def test_migration_preserves_existing_originals_and_approved_reviews(tmp_path):
    inbox = Inbox(tmp_path, settle_seconds=0, processor=_plain_processor)
    book_id = inbox.add_book("Taller anterior", language="eng")
    inbox.select_book(book_id)
    inbox.receive_upload(_photo_named("pagina.png"), "pagina.png", book_id)
    job = _process(inbox, 1)["pagina.png"]
    original = inbox.read_original(job)
    review = Review(inbox)
    decisions = {
        region["id"]: {"state": "approved", "text": "Cita sintética.", "comment": "Nota de prueba."}
        for region in job["result"]["regions"]
    }
    review.save(job["id"], 0, 12, decisions)
    approved = review.get(job["id"])

    # Devuelve la bandeja al esquema previo conservando una cola y una revisión pobladas.
    with closing(sqlite3.connect(tmp_path / "inbox.sqlite3")) as db, db:
        for column in ("edition", "isbn", "tags", "original_title"):
            db.execute(f"ALTER TABLE books DROP COLUMN {column}")
        db.execute("PRAGMA user_version = 2")

    migrated = Inbox(tmp_path)
    migrated.update_book(book_id, "Taller revisado", edition="2.ª")
    reopened = Inbox(tmp_path)
    book, = reopened.books()
    assert (book["title"], book["original_title"]) == ("Taller revisado", "Taller anterior")
    assert reopened.active_book() == book_id
    assert reopened.get_job(job["id"]) == job
    assert reopened.read_original(job) == original
    assert Review(reopened).get(job["id"]) == approved
