"""Against a real, throwaway Postgres. Skipped if `initdb` isn't installed."""

import os
import shutil
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date

import pytest

from pantry_agent.adapters.databricks import lakebase
from pantry_agent.adapters.memory import sample_metro
from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.scripted_model import ScriptedModel
from pantry_agent.core import audit
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.orders import Confirmations
from pantry_agent.core.ports import GeoPoint, UserProfile
from pantry_agent.core.review import Status
from pantry_agent.core.session import AgentSession
from tests.core.test_ui_session import App, to_cart

pytestmark = pytest.mark.skipif(not shutil.which("initdb"), reason="Postgres not installed")


@pytest.fixture(scope="module")
def conninfo():
    """Start a private server on a local socket (no network port), stop it afterwards."""
    with tempfile.TemporaryDirectory(prefix="pg") as root:
        data = f"{root}/data"
        env = os.environ | {"LC_ALL": "C"}  # macOS needs a locale set
        run = lambda *args: subprocess.run(args, check=True, capture_output=True, env=env)  # noqa: E731
        run("initdb", "-D", data, "-U", "postgres", "-A", "trust", "-E", "UTF8")
        options = f"-c listen_addresses='' -k {root}"
        run("pg_ctl", "-D", data, "-o", options, "-l", f"{root}/log", "-w", "start")
        try:
            yield f"host={root} user=postgres dbname=postgres"
        finally:
            run("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


@pytest.fixture
def pool(conninfo):
    pool = lakebase.make_pool(conninfo)
    lakebase.setup(pool)
    lakebase.setup(pool)  # safe to repeat
    yield pool
    pool.close()


def someone() -> str:
    return f"cust-{uuid.uuid4().hex}"


def test_pantry_round_trip_and_replace(pool):
    repo, customer = lakebase.LakebasePantry(pool), someone()
    rice = PantryItem(
        ingredient_id="ing:rice",
        quantity=Quantity(amount=2, unit=Unit.CUP),
        source=PantrySource.CHAT,
    )
    onion = PantryItem(ingredient_id="ing:onion", source=PantrySource.LOYALTY, confidence=0.4)
    repo.save(customer, [rice, onion])
    assert repo.get(customer) == [onion, rice]
    repo.save(customer, [rice])
    assert repo.get(customer) == [rice]
    assert repo.get(someone()) == []


def test_profile_round_trip_keeps_allergens(pool):
    repo, customer = lakebase.LakebaseProfiles(pool), someone()
    assert repo.get(customer) == UserProfile()
    profile = UserProfile(avoid={Allergen.PEANUT}, household_size=3)
    repo.save(customer, profile)
    assert repo.get(customer) == profile


def test_a_token_can_be_claimed_once_even_concurrently(pool):
    tokens, token = lakebase.LakebaseUsedTokens(pool), uuid.uuid4().hex
    with ThreadPoolExecutor(8) as workers:
        results = list(workers.map(lambda _: tokens.claim(token), range(8)))
    assert sum(results) == 1


class Server(App):
    """One app server: its own graph and session, sharing only the database."""

    def __init__(self, pool, orders):
        ports = replace(
            sample_ports(),
            pantry=lakebase.LakebasePantry(pool),
            profiles=lakebase.LakebaseProfiles(pool),
        )
        confirmations = Confirmations(b"shared", lakebase.LakebaseUsedTokens(pool))
        deps = Deps(ports, ScriptedModel(), orders, confirmations)
        self.orders = orders
        self.graph = build_graph(deps, lakebase.checkpointer(pool))
        self.session = AgentSession(self.graph)
        self.surfaces = {}
        self.surface = self.turn = None


def test_conversation_continues_on_another_server(conninfo, pool):
    orders = MemoryOrderGateway()  # stands for the external order system
    first = to_cart(Server(pool, orders))  # thread "t", customer "c1"
    confirm = first.message("confirm_order")

    other_pool = lakebase.make_pool(conninfo)
    try:
        second = Server(other_pool, orders)
        with pytest.raises(PermissionError):
            second.press("confirm_order", message=confirm, customer="intruder")
        second.press("confirm_order", message=confirm)
        assert "ORD-0001" in second.turn.text
        second.press("confirm_order", message=confirm)  # pressed twice
        assert "out of date" in second.turn.text
        assert len(orders.orders) == 1
    finally:
        other_pool.close()


def test_stored_location_is_coarse(pool):
    server = Server(pool, MemoryOrderGateway())
    thread, customer = uuid.uuid4().hex, someone()
    exact = GeoPoint(lat=41.880123, lon=-87.640987)
    server.session.send_text(thread, customer, exact, "I have rice")
    state = server.graph.get_state({"configurable": {"thread_id": thread}})
    assert state.values["location"] == {"lat": 41.88, "lon": -87.641}


def test_only_one_server_holds_a_conversation(pool):
    lock, other = lakebase.LakebaseTurnLock(pool), lakebase.LakebaseTurnLock(pool)
    thread = uuid.uuid4().hex
    with lock.hold(thread) as first, other.hold(thread) as second:
        assert first and not second
    with other.hold(thread) as again:
        assert again


def test_a_crashed_servers_lock_expires(pool, monkeypatch):
    thread = uuid.uuid4().hex
    monkeypatch.setattr(lakebase, "LOCK_SECONDS", -1)  # already expired
    abandoned = lakebase.LakebaseTurnLock(pool).hold(thread)
    abandoned.__enter__()
    with lakebase.LakebaseTurnLock(pool).hold(thread) as free:
        assert free


def test_old_conversations_are_deleted_and_recent_ones_kept(pool):
    server = Server(pool, MemoryOrderGateway())
    old, recent, customer = uuid.uuid4().hex, uuid.uuid4().hex, someone()
    home = GeoPoint(lat=41.88, lon=-87.64)
    for thread in (old, recent):
        server.session.send_text(thread, customer, home, "I have rice")
    with pool.connection() as conn:
        conn.execute(
            "UPDATE checkpoints SET checkpoint = jsonb_set(checkpoint, '{ts}',"
            " to_jsonb(now() - interval '40 days')) WHERE thread_id = %s",
            (old,),
        )
    assert lakebase.purge(pool, 30) == 1
    state = lambda t: server.graph.get_state({"configurable": {"thread_id": t}}).values  # noqa: E731
    assert not state(old) and state(recent)
    with pytest.raises(ValueError):
        lakebase.purge(pool, 0)


def test_a_running_turn_keeps_its_lock_past_the_expiry(pool, monkeypatch):
    monkeypatch.setattr(lakebase, "LOCK_SECONDS", 1)
    monkeypatch.setattr(lakebase, "RENEW_SECONDS", 0.2)
    thread = uuid.uuid4().hex
    with lakebase.LakebaseTurnLock(pool).hold(thread):
        time.sleep(1.5)
        with lakebase.LakebaseTurnLock(pool).hold(thread) as free:
            assert not free


def test_conversations_can_be_found_by_customer(pool):
    index, customer = lakebase.LakebaseConversations(pool), someone()
    index.record(customer, "thread-a-" + customer)
    index.record(customer, "thread-a-" + customer)
    assert index.threads(customer) == ["thread-a-" + customer]
    index.forget("thread-a-" + customer)
    assert index.threads(customer) == []


def test_review_queue(pool):
    queue, key = lakebase.LakebaseReviewQueue(pool), uuid.uuid4().hex
    recipe = sample_metro.RECIPES[0]
    assert queue.submit(key, recipe, True) is Status.PENDING
    queue.submit(key, recipe, True)
    (item,) = [i for i in queue.items(Status.PENDING) if i.key == key]
    assert item.times_asked == 2 and item.recipe == recipe and item.takes_sides
    assert queue.decide(key, Status.REJECTED)
    assert queue.submit(key, recipe, True) is Status.REJECTED
    assert not queue.decide("unknown", Status.APPROVED)


def test_events_and_purchase_dates_are_stored(pool):
    log, customer = lakebase.LakebaseEventLog(pool), someone()
    log.record(customer, "recipe_picked", {"recipe": "rcp:x"})
    mine = [e for e in log.events("recipe_picked") if e.customer_ref == customer]
    assert mine[0].data == {"recipe": "rcp:x"}
    log.forget(customer)
    assert not [e for e in log.events() if e.customer_ref == customer]

    repo = lakebase.LakebasePantry(pool)
    item = PantryItem(ingredient_id="ing:rice", source=PantrySource.CHAT, added_on=date(2026, 1, 2))
    repo.save(customer, [item])
    assert repo.get(customer) == [item]


def test_audit_entries_are_stored_unlinked_and_purged(pool):
    log, customer = lakebase.LakebaseAuditLog(pool), someone()
    log.record(customer, audit.OVERRIDE_CONFIRMED, {"recipe": "rcp:x", "allergens": ["milk"]})
    (mine,) = log.entries(customer_ref=customer)
    assert (mine.kind, mine.data) == (
        audit.OVERRIDE_CONFIRMED,
        {"recipe": "rcp:x", "allergens": ["milk"]},
    )
    with pytest.raises(ValueError):
        log.record(customer, "made_up", {})

    log.unlink(customer)
    assert log.entries(customer_ref=customer) == []
    assert [
        e
        for e in log.entries(kind=audit.OVERRIDE_CONFIRMED)
        if e.customer_ref.startswith("erased:")
    ]

    with pool.connection() as conn:  # an entry from over a year ago
        conn.execute(
            "INSERT INTO pantry.audit_entry (at, customer_ref, kind, data)"
            " VALUES (now() - interval '400 days', 'old-one', %s, '{}')",
            (audit.OVERRIDE_DECLINED,),
        )
    assert not log.entries(customer_ref="old-one")  # already out of sight
    assert log.purge() >= 1
