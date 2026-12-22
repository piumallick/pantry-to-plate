"""The conversation, as a LangGraph state machine.

    understand -> confirm_pantry -> suggest -> pick_recipe -> offer_sides
               -> check_items -> plan -> choose_plan -> draft_order -> confirm_order -> END

A meal plan goes suggest -> pick_meals -> check_items, and shops for all of them at once.

A recipe an allergy hides can be offered rewritten with safe swaps (an "adapted" card), or
the customer can choose to ignore the allergy for that one recipe: pick_recipe ->
confirm_override -> offer_sides. That choice lasts for the recipe and the conversation, never
touches the saved allergies, and is written to the audit log before it takes effect.

Nodes that need the user call interrupt(): the graph saves its state and stops.
The next request resumes it with the user's answer.

Two rules to keep when editing:
  * A node with interrupt() runs again from the top when resumed, so nothing
    before the interrupt may have a side effect.
  * State holds only plain JSON values, so any checkpoint store can save it and
    the UI layer can read it directly.

Answers are either a button press ({"recipe_id": ...}) or typed text
({"text": ...}); typed text goes back to `understand`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Any, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from pantry_agent.core import audit as audit_log
from pantry_agent.core import preferences, views
from pantry_agent.core.collection import find_in_collection
from pantry_agent.core.domain.gap import GapStatus
from pantry_agent.core.domain.ingredients import Allergen
from pantry_agent.core.domain.pantry import PantryItem, PantrySource
from pantry_agent.core.domain.quantities import Quantity, Unit, UnknownUnitError
from pantry_agent.core.domain.recipes import Recipe
from pantry_agent.core.domain.substitutions import pantry_substitutes
from pantry_agent.core.explain import explain_options
from pantry_agent.core.model import ModelClient, ModelError, ParsedItem, ParsedMessage
from pantry_agent.core.orders import (
    ConfirmationError,
    Confirmations,
    OrderDraft,
    OrderGateway,
    Slot,
)
from pantry_agent.core.ports import Channel, GeoPoint, Ports
from pantry_agent.core.recipe_writer import dish_key, title_fits, write_recipe
from pantry_agent.core.review import Status
from pantry_agent.core.service import (
    NEAREST_STORES,
    UnsafeRecipeError,
    adaptations,
    allergens_in,
    blocked_by_allergy,
    check_gap,
    plan_shopping,
    safe_sides,
    safe_substitutions,
    search_recipes,
    suggest_recipes,
)

log = logging.getLogger(__name__)

DEFAULT_MEALS = 5
CHANGED = "Your diet or allergy settings no longer allow that recipe. Ask me for ideas again."
# What a new search forgets: a choice about one recipe never carries over to another search.
FORGET_CHOICES: dict = {
    "adapted": {},
    "blocked": [],
    "ignored": {},
    "override_for": "",
    "withheld": {},
    "warning": "",
}
HELP = 'Tell me what you have ("I have rice and garlic") or ask what you can cook.'


class State(TypedDict, total=False):
    # Given by the caller with each message.
    customer_ref: str
    no_ordering: bool  # set when the caller must never place an order
    location: dict[str, float]
    message: str
    # Built up during the conversation.
    parsed_items: list[dict]
    max_time_min: int | None
    craving: str
    dish: str
    meals_wanted: int | None  # set while planning several dinners
    meal_ids: list[str]
    generated: dict | None
    takes_sides: bool
    photo_names: list[str]
    from_photo: bool
    pantry_mode: str  # where the rows to confirm come from: add, saved or history
    craving_missed: bool
    recipes: list[dict]
    recipe_id: str | None
    side_ids: list[str]
    swapped: list[str]
    confirmed: list[str]
    denied: list[str]
    options: list[dict]
    nearby: list[dict]  # the stores considered, for the map
    option_id: str
    draft: dict
    slots: list[dict]
    notice: str
    note: str  # what we just saved about them
    adapted: dict  # recipe id -> {"recipe", "original_id", "swaps"} for allergy-adapted cards
    blocked: list[dict]  # recipes an allergy hides, offered with the override button
    ignored: dict  # recipe id -> allergens the customer chose to ignore for that recipe
    override_for: str  # the recipe whose override is being confirmed
    withheld: dict  # an AI-written dish the allergy rules held back: its title and allergens
    warning: str  # shown on the plan and cart: an allergy was ignored
    for_now: dict  # preferences they asked us not to save
    explanation: str
    reply: str
    # Names of the screens that are redrawn in place while they stay up.
    pantry_screen: str
    cart_screen: str


def _new_screen(key: str) -> dict:
    return {key: uuid4().hex}


@dataclass(frozen=True)
class Deps:
    ports: Ports
    model: ModelClient
    orders: OrderGateway
    confirmations: Confirmations


def build_graph(deps: Deps, checkpointer: Any):
    ports = deps.ports

    def mine(state: State) -> Ports:
        """Ports as this conversation sees them."""
        if not (extra := state.get("for_now")):
            return ports
        return replace(ports, profiles=preferences.ForThisChat(ports.profiles, extra))

    def remember(state: State, parsed: ParsedMessage) -> dict:
        found = preferences.changes(parsed)
        update: dict = {"note": preferences.note(parsed)}
        if not found:
            return update
        customer, for_now = state["customer_ref"], state.get("for_now") or {}
        if found.get("avoid"):
            audit(
                state,
                audit_log.ALLERGIES_CHANGED,
                source="chat",
                added=found["avoid"],
                saved=not parsed.dont_save,
            )
        if parsed.dont_save:
            avoid = sorted({*for_now.get("avoid", []), *found.get("avoid", [])})
            update["for_now"] = for_now | found | ({"avoid": avoid} if avoid else {})
        else:
            profile = preferences.apply(ports.profiles.get(customer), found)
            ports.profiles.save(customer, profile)
            # What they've now saved replaces an earlier "just for today".
            update["for_now"] = {k: v for k, v in for_now.items() if k not in found}
        return update

    def names() -> dict[str, str]:
        """Every name and synonym -> ingredient id."""
        return {
            name.lower(): i.id
            for i in ports.catalog.ontology().values()
            for name in (i.name, *i.synonyms)
        }

    def audit(state: State, kind: str, *, required: bool = False, **data: Any) -> None:
        """Write to the audit log. With required=True a failure is raised, so the choice
        it records does not go ahead without a record."""
        try:
            if ports.audit is None:
                raise RuntimeError("no audit log is set up")
            ports.audit.record(state["customer_ref"], kind, data)
        except Exception:
            if required:
                raise
            log.exception("could not write audit entry %s", kind)

    def track(state: State, event: str, **data: Any) -> None:
        """Call only after a node's interrupt(), or a resumed node records twice."""
        if ports.events is None:
            return
        try:
            ports.events.record(state["customer_ref"], event, data)
        except Exception:  # counting must never break someone's dinner
            log.exception("could not record %s", event)

    def typed(answer: Any) -> Command | None:
        """If the user typed something instead of pressing a button, go re-read it."""
        if isinstance(answer, dict) and "photo_names" in answer:
            seen = {"message": "", "photo_names": answer["photo_names"]}
            return Command(goto="understand", update=seen)
        if isinstance(answer, dict) and "text" in answer:
            return Command(goto="understand", update={"message": str(answer["text"])})
        return None

    def understand(state: State) -> Command:
        if seen := state.get("photo_names"):
            known, rows = names(), {}
            for name in seen:  # one row per ingredient, however often it was named
                rows.setdefault(known.get(name.lower(), name), {"name": name})
            update = {
                "parsed_items": list(rows.values()),
                "photo_names": [],
                "pantry_mode": "add",
                "from_photo": True,
                "reply": "",
            }
            return Command(goto="confirm_pantry", update=update | _new_screen("pantry_screen"))
        try:
            parsed = deps.model.parse_message(state["message"], list(names()))
        except ModelError:
            busy = "I'm having trouble understanding messages right now. Please try again."
            return Command(goto=END, update={"reply": busy})
        update: dict = remember(state, parsed) | {
            "max_time_min": parsed.max_time_min,
            "craving": parsed.craving,
            "dish": parsed.dish,
            "from_photo": False,
            "pantry_mode": "add",
            "reply": "",
        }
        if parsed.intent == "pantry" and parsed.items:
            update["parsed_items"] = [i.model_dump() for i in parsed.items]
            return Command(goto="confirm_pantry", update=update | _new_screen("pantry_screen"))
        if parsed.intent in ("saved", "history"):
            if not rows_on_file(parsed.intent, state["customer_ref"]):
                empty = {
                    "saved": "Your saved pantry is empty. Tell me what you have.",
                    "history": "I found no recent purchases to add.",
                }
                return Command(goto=END, update=update | {"reply": empty[parsed.intent]})
            update["pantry_mode"] = parsed.intent
            return Command(goto="confirm_pantry", update=update | _new_screen("pantry_screen"))
        if parsed.intent in ("recipes", "week"):
            # A new request: forget the earlier choice and answers.
            meals = (parsed.meals or DEFAULT_MEALS) if parsed.intent == "week" else None
            update |= {
                "meals_wanted": meals,
                "meal_ids": [],
                "recipe_id": None,
                "side_ids": [],
                "swapped": [],
                "confirmed": [],
                "denied": [],
            }
            return Command(goto="suggest", update=update)
        if update["note"]:  # they only told us about themselves
            again = "Ask me what to cook and I'll apply it."
            return Command(goto=END, update=update | {"reply": again})
        return Command(goto=END, update={"reply": HELP})

    def rows_on_file(mode: str, customer: str) -> list[dict]:
        """Rows for the saved list, or for things bought lately."""
        ontology = ports.catalog.ontology()
        if mode == "saved":
            return [
                views.pantry_row(
                    i.ingredient_id,
                    ontology[i.ingredient_id].name,
                    i.quantity.amount if i.quantity else None,
                    i.quantity.unit if i.quantity else None,
                )
                for i in ports.pantry.get(customer)
                if i.ingredient_id in ontology
            ]
        if ports.history is None:
            return []
        rows = {}
        for bought in ports.history.recent(customer):
            if bought.ingredient_id in ontology and bought.ingredient_id not in rows:
                amount = bought.quantity.amount if bought.quantity else None
                unit = bought.quantity.unit if bought.quantity else None
                name = ontology[bought.ingredient_id].name
                row = views.pantry_row(bought.ingredient_id, name, amount, unit)
                when = "today" if bought.days_ago == 0 else f"{bought.days_ago} days ago"
                # Buying it doesn't mean it's still there, so the user has to tick it.
                rows[bought.ingredient_id] = row | {"note": f"bought {when}", "include": False}
        return list(rows.values())

    def typed_rows(parsed_items: list[dict]) -> tuple[list[dict], list[str]]:
        known = names()
        found, unknown = [], []
        for raw in parsed_items:
            item = ParsedItem(**raw)
            ingredient_id = known.get(item.name.lower())
            if ingredient_id is None:
                unknown.append(item.name)  # never guess an ingredient
                continue
            found.append(views.pantry_row(ingredient_id, item.name, item.amount, _unit(item.unit)))
        return found, unknown

    def confirm_pantry(state: State) -> Command:
        mode = state.get("pantry_mode", "add")
        if mode == "add":
            found, unknown = typed_rows(state["parsed_items"])
        else:
            found, unknown = rows_on_file(mode, state["customer_ref"]), []
        answer = interrupt(
            {
                "surface": "PantryConfirm",
                "surface_id": state.get("pantry_screen"),
                "items": found,
                "unknown": unknown,
                "mode": mode,
            }
        )
        if (command := typed(answer)) is not None:
            return command

        try:  # the user may have edited amounts or unticked rows
            source = {"saved": PantrySource.MANUAL, "history": PantrySource.LOYALTY}.get(
                mode, PantrySource.PHOTO if state.get("from_photo") else PantrySource.CHAT
            )
            saved = [_pantry_item(row, source) for row in answer["items"]]
            bought = {}
            if mode == "history" and ports.history:
                for p in reversed(ports.history.recent(state["customer_ref"])):
                    bought[p.ingredient_id] = date.today() - timedelta(days=p.days_ago)
            saved = [
                i.model_copy(update={"added_on": bought.get(i.ingredient_id, date.today())})
                for i in saved
            ]
        except (AttributeError, KeyError, TypeError, ValueError, ValidationError):
            return Command(goto="confirm_pantry")
        ontology = ports.catalog.ontology()
        if any(i.ingredient_id not in ontology for i in saved):
            return Command(goto="confirm_pantry")

        customer = state["customer_ref"]
        before = {i.ingredient_id: i for i in ports.pantry.get(customer)}
        if mode == "saved":
            # The screen showed the whole list: what comes back is the list.
            merged = {}
            for item in saved:
                old = before.get(item.ingredient_id)
                # Untouched rows keep how we learned of them.
                merged[item.ingredient_id] = old if old and old.quantity == item.quantity else item
        else:
            merged = dict(before)
            for item in saved:
                old = before.get(item.ingredient_id)
                # "I have rice" shouldn't erase the amount we already know.
                if old and item.quantity is None:
                    kept = {"quantity": old.quantity, "added_on": old.added_on}
                    item = item.model_copy(update=kept)
                merged[item.ingredient_id] = item
        ports.pantry.save(customer, list(merged.values()))

        # Already cooking something? Re-check it rather than starting over.
        cooking = state.get("recipe_id") or state.get("meal_ids")
        next_node = "check_items" if cooking else "suggest"
        had = {i.ingredient_id for i in saved}
        denied = [d for d in state.get("denied", []) if d not in had]
        return Command(goto=next_node, update={"denied": denied})

    def household(state: State) -> int | None:
        """How many people this customer cooks for, if they have said."""
        return mine(state).profiles.get(state["customer_ref"]).household_size

    def suggest(state: State) -> Command:
        customer, limit = state["customer_ref"], state.get("max_time_min")
        if state.get("meals_wanted"):
            dinners = [r.id for r in ports.recipes.all() if r.dinner]
            matches = suggest_recipes(
                mine(state), customer, max_time_min=limit, only=dinners, limit=8
            )
            if not matches:
                reply = "I don't have dinners that fit."
                return Command(goto=END, update=FORGET_CHOICES | {"reply": reply})
            cards = [
                views.recipe_card(m, ports.catalog.ontology(), cooking_for=household(state))
                for m in matches
            ]
            return Command(goto="pick_meals", update=FORGET_CHOICES | {"recipes": cards})
        found = search_recipes(mine(state), state.get("craving", ""))
        narrow = found  # the recipe ids the search or a named dish limits us to
        matches = suggest_recipes(mine(state), customer, max_time_min=limit, only=found)
        missed = found is not None and not matches
        if missed:  # say so, and show what we do have
            matches = suggest_recipes(mine(state), customer, max_time_min=limit)
        written, takes_sides, withheld, said = None, False, None, {}
        imported = None
        if dish := state.get("dish", ""):
            fitting = [r.id for r in ports.recipes.all() if title_fits(dish, r.title)]
            if fitting:  # we hold it, perhaps under a slightly different name
                narrow = fitting
                if ours := suggest_recipes(mine(state), customer, max_time_min=limit, only=fitting):
                    matches, missed = ours, False
                else:
                    missed = True
            else:
                # A search can return its nearest guess; that isn't the dish they named.
                missed = True
                draft = None
                if collected := find_in_collection(deps.model, ports, dish):
                    imported = collected.imported
                    draft = collected.recipe, collected.takes_sides
                draft = draft or write_recipe(deps.model, dish, names())
                if draft:
                    recipe, sides_suit = draft
                    # The same allergy and time rules as for any recipe.
                    safe = suggest_recipes(
                        mine(state), customer, max_time_min=limit, recipes=[recipe]
                    )
                    rejected = False
                    if ports.review:
                        status = ports.review.submit(dish_key(dish), recipe, sides_suit, imported)
                        rejected = status is Status.REJECTED
                        if rejected:
                            safe = []
                    if safe:
                        matches, missed = safe, False
                        written, takes_sides = recipe.model_dump(mode="json"), sides_suit
                    elif not rejected and (
                        found_allergens := allergens_in(
                            recipe,
                            mine(state).profiles.get(customer).avoid,
                            ports.catalog.ontology(),
                        )
                    ):
                        # Written, but an allergy holds it back: say so, offer a version
                        # with swaps, and keep it so the customer may choose to ignore the allergy.
                        withheld, takes_sides = recipe, sides_suit
                        said = [a.value.replace("_", " ") for a in found_allergens]
                        said = {
                            "title": recipe.title,
                            "allergens": ", ".join(said),
                            "by": "AI" if imported is None else "The recipe collection",
                        }
        ontology = ports.catalog.ontology()
        rewritten, hidden = [], []
        if withheld is not None:  # the dish they asked for, and nothing else, is what is hidden
            rewritten = adaptations(mine(state), customer, max_time_min=limit, recipes=[withheld])
            if ports.audit is not None:
                hidden = blocked_by_allergy(
                    mine(state), customer, max_time_min=limit, recipes=[withheld]
                )
        elif not written:  # what an allergy hides: rewritten with safe swaps, or waivable
            rewritten = adaptations(mine(state), customer, max_time_min=limit, only=narrow)
            if ports.audit is not None:  # without a record, the override is not offered
                hidden = blocked_by_allergy(mine(state), customer, max_time_min=limit, only=narrow)
        if not matches and not rewritten and not hidden:
            track(state, "no_recipe_fits")
            reply = "I don't have a recipe that fits."
            return Command(goto=END, update=FORGET_CHOICES | {"reply": reply})
        cards = [views.recipe_card(m, ontology, cooking_for=household(state)) for m in matches]
        held = {}
        by_ai = withheld is not None and imported is None
        for match, adaptation in rewritten:
            cards.append(
                views.recipe_card(
                    match, ontology, adaptation, ai_written=by_ai, cooking_for=household(state)
                )
            )
            held[match.recipe.id] = views.adapted_entry(match.recipe, adaptation)
        update = FORGET_CHOICES | {
            "recipes": cards,
            "blocked": [views.blocked_row(b, ontology) for b in hidden],
            "adapted": held,
            "craving_missed": missed,
            "generated": written or (withheld and withheld.model_dump(mode="json")),
            "takes_sides": takes_sides,
            "withheld": said if withheld is not None else {},
        }
        track(state, "recipes_shown", recipes=[c["id"] for c in cards])
        return Command(goto="pick_recipe", update=update)

    def pick_meals(state: State) -> Command:
        wanted = state.get("meals_wanted") or DEFAULT_MEALS
        answer = interrupt({"surface": "MealPlan", "meals": state["recipes"], "count": wanted})
        if (command := typed(answer)) is not None:
            return command
        ticked = _strings(answer, "meal_ids")
        chosen = [card["id"] for card in state["recipes"] if card["id"] in ticked]
        if not chosen:
            return Command(goto="pick_meals")
        track(state, "meals_planned", recipes=chosen)
        update = {"meal_ids": chosen, "recipe_id": None, "side_ids": [], "swapped": []}
        return Command(goto="check_items", update=update)

    def pick_recipe(state: State) -> Command:
        answer = interrupt(
            {
                "surface": "RecipeCardList",
                "recipes": state["recipes"],
                "missed": state.get("craving_missed", False),
                "craving": state.get("craving", ""),
                "blocked": state.get("blocked", []),
                "withheld": state.get("withheld", {}),
            }
        )
        if (command := typed(answer)) is not None:
            return command
        if isinstance(answer, dict) and "override_recipe_id" in answer:
            # Only a recipe we listed as hidden can be asked about; anything else is ignored.
            if answer["override_recipe_id"] in {b["id"] for b in state.get("blocked", [])}:
                update = {"override_for": answer["override_recipe_id"]}
                return Command(goto="confirm_override", update=update)
            return Command(goto="pick_recipe")
        chosen = answer.get("recipe_id") if isinstance(answer, dict) else None
        if chosen not in {card["id"] for card in state["recipes"]}:
            return Command(goto="pick_recipe")
        track(state, "recipe_picked", recipe=chosen)
        if chosen in state.get("adapted", {}):
            entry = state["adapted"][chosen]
            audit(
                state,
                audit_log.ADAPTED_PICKED,
                recipe=entry["original_id"],
                title=entry["recipe"]["title"].removesuffix(" (adapted)"),
                swaps=entry["swaps"],
            )
        update = {"recipe_id": chosen, "side_ids": [], "swapped": []}
        return Command(goto="offer_sides", update=update)

    def confirm_override(state: State) -> Command:
        """The customer decides to ignore an allergy for one recipe. Everything about
        which allergens comes from our own record, never from what the button sent."""
        row = next(
            (b for b in state.get("blocked", []) if b["id"] == state.get("override_for")), None
        )
        if row is None:
            return Command(goto="pick_recipe")
        answer = interrupt({"surface": "AllergyOverride", **row})
        if (command := typed(answer)) is not None:
            return command
        recipe_id, allergens = row["id"], row["allergen_ids"]
        if not (isinstance(answer, dict) and answer.get("confirm") is True):
            audit(
                state,
                audit_log.OVERRIDE_DECLINED,
                recipe=recipe_id,
                title=row["title"],
                allergens=allergens,
            )
            return Command(goto="pick_recipe", update={"override_for": ""})
        if answer.get("understood") is not True:  # the screen asks for the tick; so do we
            return Command(goto="confirm_override")
        try:  # no record, no override
            audit(
                state,
                audit_log.OVERRIDE_CONFIRMED,
                required=True,
                recipe=recipe_id,
                title=row["title"],
                allergens=allergens,
            )
        except Exception:
            reply = "I couldn't save a record of that choice, so your allergy rules are unchanged."
            return Command(goto=END, update={"reply": reply})
        track(state, "allergy_ignored", recipe=recipe_id)
        update = {
            "ignored": {**state.get("ignored", {}), recipe_id: allergens},
            "override_for": "",
            "recipe_id": recipe_id,
            "side_ids": [],
            "swapped": [],
        }
        return Command(goto="offer_sides", update=update)

    def offer_sides(state: State) -> Command:
        paired = state["recipe_id"]
        if adapted := state.get("adapted", {}).get(paired):
            paired = adapted["original_id"]  # sides are paired with the dish it came from
        if (written := state.get("generated")) and paired == written["id"]:
            # An AI-written dish (or a version of it) has no pairings in the catalog.
            if not state.get("takes_sides"):
                return Command(goto="check_items", update={"side_ids": []})
            paired = None
        sides = safe_sides(mine(state), state["customer_ref"], paired)
        if not sides:
            return Command(goto="check_items")
        rows = [
            {
                "id": r.id,
                "title": r.title,
                "time_min": r.time_min,
                "image": r.image,
                "steps": list(r.steps),
            }
            for r in sides
        ]
        answer = interrupt({"surface": "SidesCarousel", "sides": rows})
        if (command := typed(answer)) is not None:
            return command
        wanted = _strings(answer, "side_ids")
        chosen = [row["id"] for row in rows if row["id"] in wanted]
        track(state, "sides_chosen", recipes=chosen)
        return Command(goto="check_items", update={"side_ids": chosen})

    def check_items(state: State) -> Command:
        confirmed, denied = state.get("confirmed", []), state.get("denied", [])
        try:
            pantry, gap = check_gap(
                mine(state),
                state["customer_ref"],
                _dishes(state),
                confirmed=confirmed,
                denied=denied,
                swapped=state.get("swapped", []),
                extra=_held(state),
                waived=_waivers(state),
            )
        except UnsafeRecipeError:
            return Command(goto=END, update={"reply": CHANGED})
        # Ask about all we can't vouch for: they may well have things they never mentioned.
        ask = [line for line in gap.lines if line.status is GapStatus.CHECK or line.must_buy]
        ontology = ports.catalog.ontology()
        swaps = pantry_substitutes(
            gap, pantry, safe_substitutions(mine(state), state["customer_ref"]), ontology
        )
        if not ask and not swaps:
            return Command(goto="plan")
        rows = [views.check_row(line, ontology) for line in ask]
        offers = [views.swap_row(k, v, ontology) for k, v in swaps.items()]
        answer = interrupt({"surface": "ItemCheck", "items": rows, "swaps": offers})
        if (command := typed(answer)) is not None:
            return command
        have = _strings(answer, "have")
        use = _strings(answer, "use_swaps")
        if used := sorted(set(swaps) & use):
            audit(state, audit_log.SWAP_ACCEPTED, ingredients=used)
        asked = {line.ingredient_id for line in ask}
        # An unticked doubt means "no", so ignore that pantry entry. An unticked shortfall
        # changes nothing: what the pantry does hold still counts.
        unsure = {line.ingredient_id for line in ask if line.status is GapStatus.CHECK}
        return Command(
            goto="plan",
            update={
                "swapped": [*state.get("swapped", []), *sorted(set(swaps) & use)],
                "confirmed": [*confirmed, *sorted(asked & have)],
                "denied": [*denied, *sorted(unsure - have)],
            },
        )

    def plan(state: State) -> Command:
        try:
            shopping = shop(state)
        except UnsafeRecipeError:
            return Command(goto=END, update={"reply": CHANGED})
        written = _held(state)
        if meals := state.get("meal_ids"):
            title = f"your {len(meals)} dinner{'s' if len(meals) > 1 else ''}"
        elif written:
            title = written[0].title
        else:
            title = ports.recipes.get(state["recipe_id"]).title
        return offer(state, shopping, title)

    def shop(state: State):
        return plan_shopping(
            mine(state),
            state["customer_ref"],
            _dishes(state),
            GeoPoint(**state["location"]),
            confirmed=state.get("confirmed", []),
            denied=state.get("denied", []),
            swapped=state.get("swapped", []),
            extra=_held(state),
            waived=_waivers(state),
        )

    def offer(state: State, shopping: Any, title: str) -> Command:
        if not shopping.gap.to_buy:
            return Command(goto=END, update={"reply": f"You have everything for {title}."})
        stores = ports.stores.nearby(GeoPoint(**state["location"]), NEAREST_STORES)
        store_names = {s.id: s.name for s in stores}
        regular = {}
        if ports.deals:
            skus = [p.sku for p in ports.catalog.products()]
            regular = ports.deals.regular_prices(list(store_names), skus)
        options = views.plan_options(shopping, ports.catalog.ontology(), store_names, regular)
        if not options:
            reply = f"No nearby store sells what's missing for {title}."
            return Command(goto=END, update={"reply": reply})
        explanation = explain_options(deps.model, options, list(store_names.values()))
        nearby = [{"id": s.id, "name": s.name, **s.location.model_dump()} for s in stores]
        track(state, "plan_shown", options=len(options))
        update = {
            "options": options,
            "explanation": explanation,
            "nearby": nearby,
            "warning": _warning(state, ports),
        }
        return Command(goto="choose_plan", update=update)

    def choose_plan(state: State) -> Command:
        answer = interrupt(
            {
                "surface": "PlanComparison",
                "options": state["options"],
                "explanation": state["explanation"],
                "warning": state.get("warning", ""),
                "home": state["location"],
                "stores": state.get("nearby", []),
            }
        )
        if (command := typed(answer)) is not None:
            return command
        wanted = answer.get("option_id") if isinstance(answer, dict) else None
        option = next((o for o in state["options"] if o["id"] == wanted), None)
        if option is None:
            return Command(goto="choose_plan")
        track(
            state,
            "plan_chosen",
            fulfillment=option["fulfillment"],
            labels=option["labels"],
            price=option["price"],
        )
        if option["fulfillment"] == "in_store":
            reply = views.trip_summary(option)
            return Command(goto=END, update={"reply": reply, "option_id": wanted})
        if state.get("no_ordering"):
            reply = "To order this for pickup or delivery, the customer has to do it in the app."
            return Command(goto=END, update={"reply": reply, "option_id": wanted})
        return Command(goto="draft_order", update={"option_id": wanted})

    def fresh_draft(state: State, slot: Slot) -> dict:
        option = next(o for o in state["options"] if o["id"] == state["option_id"])
        return views.order_draft(state["customer_ref"], option, slot).model_dump(mode="json")

    def draft_order(state: State) -> Command:
        option = next(o for o in state["options"] if o["id"] == state["option_id"])
        slots = deps.orders.slots(option["fulfillment"], option["stores"][0])
        if not slots:
            return Command(goto=END, update={"reply": "No order slots are open right now."})
        update = {
            "slots": [s.model_dump(mode="json") for s in slots],
            "draft": fresh_draft(state, slots[0]),
            "notice": "",
        }
        track(state, "cart_shown", fulfillment=option["fulfillment"])
        return Command(goto="confirm_order", update=update | _new_screen("cart_screen"))

    def changes_since_review(draft: OrderDraft) -> str:
        """Why the cart the user saw is no longer right; empty if it still is."""
        slots = deps.orders.slots(draft.fulfillment, draft.store_id)
        slot = next((s for s in slots if s.id == draft.slot_id), None)
        if slot is None:
            return "That time slot is no longer open."
        prices = ports.prices.prices(
            [draft.store_id], [line.sku for line in draft.lines], Channel.ONLINE
        )
        if any((draft.store_id, line.sku) not in prices for line in draft.lines):
            return "An item is no longer sold there."
        if slot.fee != draft.fee or any(
            prices[(draft.store_id, line.sku)] != line.unit_price for line in draft.lines
        ):
            return "Prices changed since you reviewed your cart."
        return ""

    def revised(state: State, draft: OrderDraft, why: str) -> Command:
        """Show an up-to-date cart. It needs a new confirmation."""
        slots = deps.orders.slots(draft.fulfillment, draft.store_id)
        prices = ports.prices.prices(
            [draft.store_id], [line.sku for line in draft.lines], Channel.ONLINE
        )
        if not slots or any((draft.store_id, x.sku) not in prices for x in draft.lines):
            # Can't repair this cart: plan again with today's data.
            return Command(goto="plan")
        slot = next((s for s in slots if s.id == draft.slot_id), slots[0])
        lines = tuple(
            x.model_copy(update={"unit_price": prices[(draft.store_id, x.sku)]})
            for x in draft.lines
        )
        new = OrderDraft(
            customer_ref=draft.customer_ref,
            fulfillment=draft.fulfillment,
            store_id=draft.store_id,
            lines=lines,
            slot_id=slot.id,
            slot_label=slot.label,
            fee=slot.fee,
        )
        update = {
            "draft": new.model_dump(mode="json"),
            "slots": [s.model_dump(mode="json") for s in slots],
            "notice": why,
        }
        return Command(goto="confirm_order", update=update)

    def confirm_order(state: State) -> Command:
        draft = OrderDraft.model_validate(state["draft"])
        answer = interrupt(
            {
                "surface": "CartReview",
                "surface_id": state.get("cart_screen"),
                "draft": state["draft"],
                "total": str(draft.total),
                "slots": state["slots"],
                "notice": state.get("notice", ""),
                "warning": state.get("warning", ""),
                "confirmation_token": deps.confirmations.token_for(draft),
            }
        )
        if (command := typed(answer)) is not None:
            return command  # "yes, order it" in chat is not a confirmation
        if not isinstance(answer, dict):
            return Command(goto="confirm_order")
        picked = answer.get("slot_id", draft.slot_id)
        # A different slot means a different cart, even if they pressed "Place order".
        if not answer.get("confirm", False) and "slot_id" in answer or picked != draft.slot_id:
            slot = next((s for s in state["slots"] if s["id"] == answer["slot_id"]), None)
            if slot is None:
                return Command(goto="confirm_order")
            notice = ""
            if answer.get("confirm"):
                notice = (
                    "You picked a different time, so nothing is ordered yet. Check and confirm."
                )
            update = {"draft": fresh_draft(state, Slot.model_validate(slot)), "notice": notice}
            return Command(goto="confirm_order", update=update)
        if not answer.get("confirm"):
            track(state, "order_cancelled")
            return Command(goto="choose_plan")
        try:
            deps.confirmations.redeem(draft, answer.get("token", ""))
        except ConfirmationError as error:
            return Command(goto=END, update={"reply": f"Order not placed: {error}."})
        if why := changes_since_review(draft):
            return revised(state, draft, why)
        try:  # a risky choice goes ahead only with a record of it
            audit(
                state,
                audit_log.ORDER_CONFIRMED,
                required=bool(_waivers(state) or state.get("adapted")),
                recipes=_dishes(state),
                titles=_titles(state, ports),
                allergy_ignored_for=sorted(_waivers(state)),
                adapted=sorted(state.get("adapted", {}).keys() & set(_dishes(state))),
                total=str(draft.total),
            )
        except Exception:
            return Command(
                goto=END,
                update={"reply": "Order not placed: I couldn't save a record of your choices."},
            )
        order_id = deps.orders.place(draft, idempotency_key=draft.draft_id)
        track(state, "order_placed", total=str(draft.total), fulfillment=draft.fulfillment)
        reply = f"Order {order_id} placed: ${draft.total}, {draft.slot_label.lower()}."
        return Command(goto=END, update={"reply": reply})

    graph = StateGraph(State)
    graph.add_edge(START, "understand")
    for node, goes_to in (
        (understand, ("confirm_pantry", "suggest", END)),
        (confirm_pantry, ("understand", "confirm_pantry", "suggest", "check_items")),
        (suggest, ("pick_recipe", "pick_meals", END)),
        (pick_meals, ("understand", "pick_meals", "check_items")),
        (pick_recipe, ("understand", "pick_recipe", "confirm_override", "offer_sides")),
        (confirm_override, ("understand", "confirm_override", "pick_recipe", "offer_sides", END)),
        (offer_sides, ("understand", "check_items")),
        (check_items, ("understand", "plan", END)),
        (plan, ("choose_plan", END)),
        (choose_plan, ("understand", "choose_plan", "draft_order", END)),
        (draft_order, ("confirm_order",)),
        (confirm_order, ("understand", "confirm_order", "choose_plan", "plan", END)),
    ):
        graph.add_node(node.__name__, node, destinations=goes_to)
    return graph.compile(checkpointer=checkpointer)


def _written(state: State) -> list[Recipe]:
    """The AI-written recipe, if that is the one they picked."""
    data = state.get("generated")
    if state.get("meal_ids") or not data or data["id"] != state.get("recipe_id"):
        return []
    return [Recipe.model_validate(data)]


def _held(state: State) -> list[Recipe]:
    """Recipes the conversation holds rather than the catalog: the AI-written one, or an
    allergy-adapted one, if that is what they picked."""
    held = _written(state)
    entry = state.get("adapted", {}).get(state.get("recipe_id") or "")
    if entry and not state.get("meal_ids"):
        held.append(Recipe.model_validate(entry["recipe"]))
    return held


def _waivers(state: State) -> dict[str, frozenset[Allergen]]:
    """Recipe id -> allergens the customer chose to ignore for it, as the domain wants them."""
    return {
        r: frozenset(Allergen(a) for a in allergens)
        for r, allergens in state.get("ignored", {}).items()
    }


def _titles(state: State, ports: Ports) -> list[str]:
    """What the dishes in this order are called. Ids of AI-written dishes mean nothing later."""
    held = {r.id: r.title for r in _held(state)}
    return [held.get(r) or ports.recipes.get(r).title for r in _dishes(state)]


def _warning(state: State, ports: Ports) -> str:
    """Said on the plan and the cart, so an ignored allergy is never out of sight."""
    lines = []
    held = {r.id: r.title for r in _held(state)}
    for recipe_id, allergens in state.get("ignored", {}).items():
        if recipe_id in _dishes(state):
            title = held.get(recipe_id) or ports.recipes.get(recipe_id).title
            names = ", ".join(a.replace("_", " ") for a in allergens)
            lines.append(f"You chose to ignore your {names} allergy for {title}.")
    if lines:
        lines.append("Check every label yourself. We can't see how products are made.")
    return " ".join(lines)


def _dishes(state: State) -> list[str]:
    return state.get("meal_ids") or [state["recipe_id"], *state.get("side_ids", [])]


def _strings(answer: Any, key: str) -> set[str]:
    """A list of ids from a button press, tolerating anything malformed."""
    value = answer.get(key) if isinstance(answer, dict) else None
    return {v for v in value if isinstance(v, str)} if isinstance(value, list) else set()


def _unit(text: str) -> Unit | None:
    try:
        return Unit.parse(text)
    except UnknownUnitError:
        return None


def _pantry_item(row: dict, source: PantrySource) -> PantryItem:
    amount, unit = row.get("amount"), row.get("unit")
    quantity = Quantity(amount=amount, unit=unit) if amount is not None and unit else None
    return PantryItem(ingredient_id=row["ingredient_id"], quantity=quantity, source=source)
