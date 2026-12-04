"""Tests for MessageWAL — zero message loss on bridge restart."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from shared import MessageWAL


@pytest.fixture
def wal_path(tmp_path: Path) -> Path:
    return tmp_path / "pending_updates.jsonl"


def _make_update(uid: int, text: str = "hello") -> dict:
    return {"update_id": uid, "message": {"text": text, "chat": {"id": 123}}}


class TestMessageWAL:
    def test_write_and_pending(self, wal_path: Path) -> None:
        wal = MessageWAL(wal_path)
        u1 = _make_update(100, "first")
        u2 = _make_update(101, "second")
        wal.write(u1)
        wal.write(u2)
        pending = wal.pending()
        assert len(pending) == 2
        assert pending[0]["update_id"] == 100
        assert pending[1]["update_id"] == 101

    def test_ack_removes(self, wal_path: Path) -> None:

        wal = MessageWAL(wal_path)
        wal.write(_make_update(100))
        wal.write(_make_update(101))
        wal.ack(100)
        pending = wal.pending()
        assert len(pending) == 1
        assert pending[0]["update_id"] == 101

    def test_persistence_across_restart(self, wal_path: Path) -> None:

        wal1 = MessageWAL(wal_path)
        wal1.write(_make_update(200, "survive"))
        wal1.write(_make_update(201, "also survive"))
        wal1.ack(200)
        # Simulate restart — new instance reads from disk
        wal2 = MessageWAL(wal_path)
        pending = wal2.pending()
        assert len(pending) == 1
        assert pending[0]["update_id"] == 201
        assert pending[0]["message"]["text"] == "also survive"

    def test_ack_all_clears_file(self, wal_path: Path) -> None:

        wal = MessageWAL(wal_path)
        wal.write(_make_update(300))
        wal.ack(300)
        assert wal.pending() == []
        # File exists but empty
        wal2 = MessageWAL(wal_path)
        assert wal2.pending() == []

    def test_no_file_on_fresh_start(self, wal_path: Path) -> None:

        wal = MessageWAL(wal_path)
        assert wal.pending() == []

    def test_skip_update_without_id(self, wal_path: Path) -> None:

        wal = MessageWAL(wal_path)
        wal.write({"message": {"text": "no id"}})
        assert wal.pending() == []

    def test_idempotent_ack(self, wal_path: Path) -> None:

        wal = MessageWAL(wal_path)
        wal.write(_make_update(400))
        wal.ack(400)
        wal.ack(400)  # no crash
        assert wal.pending() == []

    def test_ordered_by_update_id(self, wal_path: Path) -> None:

        wal = MessageWAL(wal_path)
        wal.write(_make_update(503))
        wal.write(_make_update(501))
        wal.write(_make_update(502))
        pending = wal.pending()
        assert [u["update_id"] for u in pending] == [501, 502, 503]

    def test_corrupt_file_recovers(self, wal_path: Path) -> None:

        wal_path.write_text(
            '{"update_id": 600, "message": {"text": "ok"}}\ngarbage\n{"update_id": 601, "message": {"text": "also ok"}}\n'
        )
        wal = MessageWAL(wal_path)
        pending = wal.pending()
        assert len(pending) == 2
        assert pending[0]["update_id"] == 600
        assert pending[1]["update_id"] == 601


class TestMessageWALIntegration:
    """Test WAL integration with bridge message handling."""

    def test_poll_on_update_writes_wal(self, wal_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Simulate poll on_update writing to WAL before pool submission."""

        wal = MessageWAL(wal_path)
        delivered: list[int] = []

        def fake_handle(update: dict) -> None:
            delivered.append(update["update_id"])

        update = _make_update(700, "poll msg")
        # Simulate poll flow: write to WAL, handle, ack
        wal.write(update)
        fake_handle(update)
        wal.ack(700)
        assert delivered == [700]
        assert wal.pending() == []

    def test_crash_before_ack_survives(self, wal_path: Path) -> None:
        """Simulate crash after WAL write but before ack — message survives restart."""

        wal = MessageWAL(wal_path)
        update = _make_update(800, "must survive")
        wal.write(update)
        # "crash" — no ack, process dies
        # New bridge starts, loads WAL
        wal2 = MessageWAL(wal_path)
        pending = wal2.pending()
        assert len(pending) == 1
        assert pending[0]["update_id"] == 800
        assert pending[0]["message"]["text"] == "must survive"

    def test_concurrent_writes(self, wal_path: Path) -> None:
        """Multiple threads writing to WAL concurrently."""

        wal = MessageWAL(wal_path)
        errors: list[Exception] = []

        def writer(start_id: int) -> None:
            try:
                for i in range(10):
                    wal.write(_make_update(start_id + i))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=writer, args=(1000 + i * 100,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors
        pending = wal.pending()
        assert len(pending) == 50
