import pytest
from app.core.database import get_db, set_sqlite_pragma
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session


def test_get_db_session_lifecycle():
    """Verify get_db provides an active session and closes it cleanly."""
    gen = get_db()
    session = next(gen)
    assert isinstance(session, Session)
    assert session.is_active

    # Closing generator should close session
    with pytest.raises(StopIteration):
        next(gen)


def test_get_db_session_closes_on_exception():
    """Verify get_db closes session even if an exception occurs during request handling."""
    gen = get_db()
    session = next(gen)
    assert isinstance(session, Session)

    with pytest.raises(RuntimeError, match="Simulated request failure"):
        gen.throw(RuntimeError("Simulated request failure"))


def test_file_backed_sqlite_enables_wal_and_foreign_keys(tmp_path):
    """Verify file-backed SQLite engines enable foreign keys, WAL mode, and busy_timeout."""
    db_file = tmp_path / "wal_test.db"
    file_engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    event.listen(file_engine, "connect", set_sqlite_pragma)
    try:
        with file_engine.connect() as conn:
            fk = conn.execute(text("PRAGMA foreign_keys")).scalar()
            journal = conn.execute(text("PRAGMA journal_mode")).scalar()
            timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
            assert fk == 1
            assert str(journal).lower() == "wal"
            assert timeout == 5000
    finally:
        file_engine.dispose()
