"""Ports: what the core needs from the outside world.

Each is a Protocol, so any object with matching methods fits; adapters don't
have to inherit from anything. Swapping the sample data for Lakebase or Azure
Maps means writing a new adapter, with no change to the core.

Order placement, the model client and event logging get their ports when the
agent graph needs them.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from pantry_agent.core.audit import AuditLog
from pantry_agent.core.domain.ingredients import Allergen, Diet
from pantry_agent.core.domain.ontology import Ontology
from pantry_agent.core.domain.optimizer import OnlineOption, TravelMinutes, TripPreferences
from pantry_agent.core.domain.pantry import PantryItem
from pantry_agent.core.domain.quantities import Quantity
from pantry_agent.core.domain.recipes import Recipe
from pantry_agent.core.domain.sourcing import Product
from pantry_agent.core.domain.substitutions import Substitution
from pantry_agent.core.events import EventLog
from pantry_agent.core.review import ReviewQueue


class Channel(StrEnum):
    IN_STORE = "in_store"
    ONLINE = "online"


class TravelMode(StrEnum):
    DRIVE = "drive"
    WALK = "walk"
    TRANSIT = "transit"


class GeoPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Store(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    location: GeoPoint
    pickup: bool = False
    delivery: bool = False


class UserProfile(BaseModel):
    model_config = ConfigDict(frozen=True)

    avoid: frozenset[Allergen] = frozenset()
    diet: Diet = Diet.ANY
    household_size: int | None = Field(default=None, gt=0, le=12)
    out_of: frozenset[str] = frozenset()  # staples they've run out of
    allow_substitutes: bool = True
    travel_mode: TravelMode = TravelMode.DRIVE
    trip: TripPreferences = TripPreferences()


@dataclass(frozen=True)
class AvailabilityEstimate:
    store_id: str
    sku: str
    p_available: float
    as_of: datetime
    basis: str  # "realtime" | "snapshot" | "assortment" | "model"


class CatalogRepo(Protocol):
    def ontology(self) -> Ontology: ...
    def products(self) -> Sequence[Product]: ...
    def substitutions(self) -> Sequence[Substitution]: ...


class RecipeRepo(Protocol):
    def all(self) -> Sequence[Recipe]: ...
    def get(self, recipe_id: str) -> Recipe: ...
    def sides(self, recipe_id: str) -> Sequence[Recipe]: ...


class RecipeSearch(Protocol):
    def search(self, text: str, limit: int) -> Sequence[str] | None:
        """Ids of recipes that fit the words, best first. None if search is unavailable."""
        ...


@dataclass(frozen=True)
class CollectionRecipe:
    """A recipe from an outside, licensed collection, as plain text for the model to read."""

    title: str
    text: str  # title, ingredient lines and, if the licence allows, the method
    source: str = ""  # the collection's name
    license: str = ""
    url: str = ""


class RecipeCollection(Protocol):
    def search(self, text: str, limit: int) -> Sequence[CollectionRecipe] | None:
        """Recipes that fit the words, best first. None if the collection is unavailable."""
        ...


class StoreRepo(Protocol):
    def nearby(self, origin: GeoPoint, limit: int) -> Sequence[Store]: ...


class PriceProvider(Protocol):
    def prices(
        self, store_ids: Collection[str], skus: Collection[str], channel: Channel
    ) -> Mapping[tuple[str, str], Decimal]:
        """{(store_id, sku): price} for products the store carries."""
        ...


class AvailabilityProvider(Protocol):
    def availability(
        self, store_ids: Collection[str], skus: Collection[str], channel: Channel
    ) -> Sequence[AvailabilityEstimate]: ...


class TravelTimeProvider(Protocol):
    def minutes(self, origin: GeoPoint, stores: Sequence[Store], mode: TravelMode) -> TravelMinutes:
        """Minutes between every pair of "home" and the store ids."""
        ...


class DealProvider(Protocol):
    def regular_prices(
        self, store_ids: Collection[str], skus: Collection[str]
    ) -> Mapping[tuple[str, str], Decimal]:
        """The usual price of products that are on offer now."""
        ...


class OrderOptionsProvider(Protocol):
    def options(self, stores: Sequence[Store]) -> Sequence[OnlineOption]: ...


class PantryRepo(Protocol):
    def get(self, customer_ref: str) -> Sequence[PantryItem]: ...
    def save(self, customer_ref: str, items: Sequence[PantryItem]) -> None: ...


@dataclass(frozen=True)
class Purchase:
    ingredient_id: str
    quantity: Quantity | None
    days_ago: int


class PurchaseHistory(Protocol):
    def recent(self, customer_ref: str) -> Sequence[Purchase]:
        """Food bought lately on the loyalty account, newest first."""
        ...


class ConversationIndex(Protocol):
    """Which conversations are whose, so that they can all be found and deleted."""

    def record(self, customer_ref: str, thread_id: str) -> None: ...
    def threads(self, customer_ref: str) -> Sequence[str]: ...
    def forget(self, thread_id: str) -> None: ...


class TurnLock(Protocol):
    def hold(self, thread_id: str) -> AbstractContextManager[bool]:
        """Yields False, without waiting, if the conversation is already being worked on."""
        ...


class ProfileRepo(Protocol):
    def get(self, customer_ref: str) -> UserProfile: ...
    def save(self, customer_ref: str, profile: UserProfile) -> None: ...
    def delete(self, customer_ref: str) -> None: ...


@dataclass(frozen=True)
class Ports:
    """Everything the core is handed at start-up."""

    catalog: CatalogRepo
    recipes: RecipeRepo
    stores: StoreRepo
    prices: PriceProvider
    availability: AvailabilityProvider
    travel: TravelTimeProvider
    orders: OrderOptionsProvider
    pantry: PantryRepo
    profiles: ProfileRepo
    search: RecipeSearch | None = None
    history: PurchaseHistory | None = None
    review: ReviewQueue | None = None
    events: EventLog | None = None
    collection: RecipeCollection | None = None  # off unless a licensed collection is set up
    audit: AuditLog | None = None  # without it, the allergy override is not offered
    deals: DealProvider | None = None
