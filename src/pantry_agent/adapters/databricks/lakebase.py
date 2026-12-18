"""Operational storage in Lakebase, which is Postgres.

Holds what must survive a restart and be shared by every server: saved pantries,
profiles, conversation checkpoints and used order confirmations. Nothing here is
Databricks-specific SQL, so any Postgres works.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.quantities import Quantity
from pantry_agent.core.ports import UserProfile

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

CREATE TABLE IF NOT EXISTS {SCHEMA}.customer_profile (
    customer_ref text PRIMARY KEY,
    profile      jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS {SCHEMA}.used_confirmation (
    token_hash text PRIMARY KEY,
    used_at    timestamptz NOT NULL DEFAULT now()
);
"""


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
                    " system, source, confidence) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        customer_ref,
                        item.ingredient_id,
                        q.amount if q else None,
                        q.unit.value if q else None,
                        q.system.value if q else None,
                        item.source.value,
                        item.confidence,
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
