"""A made-up metro area. Every number here is invented."""

from __future__ import annotations

from decimal import Decimal

from pantry_agent.core.domain.ingredients import Allergen, Ingredient
from pantry_agent.core.domain.quantities import Quantity, Unit
from pantry_agent.core.domain.recipes import Recipe, RecipeIngredient
from pantry_agent.core.domain.sourcing import Product
from pantry_agent.core.domain.substitutions import Substitution
from pantry_agent.core.ports import GeoPoint, Store


def _q(amount: float, unit: Unit) -> Quantity:
    return Quantity(amount=amount, unit=unit)


def _ing(key: str, name: str, **facts) -> Ingredient:
    return Ingredient(id=f"ing:{key}", name=name, **facts)


INGREDIENTS = [
    _ing("chicken_thigh", "chicken thighs", synonyms=("chicken thigh",), grams_per_each=110),
    _ing("rice", "rice", density_g_per_ml=0.85),
    _ing("onion", "onion", grams_per_each=150),
    _ing("shallot", "shallot", grams_per_each=40),
    _ing("saffron", "saffron"),
    _ing("turmeric", "turmeric", density_g_per_ml=0.65),
    _ing("spaghetti", "spaghetti", allergens=frozenset({Allergen.WHEAT})),
    _ing("tomato", "tomato", grams_per_each=120),
    _ing("garlic", "garlic", synonyms=("garlic clove",), grams_per_each=5),
    _ing("peanut_butter", "peanut butter", allergens=frozenset({Allergen.PEANUT})),
    _ing("cucumber", "cucumber", grams_per_each=300),
    _ing("yogurt", "yogurt", allergens=frozenset({Allergen.MILK}), density_g_per_ml=1.03),
    _ing("salt", "salt", is_staple=True),
    _ing("flour", "flour", allergens=frozenset({Allergen.WHEAT}), density_g_per_ml=0.53),
    _ing("sugar", "sugar", density_g_per_ml=0.85),
    _ing("brown_sugar", "brown sugar", density_g_per_ml=0.93),
    _ing("butter", "butter", allergens=frozenset({Allergen.MILK}), density_g_per_ml=0.96),
    _ing("egg", "eggs", synonyms=("egg",), allergens=frozenset({Allergen.EGG}), grams_per_each=50),
    _ing("milk", "milk", allergens=frozenset({Allergen.MILK}), density_g_per_ml=1.03),
    _ing("pineapple", "pineapple", synonyms=("pineapple rings",), grams_per_each=900),
    _ing("baking_powder", "baking powder", density_g_per_ml=0.9),
]

# sku, ingredient, name, pack, base price
_PRODUCTS = [
    ("chicken-2lb", "chicken_thigh", "Chicken thighs 2 lb", _q(2, Unit.LB), "7.49"),
    ("rice-2lb", "rice", "Long grain rice 2 lb", _q(2, Unit.LB), "2.99"),
    ("rice-10lb", "rice", "Long grain rice 10 lb", _q(10, Unit.LB), "9.49"),
    ("onion", "onion", "Yellow onion", _q(1, Unit.EACH), "0.89"),
    ("shallots", "shallot", "Shallots 8 oz", _q(8, Unit.OZ), "2.49"),
    ("saffron-1g", "saffron", "Saffron 1 g", _q(1, Unit.G), "7.99"),
    ("turmeric-2oz", "turmeric", "Turmeric 2 oz", _q(2, Unit.OZ), "2.49"),
    ("spaghetti-1lb", "spaghetti", "Spaghetti 1 lb", _q(1, Unit.LB), "1.79"),
    ("tomato", "tomato", "Vine tomato", _q(1, Unit.EACH), "0.69"),
    ("garlic", "garlic", "Garlic, 3 heads", _q(30, Unit.EACH), "1.99"),
    ("pb-16oz", "peanut_butter", "Peanut butter 16 oz", _q(16, Unit.OZ), "3.29"),
    ("cucumber", "cucumber", "Cucumber", _q(1, Unit.EACH), "0.99"),
    ("yogurt-32oz", "yogurt", "Plain yogurt 32 oz", _q(32, Unit.OZ), "3.99"),
    ("flour-2lb", "flour", "All-purpose flour 2 lb", _q(2, Unit.LB), "1.89"),
    ("sugar-2lb", "sugar", "Granulated sugar 2 lb", _q(2, Unit.LB), "2.29"),
    ("brown-sugar-1lb", "brown_sugar", "Brown sugar 1 lb", _q(1, Unit.LB), "1.69"),
    ("butter-1lb", "butter", "Butter 1 lb", _q(1, Unit.LB), "4.49"),
    ("eggs-12", "egg", "Large eggs, dozen", _q(12, Unit.EACH), "2.99"),
    ("milk-half-gal", "milk", "Milk, half gallon", _q(1.9, Unit.L), "2.49"),
    ("pineapple", "pineapple", "Fresh pineapple", _q(1, Unit.EACH), "2.99"),
    ("baking-powder", "baking_powder", "Baking powder 8 oz", _q(8, Unit.OZ), "1.99"),
]

PRODUCTS = [
    Product(sku=sku, ingredient_id=f"ing:{key}", name=name, pack=pack)
    for sku, key, name, pack, _ in _PRODUCTS
]
BASE_PRICES = {row[0]: Decimal(row[4]) for row in _PRODUCTS}

SUBSTITUTIONS = [
    Substitution(ingredient_id="ing:onion", substitute_id="ing:shallot", quality=0.8, ratio=3),
    Substitution(ingredient_id="ing:saffron", substitute_id="ing:turmeric", quality=0.5),
]


def _recipe(
    key: str, title: str, minutes: int, *lines, side: bool = False, photo: bool = True
) -> Recipe:
    ingredients = tuple(
        RecipeIngredient(ingredient_id=f"ing:{k}", quantity=qty, essential=essential)
        for k, qty, essential in lines
    )
    return Recipe(
        id=f"rcp:{key}",
        title=title,
        servings=4,
        time_min=minutes,
        ingredients=ingredients,
        is_side=side,
        image=f"images/{key}.jpg" if photo else None,
    )


RECIPES = [
    _recipe(
        "saffron_chicken_rice",
        "Saffron chicken and rice",
        45,
        ("chicken_thigh", _q(1.5, Unit.LB), True),
        ("rice", _q(2, Unit.CUP), True),
        ("onion", _q(1, Unit.EACH), True),
        ("saffron", None, False),
        ("salt", None, True),
    ),
    _recipe(
        "tomato_spaghetti",
        "Garlic tomato spaghetti",
        25,
        ("spaghetti", _q(1, Unit.LB), True),
        ("tomato", _q(4, Unit.EACH), True),
        ("garlic", _q(3, Unit.EACH), True),
        ("salt", None, True),
    ),
    _recipe(
        "peanut_noodles",
        "Peanut noodles",
        20,
        ("spaghetti", _q(1, Unit.LB), True),
        ("peanut_butter", _q(0.5, Unit.CUP), True),
        ("garlic", _q(2, Unit.EACH), True),
        ("cucumber", _q(1, Unit.EACH), False),
    ),
    _recipe(
        "pineapple_upside_down_cake",
        "Pineapple upside-down cake",
        60,
        ("pineapple", _q(1, Unit.EACH), True),
        ("flour", _q(1.5, Unit.CUP), True),
        ("sugar", _q(1, Unit.CUP), True),
        ("brown_sugar", _q(0.5, Unit.CUP), True),
        ("butter", _q(0.5, Unit.CUP), True),
        ("egg", _q(2, Unit.EACH), True),
        ("milk", _q(0.5, Unit.CUP), True),
        ("baking_powder", _q(2, Unit.TSP), True),
        ("salt", None, True),
        photo=False,
    ),
    _recipe(
        "cucumber_raita",
        "Cucumber raita",
        10,
        ("yogurt", _q(2, Unit.CUP), True),
        ("cucumber", _q(1, Unit.EACH), True),
        ("salt", None, True),
        side=True,
    ),
    _recipe(
        "tomato_cucumber_salad",
        "Tomato cucumber salad",
        10,
        ("tomato", _q(2, Unit.EACH), True),
        ("cucumber", _q(1, Unit.EACH), True),
        ("salt", None, True),
        side=True,
    ),
]

# main dish -> sides that go with it (from curated menus and baskets in production)
PAIRINGS = {
    "rcp:saffron_chicken_rice": ("rcp:cucumber_raita",),
    "rcp:tomato_spaghetti": ("rcp:tomato_cucumber_salad",),
}


def _store(key: str, name: str, lat: float, lon: float, **services) -> Store:
    return Store(id=key, name=name, location=GeoPoint(lat=lat, lon=lon), **services)


HOME = GeoPoint(lat=41.880, lon=-87.640)

STORES = [
    _store("elm", "Elm Street Market", 41.890, -87.645, pickup=True),
    _store("river", "River Road Grocery", 41.872, -87.622),
    _store("oak", "Oak Park Foods", 41.885, -87.690, pickup=True),
    _store("north", "Northgate Superstore", 41.945, -87.655, pickup=True, delivery=True),
    _store("south", "Southfield Express", 41.820, -87.630),
]

# How each store's prices compare with the base price.
PRICE_FACTOR = {"elm": "1.00", "river": "1.08", "oak": "0.97", "north": "0.92", "south": "1.00"}

# What each store does not carry.
NOT_CARRIED = {
    "elm": {"saffron-1g", "rice-10lb"},
    "river": {"saffron-1g", "turmeric-2oz", "rice-10lb", "shallots"},
    "oak": {"saffron-1g"},
    "north": set(),
    "south": {"saffron-1g", "shallots", "yogurt-32oz"},
}

# Chance of being on the shelf; anything not listed is DEFAULT_AVAILABILITY.
DEFAULT_AVAILABILITY = 0.95
AVAILABILITY = {
    ("elm", "onion"): 0.4,
    ("river", "tomato"): 0.55,
    ("north", "saffron-1g"): 0.7,
}
