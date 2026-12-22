"""The allergen and diet facts of ingredients added for reading recipe collections.

A wrong entry shows unsafe food as safe, so the ones that are easy to get wrong are pinned here.
"""

import pytest

from pantry_agent.adapters.memory import sample_metro as data
from pantry_agent.core.domain.ingredients import Allergen as A

BY_NAME = {i.name: i for i in data.INGREDIENTS}


@pytest.mark.parametrize(
    ("name", "allergens"),
    [
        ("worcestershire sauce", {A.FISH, A.SOY, A.WHEAT}),
        ("chicken stock", {A.WHEAT, A.SOY, A.MILK}),
        ("stock cubes", {A.WHEAT, A.SOY, A.MILK}),
        ("margarine", {A.MILK, A.SOY}),
        ("mayonnaise", {A.EGG}),
        ("chocolate chips", {A.MILK, A.SOY}),
        ("ghee", {A.MILK}),
        ("fish", {A.FISH}),
        ("walnuts", {A.TREE_NUT}),
        ("almonds", {A.TREE_NUT}),
        ("sesame seeds", {A.SESAME}),
        ("breadcrumbs", {A.WHEAT}),
    ],
)
def test_allergens_of_added_ingredients(name, allergens):
    assert set(BY_NAME[name].allergens) == allergens


@pytest.mark.parametrize(
    "name",
    ["chicken", "chicken breast", "beef", "pork", "bacon", "fish", "worcestershire sauce",
     "chicken stock", "stock cubes"],
)  # fmt: skip
def test_animal_flesh_and_what_is_made_from_it_is_meat(name):
    assert BY_NAME[name].origin == "meat"


@pytest.mark.parametrize("name", ["margarine", "mayonnaise", "chocolate chips", "ghee"])
def test_dairy_and_egg_products_are_not_vegan(name):
    assert BY_NAME[name].origin == "animal"


def test_plain_pepper_is_black_pepper_and_not_a_bell_pepper():
    names = {n: i for i in data.INGREDIENTS for n in (i.name, *i.synonyms)}
    assert names["pepper"].name == "black pepper"
    assert names["bell pepper"].name == "bell pepper"


def test_every_non_staple_can_be_bought_and_no_name_is_used_twice():
    bought = {p.ingredient_id for p in data.PRODUCTS}
    assert {i.id for i in data.INGREDIENTS if not i.is_staple} <= bought
    names = [n.lower() for i in data.INGREDIENTS for n in (i.name, *i.synonyms)]
    assert len(names) == len(set(names))
