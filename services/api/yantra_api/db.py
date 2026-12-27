"""Connections, migrations and retention."""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import CursorResult, Engine, create_engine, delete, event, select, text
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker
from yantrastack.errors import YantraError

from .models import (
    AuditLog,
    Base,
    Configuration,
    FleetCommand,
    SensorReading,
    SystemEvent,
    Task,
    Telemetry,
    now,
)

# How many days each kind of record is kept, unless an administrator chooses otherwise. Audit records are kept longest.
RETENTION_DAYS: dict[type[Base], int] = {SensorReading: 14, Telemetry: 14, SystemEvent: 90, Task: 365, AuditLog: 730}
KINDS: dict[str, type[Base]] = {"readings": SensorReading, "telemetry": Telemetry, "events": SystemEvent, "tasks": Task, "audit": AuditLog}


def default_url(home: Path) -> str:
    return os.environ.get("YANTRA_DATABASE_URL") or f"sqlite:///{home / 'central.db'}"


class DatabaseError(YantraError):
    """The chosen database cannot be used here."""


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        sqlite = url.startswith("sqlite")
        options: dict[str, Any] = {"connect_args": {"timeout": 10}} if sqlite else {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 5, "connect_args": {"connect_timeout": 5}}
        try:
            self.engine: Engine = create_engine(url, **options)
        except ModuleNotFoundError as exc:
            raise DatabaseError("DATABASE_UNAVAILABLE", f"This installation cannot use that database, because the Python package {exc.name} is missing. In a source checkout: uv pip install -e '.[postgres]'") from None
        except ArgumentError:  # its text may repeat the address, and with it the password
            raise DatabaseError("DATABASE_UNAVAILABLE", "YANTRA_DATABASE_URL is not the address of a database. It looks like postgresql+psycopg://user:password@host/name") from None
        if sqlite:
            event.listen(self.engine, "connect", _sqlite_settings)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """One transaction: committed at the end, rolled back on an error."""
        with self._sessions.begin() as s:
            yield s

    def config(self) -> Config:
        c = Config()
        c.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        c.attributes["engine"] = self.engine
        return c

    def upgrade(self, revision: str = "head") -> None:
        command.upgrade(self.config(), revision)
        if self.url.startswith("sqlite:///"):
            Path(self.url.removeprefix("sqlite:///")).chmod(0o600)

    def downgrade(self, revision: str) -> None:
        command.downgrade(self.config(), revision)

    def revision(self) -> str | None:
        with self.engine.connect() as c:
            return MigrationContext.configure(c).get_current_revision()

    def healthy(self) -> bool:
        try:
            with self.engine.connect() as c:
                c.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def close(self) -> None:
        self.engine.dispose()


def _sqlite_settings(connection: Any, _: Any) -> None:
    cursor = connection.cursor()
    for setting in ("foreign_keys=ON", "journal_mode=WAL", "synchronous=NORMAL", "busy_timeout=10000"):
        cursor.execute(f"PRAGMA {setting}")
    cursor.close()


def retention(s: Session) -> dict[str, int]:
    chosen = s.scalar(select(Configuration.value).where(Configuration.scope == "service", Configuration.key == "retention")) or {}
    return {kind: int(chosen.get(kind, RETENTION_DAYS[model])) for kind, model in KINDS.items()}


def apply_retention(s: Session, days: dict[type[Base], int] | None = None, at: dt.datetime | None = None) -> dict[str, int]:
    """Delete records past their age. Unfinished tasks are always kept."""
    removed = {}
    chosen = {KINDS[kind]: n for kind, n in retention(s).items()} if days is None else days
    if SystemEvent in chosen:
        s.execute(delete(FleetCommand).where(FleetCommand.created_at < (at or now()) - dt.timedelta(days=chosen[SystemEvent])))
    for model, keep in chosen.items():
        limit = (at or now()) - dt.timedelta(days=keep)
        column: Any = model.created_at if model is Task else model.at  # type: ignore[attr-defined]
        statement = delete(model).where(column < limit)
        if model is Task:
            statement = statement.where(Task.finished_at.is_not(None))
        done: CursorResult[Any] = s.execute(statement)  # type: ignore[assignment]
        removed[model.__tablename__] = done.rowcount
    return removed


def page(s: Session, statement: Any, key: Any, before: int | None, limit: int) -> tuple[list[Any], int | None]:
    """Newest first, continuing below ``before``. Returns the rows and the position of the next page."""
    limit = max(1, min(limit, 500))
    if before is not None:
        statement = statement.where(key < before)
    rows = list(s.scalars(statement.order_by(key.desc()).limit(limit + 1)))
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, getattr(rows[-1], key.key) if more else None


def exists(s: Session, statement: Any) -> bool:
    return bool(s.scalar(select(statement.exists())))
