"""Operational storage in Lakebase, which is Postgres.

Holds what must survive a restart and be shared by every server: saved pantries,
profiles, conversation checkpoints and used order confirmations. Nothing here is
Databricks-specific SQL, so any Postgres works.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from pantry_agent.core.audit import KINDS, AuditEntry
from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.quantities import Quantity
from pantry_agent.core.domain.recipes import Recipe
from pantry_agent.core.events import Event
from pantry_agent.core.ports import UserProfile
from pantry_agent.core.review import Imported, ReviewItem, Status

log = logging.getLogger(__name__)

SCHEMA = "pantry"

_TABLES = f"""
CREATE SCHEMA IF NOT EXISTS {SCHEMA};

CREATE TABLE IF NOT EXISTS {SCHEMA}.pantry_item (
    customer_ref  text NOT NULL,
    ingredient_id text NOT NULL,
    amount        double precision CHECK (amount >= 0),
    unit          text,
    system        text,
    source        text NOT NULL,
    confidence    double precision NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS pantry_item_customer ON {SCHEMA}.pantry_item (customer_ref);

ALTER TABLE {SCHEMA}.pantry_item ADD COLUMN IF NOT EXISTS added_on date;

CREATE TABLE IF NOT EXISTS {SCHEMA}.event (
    at           timestamptz NOT NULL DEFAULT now(),
    customer_ref text NOT NULL,
    name         text NOT NULL,
    data         jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS event_name_at ON {SCHEMA}.event (name, at);
CREATE INDEX IF NOT EXISTS event_customer ON {SCHEMA}.event (customer_ref);

CREATE TABLE IF NOT EXISTS {SCHEMA}.audit_entry (
    at           timestamptz NOT NULL DEFAULT now(),
    customer_ref text NOT NULL,
    kind         text NOT NULL,
    data         jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_entry_customer ON {SCHEMA}.audit_entry (customer_ref, at);
CREATE INDEX IF NOT EXISTS audit_entry_kind_at ON {SCHEMA}.audit_entry (kind, at);

CREATE TABLE IF NOT EXISTS {SCHEMA}.customer_profile (
    customer_ref text PRIMARY KEY,
    profile      jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.used_confirmation (
    token_hash text PRIMARY KEY,
    used_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.conversation (
    thread_id    text PRIMARY KEY,
    customer_ref text NOT NULL
);
CREATE INDEX IF NOT EXISTS conversation_customer ON {SCHEMA}.conversation (customer_ref);

CREATE TABLE IF NOT EXISTS {SCHEMA}.turn_lock (
    thread_id  text PRIMARY KEY,
    holder     text NOT NULL,
    expires_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.recipe_review (
    key          text PRIMARY KEY,
    recipe       jsonb NOT NULL,
    takes_sides  boolean NOT NULL,
    status       text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'approved', 'rejected')),
    times_asked  integer NOT NULL DEFAULT 1,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz
);
ALTER TABLE {SCHEMA}.recipe_review ADD COLUMN IF NOT EXISTS imported jsonb;
"""

# A turn renews its lock while it runs, so a crashed server frees the conversation soon.
LOCK_SECONDS = 30
RENEW_SECONDS = 10


def make_pool(
    conninfo: str,
    password: Callable[[], str] | None = None,
    *,
    max_size: int = 10,
) -> ConnectionPool:
    """`password` is called for every new connection, because Lakebase tokens expire."""

    class TokenConnection(psycopg.Connection):
        @classmethod
        def connect(cls, conninfo: str = "", **kwargs):
            if password:
                kwargs["password"] = password()
            return super().connect(conninfo, **kwargs)

    return ConnectionPool(
        conninfo,
        connection_class=TokenConnection,
        # autocommit and dict rows are what the LangGraph checkpointer expects.
        kwargs={
            "autocommit": True,
            "row_factory": dict_row,
            "options": f"-c search_path={SCHEMA}",
        },
        min_size=1,
        max_size=max_size,
        max_lifetime=45 * 60,  # recycle before the 60-minute token runs out
        open=True,
    )


def setup(pool: ConnectionPool) -> None:
    """Create tables. Run once at deployment; safe to repeat."""
    with pool.connection() as conn:
        conn.execute(_TABLES)
    PostgresSaver(pool).setup()


def checkpointer(pool: ConnectionPool) -> PostgresSaver:
    """Where paused conversations are kept."""
    return PostgresSaver(pool)


class LakebasePantry:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def get(self, customer_ref: str) -> list[PantryItem]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM pantry_item WHERE customer_ref = %s ORDER BY ingredient_id",
                (customer_ref,),
            ).fetchall()
        return [
            PantryItem(
                ingredient_id=r["ingredient_id"],
                quantity=None
                if r["amount"] is None
                else Quantity(amount=r["amount"], unit=r["unit"], system=r["system"]),
                source=r["source"],
                confidence=r["confidence"],
                added_on=r["added_on"],
            )
            for r in rows
        ]

    def save(self, customer_ref: str, items: Sequence[PantryItem]) -> None:
        """Replace the customer's pantry, all or nothing."""
        with self._pool.connection() as conn, conn.transaction():
            conn.execute("DELETE FROM pantry_item WHERE customer_ref = %s", (customer_ref,))
            for item in items:
                q = item.quantity
                conn.execute(
                    "INSERT INTO pantry_item (customer_ref, ingredient_id, amount, unit,"
                    " system, source, confidence, added_on)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        customer_ref,
                        item.ingredient_id,
                        q.amount if q else None,
                        q.unit.value if q else None,
                        q.system.value if q else None,
                        item.source.value,
                        item.confidence,
                        item.added_on,
                    ),
                )


class LakebaseProfiles:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def get(self, customer_ref: str) -> UserProfile:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT profile FROM customer_profile WHERE customer_ref = %s", (customer_ref,)
            ).fetchone()
        # A broken row raises: better to fail than to forget someone's allergies.
        return UserProfile.model_validate(row["profile"]) if row else UserProfile()

    def save(self, customer_ref: str, profile: UserProfile) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO customer_profile VALUES (%s, %s)"
                " ON CONFLICT (customer_ref) DO UPDATE SET profile = excluded.profile",
                (customer_ref, Jsonb(profile.model_dump(mode="json"))),
            )

    def delete(self, customer_ref: str) -> None:
        with self._pool.connection() as conn:
            conn.execute("DELETE FROM customer_profile WHERE customer_ref = %s", (customer_ref,))


class LakebaseConversations:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def record(self, customer_ref: str, thread_id: str) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO conversation VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (thread_id, customer_ref),
            )

    def threads(self, customer_ref: str) -> list[str]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT thread_id FROM conversation WHERE customer_ref = %s", (customer_ref,)
            ).fetchall()
        return [r["thread_id"] for r in rows]

    def forget(self, thread_id: str) -> None:
        with self._pool.connection() as conn:
            conn.execute("DELETE FROM conversation WHERE thread_id = %s", (thread_id,))


class LakebaseUsedTokens:
    """Makes "a confirmation works once" true across all servers."""

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def claim(self, token_hash: str) -> bool:
        with self._pool.connection() as conn:
            row = conn.execute(
                "INSERT INTO used_confirmation (token_hash) VALUES (%s)"
                " ON CONFLICT DO NOTHING RETURNING token_hash",
                (token_hash,),
            ).fetchone()
        return row is not None


class LakebaseTurnLock:
    """One turn at a time per conversation, across all servers.

    A row with an expiry rather than a database lock, so no connection is held
    while the agent works and a crashed server can't block a conversation.
    """

    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    @contextmanager
    def hold(self, thread_id: str) -> Iterator[bool]:
        holder = uuid.uuid4().hex
        with self._pool.connection() as conn:
            row = conn.execute(
                "INSERT INTO turn_lock VALUES (%s, %s, now() + make_interval(secs => %s))"
                " ON CONFLICT (thread_id) DO UPDATE"
                " SET holder = excluded.holder, expires_at = excluded.expires_at"
                " WHERE turn_lock.expires_at < now() RETURNING holder",
                (thread_id, holder, LOCK_SECONDS),
            ).fetchone()
        done = threading.Event()
        if row is not None:
            threading.Thread(
                target=self._renew, args=(thread_id, holder, done), daemon=True
            ).start()
        try:
            yield row is not None
        finally:
            done.set()
            if row is not None:
                with self._pool.connection() as conn:
                    conn.execute(
                        "DELETE FROM turn_lock WHERE thread_id = %s AND holder = %s",
                        (thread_id, holder),
                    )

    def _renew(self, thread_id: str, holder: str, done: threading.Event) -> None:
        while not done.wait(RENEW_SECONDS):
            try:
                with self._pool.connection() as conn:
                    conn.execute(
                        "UPDATE turn_lock SET expires_at = now() + make_interval(secs => %s)"
                        " WHERE thread_id = %s AND holder = %s",
                        (LOCK_SECONDS, thread_id, holder),
                    )
            except Exception:
                log.exception("Could not renew a turn lock")


class LakebaseEventLog:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def record(self, customer_ref: str, name: str, data: dict) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                f"INSERT INTO {SCHEMA}.event (customer_ref, name, data) VALUES (%s, %s, %s)",
                (customer_ref, name, Jsonb(data)),
            )

    def events(self, name: str | None = None, since: datetime | None = None) -> list[Event]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT at, customer_ref, name, data FROM {SCHEMA}.event"
                " WHERE (%(name)s::text IS NULL OR name = %(name)s)"
                " AND (%(since)s::timestamptz IS NULL OR at >= %(since)s) ORDER BY at",
                {"name": name, "since": since},
            ).fetchall()
        return [Event.model_validate(row) for row in rows]

    def forget(self, customer_ref: str) -> None:
        with self._pool.connection() as conn:
            conn.execute(f"DELETE FROM {SCHEMA}.event WHERE customer_ref = %s", (customer_ref,))


class LakebaseAuditLog:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def record(self, customer_ref: str, kind: str, data: dict) -> None:
        if kind not in KINDS:
            raise ValueError(f"unknown audit entry: {kind}")
        with self._pool.connection() as conn:
            conn.execute(
                f"INSERT INTO {SCHEMA}.audit_entry (customer_ref, kind, data) VALUES (%s, %s, %s)",
                (customer_ref, kind, Jsonb(data)),
            )

    def entries(
        self,
        customer_ref: str | None = None,
        kind: str | None = None,
        since: datetime | None = None,
    ) -> list[AuditEntry]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT at, customer_ref, kind, data FROM {SCHEMA}.audit_entry"
                " WHERE (%(who)s::text IS NULL OR customer_ref = %(who)s)"
                " AND (%(kind)s::text IS NULL OR kind = %(kind)s)"
                " AND (%(since)s::timestamptz IS NULL OR at >= %(since)s)"
                " AND at >= now() - interval '1 year' ORDER BY at",
                {"who": customer_ref, "kind": kind, "since": since},
            ).fetchall()
        return [AuditEntry.model_validate(row) for row in rows]

    def unlink(self, customer_ref: str) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                f"UPDATE {SCHEMA}.audit_entry SET customer_ref = %s WHERE customer_ref = %s",
                (f"erased:{uuid.uuid4().hex}", customer_ref),
            )

    def purge(self) -> int:
        with self._pool.connection() as conn:
            cursor = conn.execute(
                f"DELETE FROM {SCHEMA}.audit_entry WHERE at < now() - interval '1 year'"
            )
            return cursor.rowcount


class LakebaseReviewQueue:
    def __init__(self, pool: ConnectionPool) -> None:
        self._pool = pool

    def submit(
        self, key: str, recipe: Recipe, takes_sides: bool, imported: Imported | None = None
    ) -> Status:
        with self._pool.connection() as conn:
            row = conn.execute(
                f"INSERT INTO {SCHEMA}.recipe_review (key, recipe, takes_sides, imported)"
                " VALUES (%s, %s, %s, %s) ON CONFLICT (key)"
                " DO UPDATE SET times_asked = recipe_review.times_asked + 1"
                " RETURNING status",
                (
                    key,
                    Jsonb(recipe.model_dump(mode="json")),
                    takes_sides,
                    Jsonb(imported.model_dump(mode="json")) if imported else None,
                ),
            ).fetchone()
        return Status(row["status"])

    def items(self, status: Status) -> list[ReviewItem]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                f"SELECT key, recipe, takes_sides, status, times_asked, imported"
                f" FROM {SCHEMA}.recipe_review"
                " WHERE status = %s ORDER BY times_asked DESC, submitted_at",
                (status.value,),
            ).fetchall()
        return [ReviewItem.model_validate(row) for row in rows]

    def decide(self, key: str, status: Status) -> bool:
        with self._pool.connection() as conn:
            done = conn.execute(
                f"UPDATE {SCHEMA}.recipe_review SET status = %s, decided_at = now() WHERE key = %s",
                (status.value, key),
            )
        return done.rowcount == 1


def purge(pool: ConnectionPool, days: int) -> int:
    """Delete conversations untouched for `days`; returns how many.

    Saved pantries and profiles are the customer's own data and stay.
    """
    if days < 1:
        raise ValueError("keep conversations for at least a day")
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT thread_id FROM checkpoints GROUP BY thread_id"
            " HAVING max((checkpoint->>'ts')::timestamptz) < now() - make_interval(days => %s)",
            (days,),
        ).fetchall()
    saver, lock, deleted = PostgresSaver(pool), LakebaseTurnLock(pool), 0
    for row in rows:
        with lock.hold(row["thread_id"]) as free:
            if free:  # in use right now: it is no longer old
                saver.delete_thread(row["thread_id"])
                LakebaseConversations(pool).forget(row["thread_id"])
                deleted += 1
    with pool.connection() as conn:
        # Confirmations expire after minutes, so day-old records guard nothing.
        conn.execute("DELETE FROM used_confirmation WHERE used_at < now() - interval '1 day'")
        conn.execute("DELETE FROM turn_lock WHERE expires_at < now()")
        conn.execute("DELETE FROM event WHERE at < now() - interval '1 year'")
        conn.execute("DELETE FROM audit_entry WHERE at < now() - interval '1 year'")
    return deleted


def start_purging(pool: ConnectionPool, days: int, every_seconds: float = 24 * 3600) -> None:
    """Purge now and then daily, in the background. Safe with several servers."""
    if days < 1:
        raise ValueError("keep conversations for at least a day")

    def run() -> None:
        while True:
            try:
                log.info("Deleted %d old conversations", purge(pool, days))
            except Exception:
                log.exception("Could not delete old conversations")
            time.sleep(every_seconds)

    threading.Thread(target=run, name="purge", daemon=True).start()
