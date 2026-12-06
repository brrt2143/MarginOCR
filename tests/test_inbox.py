import hashlib
import io
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from marginocr.contract import PageResult
from marginocr.inbox import Inbox


def photo(fmt: str = "PNG", width: int = 64) -> bytes:
    stream = io.BytesIO()
    with Image.new("RGB", (width, 48), (150, 200, 240)) as image:
        image.save(stream, format=fmt)
    return stream.getvalue()


def recognize(path, *, lang, page_number=None):
    with Image.open(path) as image:
        return PageResult(str(path), page_number, *image.size)


@pytest.fixture
def make_inbox(tmp_path):
    def create(**kwargs):
        options = {"settle_seconds": 0, "processor": recognize, **kwargs}
        return Inbox(tmp_path / "state", **options)

    return create


def scan(inbox):
    inbox.scan()
    inbox.scan()


def test_receive_individual(make_inbox):
    inbox = make_inbox()
    payload = photo()
    received = inbox.directory / "page.png"
    received.write_bytes(payload)
    scan(inbox)

    job, = inbox.jobs()
    assert (job["name"], job["book_id"], job["status"]) == (received.name, None, "queued")
    assert job["sha256"] == hashlib.sha256(payload).hexdigest()
    assert Path(job["original_path"]).read_bytes() == received.read_bytes() == payload
    assert job["result"] is None
    assert job["attempts"] == 0


def test_receive_and_process_multiple(make_inbox):
    languages = []

    def process(path, *, lang, page_number=None):
        languages.append(lang)
        return recognize(path, lang=lang, page_number=page_number)

    inbox = make_inbox(processor=process)
    book = inbox.add_book("The book", language="eng")
    (inbox.directory / book / "first.jpg").write_bytes(photo("JPEG", 72))
    (inbox.directory / book / "second.png").write_bytes(photo("PNG", 80))
    scan(inbox)

    assert inbox.process_next() and inbox.process_next()
    assert not inbox.process_next()
    assert languages == ["eng", "eng"]
    jobs = {job["name"]: job for job in inbox.jobs()}
    assert {name: job["result"]["width"] for name, job in jobs.items()} == {
        "first.jpg": 72,
        "second.png": 80,
    }
    assert all(job["status"] == "review" and job["attempts"] == 1 for job in jobs.values())


@pytest.mark.parametrize(("fmt", "ext"), [("JPEG", "jpg"), ("PNG", "png")])
def test_paused_transfer_and_temporary_files(make_inbox, fmt, ext):
    inbox = make_inbox()
    payload = photo(fmt)
    incoming = inbox.directory / f"page.{ext}"
    incoming.write_bytes(payload[:-2])
    for name in (f".hidden.{ext}", f"unfinished.{ext}.part", f"unfinished.{ext}.tmp"):
        (inbox.directory / name).write_bytes(payload)
    scan(inbox)

    assert inbox.jobs() == []
    assert [entry["name"] for entry in inbox.rejections()] == [incoming.name]
    with incoming.open("ab") as stream:
        stream.write(payload[-2:])
    scan(inbox)

    job, = inbox.jobs()
    assert job["name"] == incoming.name
    assert Path(job["original_path"]).read_bytes() == payload
    assert inbox.rejections() == []


def test_corrupt_spoofed_oversize_and_symlink(make_inbox, tmp_path):
    inbox = make_inbox(max_bytes=1024)
    (inbox.directory / "bad.png").write_bytes(b"corrupt")
    (inbox.directory / "wrong-extension.jpg").write_bytes(photo())
    (inbox.directory / "too-big.png").write_bytes(b"x" * 1025)
    outside = tmp_path / "external.png"
    outside.write_bytes(photo())
    (inbox.directory / "link.png").symlink_to(outside)
    scan(inbox)

    assert inbox.jobs() == []
    assert {item["name"] for item in make_inbox().rejections()} == {
        "bad.png", "wrong-extension.jpg", "too-big.png",
    }
    assert outside.read_bytes() == photo()


def test_replaced_candidate_waits_for_next_scan(make_inbox, monkeypatch):
    inbox = make_inbox()
    incoming = inbox.directory / "page.png"
    incoming.write_bytes(photo(width=48))
    replacement = inbox.directory / ".complete.png"
    payload = photo(width=80)
    replacement.write_bytes(payload)
    real_open = os.open

    def replace_before_open(path, flags, *args, **kwargs):
        if path == incoming.name and replacement.exists():
            replacement.replace(incoming)
        return real_open(path, flags, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "open", replace_before_open)
        inbox.scan()
        if replacement.exists():
            inbox.scan()
    assert not replacement.exists()
    assert inbox.jobs() == []
    scan(inbox)

    job, = inbox.jobs()
    assert job["sha256"] == hashlib.sha256(payload).hexdigest()


def test_stability_restarts_when_file_changes(make_inbox, monkeypatch):
    inbox = make_inbox(settle_seconds=3)
    incoming = inbox.directory / "page.png"
    clock = iter((0, 2, 3, 5.9, 6))
    monkeypatch.setattr("marginocr.inbox.time", SimpleNamespace(monotonic=lambda: next(clock)))
    payload = photo()
    incoming.write_bytes(payload[:-2])
    inbox.scan()
    inbox.scan()
    assert not inbox.jobs()
    assert not inbox.rejections()
    incoming.write_bytes(payload)
    inbox.scan()
    inbox.scan()
    assert not inbox.jobs()
    inbox.scan()
    assert len(inbox.jobs()) == 1


def test_sha256_duplicate_keeps_first_job_and_book(make_inbox):
    inbox = make_inbox()
    first = inbox.add_book("First")
    second = inbox.add_book("Second")
    payload = photo()
    (inbox.directory / first / "first.png").write_bytes(payload)
    scan(inbox)
    initial, = inbox.jobs()
    other = inbox.directory / second / "copy.png"
    other.write_bytes(payload)
    scan(inbox)

    assert inbox.jobs() == [initial]
    assert initial["book_id"] == first
    assert other.read_bytes() == Path(initial["original_path"]).read_bytes() == payload
    assert len(list(Path(initial["original_path"]).parent.iterdir())) == 1
    conflict, = inbox.rejections()
    assert conflict["reason"] == "duplicate_book"
    assert conflict["name"] == other.name


def test_modified_original_remains_an_ocr_error(make_inbox):
    inbox = make_inbox()
    payload = photo()
    (inbox.directory / "page.png").write_bytes(payload)
    scan(inbox)
    job, = inbox.jobs()
    original = Path(job["original_path"])
    original.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))

    with inbox.worker():
        assert inbox.process_next()
        failed = inbox.get_job(job["id"])
        assert failed["status"] == "error"
        assert "SHA-256" in failed["error"]
        original.write_bytes(payload)
        inbox.retry(job["id"])
        assert inbox.process_next()
    assert inbox.get_job(job["id"])["status"] == "review"


def test_restart_recovers_running_job_with_original(make_inbox):
    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    inbox = make_inbox(processor=interrupted)
    book = inbox.add_book("Book")
    inbox.select_book(book)
    (inbox.directory / book / "page.png").write_bytes(photo())
    with inbox.worker():
        scan(inbox)
        job, = inbox.jobs()
        with pytest.raises(KeyboardInterrupt):
            inbox.process_next()
        assert inbox.get_job(job["id"])["status"] == "running"

    restarted = make_inbox()
    assert restarted.active_book() == book
    with restarted.worker():
        assert restarted.get_job(job["id"])["status"] == "queued"
        assert restarted.process_next()
    recovered = restarted.get_job(job["id"])
    assert recovered["status"] == "review"
    assert recovered["attempts"] == 2
    assert Path(recovered["original_path"]).read_bytes() == photo()


def test_failed_ocr_remains_retryable(make_inbox):
    def failing(*args, **kwargs):
        raise RuntimeError("OCR failed")

    inbox = make_inbox(processor=failing)
    (inbox.directory / "page.png").write_bytes(photo())
    scan(inbox)
    assert inbox.process_next()
    failed, = inbox.jobs()
    assert failed["status"] == "error"
    assert failed["error"]
    assert not inbox.process_next()

    restarted = make_inbox()
    restarted.retry(failed["id"])
    assert restarted.process_next()
    reviewed = restarted.get_job(failed["id"])
    assert reviewed["status"] == "review"
    assert reviewed["attempts"] == 2


def test_active_book_switch_leaves_pending_captures_in_their_destinations(make_inbox):
    inbox = make_inbox()
    earlier = inbox.add_book("Earlier")
    later = inbox.add_book("Later")
    inbox.select_book(earlier)
    (inbox.directory / earlier / "earlier.png").write_bytes(photo(width=72))
    inbox.select_book(later)
    (inbox.directory / later / "later.png").write_bytes(photo(width=80))
    (inbox.directory / "root.png").write_bytes(photo(width=88))
    scan(inbox)

    jobs = {job["name"]: job for job in inbox.jobs()}
    assert {name: job["book_id"] for name, job in jobs.items()} == {
        "earlier.png": earlier,
        "later.png": later,
        "root.png": None,
    }
    inbox.assign(jobs["root.png"]["id"], earlier)
    assert inbox.get_job(jobs["root.png"]["id"])["book_id"] == earlier
    with pytest.raises(ValueError):
        inbox.assign(jobs["earlier.png"]["id"], later)


def test_upload_uses_explicit_book_and_preserves_conflicting_filename(make_inbox):
    inbox = make_inbox()
    selected = inbox.add_book("Selected")
    destination = inbox.add_book("Destination")
    inbox.select_book(selected)
    first = photo(width=72)
    second = photo(width=96)
    inbox.receive_upload(io.BytesIO(first), "page.png", destination)
    inbox.receive_upload(io.BytesIO(second), "page.png", destination)
    assert (inbox.directory / destination / "page.png").read_bytes() == first
    scan(inbox)

    assert {job["book_id"] for job in inbox.jobs()} == {destination}
    assert {Path(job["original_path"]).read_bytes() for job in inbox.jobs()} == {first, second}


def test_upload_rejects_traversal_and_symlinked_book_folder(make_inbox, tmp_path):
    inbox = make_inbox()
    book = inbox.add_book("Book")
    with pytest.raises(ValueError):
        inbox.receive_upload(io.BytesIO(photo()), "../escape.png", book)
    outside = tmp_path / "outside"
    outside.mkdir()
    folder = inbox.directory / book
    folder.rmdir()
    folder.symlink_to(outside, target_is_directory=True)
    with pytest.raises((OSError, ValueError)):
        inbox.receive_upload(io.BytesIO(photo()), "escape.png", book)
    assert list(outside.iterdir()) == []


def test_worker_rejects_second_instance(make_inbox):
    first = make_inbox()
    second = make_inbox()
    with first.worker(), pytest.raises(RuntimeError, match="worker"):
        with second.worker():
            pytest.fail("another worker already holds the lock")
    with second.worker():
        assert second.jobs() == []


def test_android_private_directory_rejects_outside_paths_and_symlinks(tmp_path, monkeypatch):
    import os
    import sys

    from marginocr.inbox import _directory

    private_files = tmp_path / "files"
    private_files.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (private_files / "link").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(sys, "getandroidapilevel", lambda: 35, raising=False)
    monkeypatch.setenv("MARGINOCR_ANDROID_FILES_DIR", str(private_files))

    with _directory(private_files / "inbox", create=True, private=True) as fd:
        assert os.fstat(fd).st_ino == (private_files / "inbox").stat().st_ino
    with pytest.raises(ValueError):
        with _directory(outside):
            pytest.fail("el directorio salió del ancla")
    with pytest.raises(OSError):
        with _directory(private_files / "link"):
            pytest.fail("se siguió un enlace simbólico")
