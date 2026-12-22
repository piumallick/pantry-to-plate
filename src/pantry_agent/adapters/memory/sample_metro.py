"""A made-up metro area. Every number here is invented."""

from __future__ import annotations

from decimal import Decimal

from pantry_agent.adapters.memory.sample_steps import STEPS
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
    _ing(
        "oil",
        "cooking oil",
        synonyms=("oil", "olive oil", "vegetable oil"),
        is_staple=True,
        density_g_per_ml=0.92,
    ),
    _ing(
        "black_pepper",
        "black pepper",
        synonyms=("pepper", "ground pepper", "ground black pepper", "black peppercorns"),
        is_staple=True,
        density_g_per_ml=0.5,
    ),
    _ing("potato", "potato", synonyms=("potatoes",), grams_per_each=200),
    _ing("carrot", "carrot", grams_per_each=60),
    _ing("bell_pepper", "bell pepper", synonyms=("capsicum",), grams_per_each=150),
    _ing("spinach", "spinach", density_g_per_ml=0.13),
    _ing("mushroom", "mushrooms", synonyms=("mushroom",), grams_per_each=18, density_g_per_ml=0.3),
    _ing("broccoli", "broccoli", grams_per_each=300),
    _ing("lettuce", "lettuce", grams_per_each=500),
    _ing("lemon", "lemon", grams_per_each=100),
    _ing("lime", "lime", grams_per_each=65),
    _ing("banana", "banana", grams_per_each=120),
    _ing("ginger", "ginger", density_g_per_ml=0.95),
    _ing(
        "bread",
        "bread",
        synonyms=("bread slices",),
        allergens=frozenset({Allergen.WHEAT}),
        grams_per_each=35,
    ),
    _ing(
        "tortilla",
        "tortillas",
        synonyms=("tortilla",),
        allergens=frozenset({Allergen.WHEAT}),
        grams_per_each=45,
    ),
    _ing(
        "cheese",
        "cheddar cheese",
        synonyms=("cheese", "cheddar"),
        allergens=frozenset({Allergen.MILK}),
        density_g_per_ml=0.45,
    ),
    _ing(
        "parmesan",
        "parmesan",
        synonyms=("parmesan cheese",),
        allergens=frozenset({Allergen.MILK}),
        density_g_per_ml=0.42,
    ),
    _ing(
        "cream",
        "heavy cream",
        synonyms=("cream",),
        allergens=frozenset({Allergen.MILK}),
        density_g_per_ml=1.0,
    ),
    _ing("paneer", "paneer", allergens=frozenset({Allergen.MILK})),
    _ing("tofu", "tofu", allergens=frozenset({Allergen.SOY})),
    _ing("shrimp", "shrimp", synonyms=("prawns",), allergens=frozenset({Allergen.SHELLFISH})),
    _ing("ground_beef", "ground beef", synonyms=("minced beef",)),
    _ing("chickpeas", "chickpeas", synonyms=("garbanzo beans",), density_g_per_ml=0.68),
    _ing("black_beans", "black beans", density_g_per_ml=0.72),
    _ing("lentils", "lentils", synonyms=("dal",), density_g_per_ml=0.85),
    _ing("oats", "oats", synonyms=("rolled oats",), density_g_per_ml=0.38),
    _ing("coconut_milk", "coconut milk", density_g_per_ml=0.97),
    _ing(
        "soy_sauce",
        "soy sauce",
        allergens=frozenset({Allergen.SOY, Allergen.WHEAT}),
        density_g_per_ml=1.15,
    ),
    _ing("honey", "honey", density_g_per_ml=1.42),
    _ing("cumin", "cumin", synonyms=("cumin seeds",), density_g_per_ml=0.5),
    _ing("curry_powder", "curry powder", density_g_per_ml=0.5),
    _ing("mango", "mango", synonyms=("mangoes", "mangos"), grams_per_each=300),
    _ing(
        "cream_cheese",
        "cream cheese",
        allergens=frozenset({Allergen.MILK}),
        density_g_per_ml=0.97,
    ),
    _ing(
        "sour_cream",
        "sour cream",
        allergens=frozenset({Allergen.MILK}),
        density_g_per_ml=0.96,
    ),
    _ing(
        "skyr",
        "skyr",
        allergens=frozenset({Allergen.MILK}),
        density_g_per_ml=1.05,
    ),
    _ing(
        "graham_crumbs",
        "graham cracker crumbs",
        synonyms=("graham crackers", "graham cracker",),
        allergens=frozenset({Allergen.WHEAT, Allergen.SOY}),
        density_g_per_ml=0.4,
    ),
    _ing(
        "vanilla",
        "vanilla extract",
        synonyms=("vanilla",),
        density_g_per_ml=0.88,
    ),
    _ing(
        "cinnamon",
        "cinnamon",
        synonyms=("ground cinnamon",),
        density_g_per_ml=0.53,
    ),
    _ing(
        "almond_milk",
        "almond milk",
        allergens=frozenset({Allergen.TREE_NUT}),
        density_g_per_ml=1.02,
    ),
    _ing(
        "avocado",
        "avocado",
        synonyms=("avocados",),
        grams_per_each=200,
    ),
    _ing(
        "blueberry",
        "blueberries",
        synonyms=("blueberry",),
        density_g_per_ml=0.6,
    ),
    _ing(
        "chia_seeds",
        "chia seeds",
        synonyms=("chia seed",),
        density_g_per_ml=0.68,
    ),
    _ing(
        "flax_seeds",
        "flax seeds",
        synonyms=("flax seed", "flaxseed", "ground flaxseed",),
        density_g_per_ml=0.6,
    ),
    _ing(
        "hemp_seeds",
        "hemp seeds",
        synonyms=("hemp seed", "hemp hearts",),
        density_g_per_ml=0.65,
    ),
    _ing(
        "maple_syrup",
        "maple syrup",
        density_g_per_ml=1.32,
    ),
    # The name doesn't say what these two are made of: record every likely allergen.
    _ing(
        "dairy_free_yogurt",
        "dairy-free yogurt",
        synonyms=("non-dairy yogurt",),
        allergens=frozenset({Allergen.MILK, Allergen.SOY, Allergen.TREE_NUT}),
        density_g_per_ml=1.03,
    ),
    _ing(
        "protein_powder",
        "protein powder",
        allergens=frozenset(Allergen) - {Allergen.FISH, Allergen.SHELLFISH, Allergen.SESAME},
        density_g_per_ml=0.45,
    ),
]

# Added so recipe collections can be read (see docs/build-log.md, "RAG, step 1").
# Allergens were set from the usual recipe of each item, and a person should check them. Where a
# name hides what is inside, every likely allergen is recorded: too many only hides a recipe.
_W, _M, _S, _E = Allergen.WHEAT, Allergen.MILK, Allergen.SOY, Allergen.EGG
INGREDIENTS += [
    _ing(
        "parsley",
        "parsley",
        synonyms=("fresh parsley",
        "flat-leaf parsley"),
        density_g_per_ml=0.1,
    ),
    _ing(
        "cilantro",
        "cilantro",
        synonyms=("coriander leaves",
        "fresh coriander"),
        density_g_per_ml=0.1,
    ),
    _ing("basil", "basil", synonyms=("fresh basil",), density_g_per_ml=0.1),
    _ing("mint", "mint", synonyms=("fresh mint", "mint leaves"), density_g_per_ml=0.1),
    _ing("thyme", "thyme", density_g_per_ml=0.3),
    _ing("oregano", "oregano", density_g_per_ml=0.3),
    _ing("rosemary", "rosemary", density_g_per_ml=0.3),
    _ing("bay_leaf", "bay leaf", synonyms=("bay leaves",)),
    _ing("paprika", "paprika", synonyms=("smoked paprika",), density_g_per_ml=0.55),
    _ing("cayenne", "cayenne pepper", synonyms=("cayenne",), density_g_per_ml=0.5),
    _ing(
        "chili_powder",
        "chili powder",
        synonyms=("chile powder", "chilli powder"),
        density_g_per_ml=0.5,
    ),
    _ing(
        "chile_pepper",
        "chile pepper",
        synonyms=("chili pepper", "chilli", "chile peppers", "green chile", "hot pepper"),
        grams_per_each=45,
    ),
    _ing("nutmeg", "nutmeg", synonyms=("ground nutmeg",), density_g_per_ml=0.5),
    _ing("allspice", "allspice", synonyms=("ground allspice",), density_g_per_ml=0.5),
    _ing("garam_masala", "garam masala", density_g_per_ml=0.5),
    _ing("baking_soda", "baking soda", synonyms=("bicarbonate of soda",), density_g_per_ml=0.9),
    _ing("cornstarch", "cornstarch", synonyms=("corn starch", "cornflour"), density_g_per_ml=0.54),
    _ing(
        "vinegar",
        "vinegar",
        synonyms=("white vinegar", "cider vinegar", "apple cider vinegar"),
        density_g_per_ml=1.01,
    ),
    _ing("celery", "celery", synonyms=("celery stalk", "celery stalks"), grams_per_each=40),
    _ing("cabbage", "cabbage", grams_per_each=900),
    _ing(
        "scallion",
        "scallions",
        synonyms=("scallion",
        "green onion",
        "green onions"),
        grams_per_each=15,
    ),
    _ing("apple", "apples", synonyms=("apple",), grams_per_each=180),
    _ing("raisins", "raisins", density_g_per_ml=0.65),
    _ing("cocoa_powder", "cocoa powder", synonyms=("cocoa",), density_g_per_ml=0.45),
    _ing("cornmeal", "cornmeal", density_g_per_ml=0.65),
    _ing("yeast", "yeast", synonyms=("dry yeast", "active dry yeast"), density_g_per_ml=0.6),
    _ing("ketchup", "ketchup", synonyms=("tomato ketchup",), density_g_per_ml=1.1),
    _ing("walnuts", "walnuts", allergens=frozenset({Allergen.TREE_NUT}), density_g_per_ml=0.45),
    _ing("almonds", "almonds", allergens=frozenset({Allergen.TREE_NUT}), density_g_per_ml=0.6),
    _ing(
        "sesame_seeds",
        "sesame seeds",
        synonyms=("sesame",),
        allergens=frozenset({Allergen.SESAME}),
        density_g_per_ml=0.6,
    ),
    _ing(
        "breadcrumbs",
        "breadcrumbs",
        synonyms=("bread crumbs",),
        allergens=frozenset({_W}),
        density_g_per_ml=0.45,
    ),
    _ing("chicken_breast", "chicken breast", synonyms=("chicken breasts",), grams_per_each=200),
    _ing("chicken", "chicken", synonyms=("whole chicken", "chicken pieces"), grams_per_each=1500),
    _ing("beef", "beef", synonyms=("stewing beef", "beef steak")),
    _ing("pork", "pork", synonyms=("pork chops", "pork shoulder")),
    _ing("bacon", "bacon", synonyms=("bacon slices",), grams_per_each=25),
    _ing(
        "fish",
        "fish",
        synonyms=("white fish",
        "fish fillets"),
        allergens=frozenset({Allergen.FISH}),
    ),
    # Sauces, stocks and spreads: the label varies, so record what is often in them.
    _ing(
        "worcestershire",
        "worcestershire sauce",
        synonyms=("worcestershire",),
        allergens=frozenset({Allergen.FISH, _S, _W}),  # anchovies; some brands soy and wheat
        density_g_per_ml=1.1,
    ),
    _ing(
        "chicken_stock",
        "chicken stock",
        synonyms=("chicken broth",),
        allergens=frozenset({_W, _S, _M}),
        density_g_per_ml=1.0,
    ),
    _ing(
        "stock_cubes",
        "stock cubes",
        synonyms=("stock cube", "bouillon cube", "bouillon cubes", "seasoning cubes"),
        allergens=frozenset({_W, _S, _M}),
        grams_per_each=10,
    ),
    _ing("margarine", "margarine", allergens=frozenset({_M, _S}), density_g_per_ml=0.96),
    _ing(
        "mayonnaise",
        "mayonnaise",
        synonyms=("mayo",),
        allergens=frozenset({_E}),
        density_g_per_ml=0.95,
    ),
    _ing(
        "chocolate_chips",
        "chocolate chips",
        synonyms=("chocolate chip", "semi-sweet chocolate chips"),
        allergens=frozenset({_M, _S}),
        density_g_per_ml=0.65,
    ),
    _ing("ghee", "ghee", allergens=frozenset({_M}), density_g_per_ml=0.91),
]

_MEAT = {"chicken_thigh", "shrimp", "ground_beef"}
# Fish counts as meat; so do the stocks and sauces made from animals.
_MEAT |= {"chicken_breast", "chicken", "beef", "pork", "bacon", "fish", "worcestershire"}
_MEAT |= {"chicken_stock", "stock_cubes"}
_ANIMAL = {"yogurt", "egg", "milk", "butter", "cheese", "parmesan", "cream", "paneer", "honey"}
# Often or sometimes made with dairy, egg or honey.
_ANIMAL |= {"cream_cheese", "sour_cream", "skyr", "graham_crumbs", "protein_powder"}
_ANIMAL |= {"margarine", "mayonnaise", "chocolate_chips", "ghee"}
# Days each usually keeps once home.
_SHELF_LIFE = {
    "shrimp": 2, "chicken_thigh": 3, "ground_beef": 3, "spinach": 5, "banana": 5, "bread": 5,
    "pineapple": 5, "mango": 5, "mushroom": 6, "broccoli": 6, "lettuce": 6, "cucumber": 7,
    "tomato": 7,
    "tofu": 7, "milk": 7, "bell_pepper": 8, "paneer": 10, "cream": 10, "yogurt": 14,
    "tortilla": 14, "lemon": 21, "lime": 21, "carrot": 21, "ginger": 21, "egg": 28, "onion": 30,
    "shallot": 30, "potato": 30, "cheese": 30, "garlic": 60,
    "avocado": 5, "blueberry": 7, "almond_milk": 10, "sour_cream": 14, "skyr": 14,
    "dairy_free_yogurt": 14, "cream_cheese": 21,
    "parsley": 7, "cilantro": 7, "basil": 7, "mint": 7, "scallion": 7, "bacon": 7, "celery": 14,
    "cabbage": 21, "apple": 28, "chile_pepper": 10,
    "chicken_breast": 3, "chicken": 3, "beef": 3, "pork": 3, "fish": 2,
}  # fmt: skip


def _facts(ingredient: Ingredient) -> Ingredient:
    key = ingredient.id.removeprefix("ing:")
    origin = "meat" if key in _MEAT else "animal" if key in _ANIMAL else ""
    extra = {"origin": origin, "shelf_life_days": _SHELF_LIFE.get(key)}
    return ingredient.model_copy(update=extra)


INGREDIENTS = [_facts(i) for i in INGREDIENTS]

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
    ("oil-std", "oil", "Cooking oil 1 l", _q(1, Unit.L), "4.99"),
    ("black-pepper-std", "black_pepper", "Black pepper 2 oz", _q(2, Unit.OZ), "2.29"),
    ("potato-std", "potato", "Potato", _q(1, Unit.EACH), "0.59"),
    ("carrot-std", "carrot", "Carrot 2 lb", _q(2, Unit.LB), "1.99"),
    ("bell-pepper-std", "bell_pepper", "Bell pepper", _q(1, Unit.EACH), "0.99"),
    ("spinach-std", "spinach", "Spinach 10 oz", _q(10, Unit.OZ), "2.79"),
    ("mushroom-std", "mushroom", "Mushrooms 8 oz", _q(8, Unit.OZ), "2.29"),
    ("broccoli-std", "broccoli", "Broccoli", _q(1, Unit.EACH), "1.99"),
    ("lettuce-std", "lettuce", "Lettuce", _q(1, Unit.EACH), "1.89"),
    ("lemon-std", "lemon", "Lemon", _q(1, Unit.EACH), "0.59"),
    ("lime-std", "lime", "Lime", _q(1, Unit.EACH), "0.39"),
    ("banana-std", "banana", "Banana", _q(1, Unit.EACH), "0.29"),
    ("ginger-std", "ginger", "Ginger 4 oz", _q(4, Unit.OZ), "1.29"),
    ("bread-std", "bread", "Bread, pack of 20", _q(20, Unit.EACH), "2.49"),
    ("tortilla-std", "tortilla", "Tortillas, pack of 10", _q(10, Unit.EACH), "2.99"),
    ("cheese-std", "cheese", "Cheddar cheese 8 oz", _q(8, Unit.OZ), "2.99"),
    ("parmesan-std", "parmesan", "Parmesan 6 oz", _q(6, Unit.OZ), "3.99"),
    ("cream-std", "cream", "Heavy cream 16 fl oz", _q(16, Unit.FL_OZ), "3.49"),
    ("paneer-std", "paneer", "Paneer 14 oz", _q(14, Unit.OZ), "5.49"),
    ("tofu-std", "tofu", "Tofu 14 oz", _q(14, Unit.OZ), "2.19"),
    ("shrimp-std", "shrimp", "Shrimp 1 lb", _q(1, Unit.LB), "8.99"),
    ("ground-beef-std", "ground_beef", "Ground beef 1 lb", _q(1, Unit.LB), "5.99"),
    ("chickpeas-std", "chickpeas", "Chickpeas 15 oz", _q(15, Unit.OZ), "1.19"),
    ("black-beans-std", "black_beans", "Black beans 15 oz", _q(15, Unit.OZ), "1.09"),
    ("lentils-std", "lentils", "Lentils 1 lb", _q(1, Unit.LB), "1.99"),
    ("oats-std", "oats", "Oats 18 oz", _q(18, Unit.OZ), "2.99"),
    ("coconut-milk-std", "coconut_milk", "Coconut milk 13.5 fl oz", _q(13.5, Unit.FL_OZ), "1.99"),
    ("soy-sauce-std", "soy_sauce", "Soy sauce 10 fl oz", _q(10, Unit.FL_OZ), "2.49"),
    ("honey-std", "honey", "Honey 12 oz", _q(12, Unit.OZ), "4.29"),
    ("cumin-std", "cumin", "Cumin 2 oz", _q(2, Unit.OZ), "2.49"),
    ("curry-powder-std", "curry_powder", "Curry powder 2 oz", _q(2, Unit.OZ), "2.79"),
    ("mango-std", "mango", "Mango", _q(1, Unit.EACH), "0.99"),
    ("cream-cheese-std", "cream_cheese", "Cream cheese 8 oz", _q(8, Unit.OZ), "2.29"),
    ("sour-cream-std", "sour_cream", "Sour cream 16 oz", _q(16, Unit.OZ), "2.49"),
    ("skyr-std", "skyr", "Plain skyr 24 oz", _q(24, Unit.OZ), "4.99"),
    ("graham-std", "graham_crumbs", "Graham cracker crumbs 13 oz", _q(13, Unit.OZ), "3.29"),
    ("vanilla-std", "vanilla", "Vanilla extract 2 fl oz", _q(2, Unit.FL_OZ), "4.99"),
    ("cinnamon-std", "cinnamon", "Ground cinnamon 2 oz", _q(2, Unit.OZ), "2.29"),
    ("almond-milk-std", "almond_milk", "Almond milk, half gallon", _q(1.9, Unit.L), "3.29"),
    ("avocado-std", "avocado", "Avocado", _q(1, Unit.EACH), "1.29"),
    ("blueberry-std", "blueberry", "Blueberries 1 lb", _q(1, Unit.LB), "4.49"),
    ("chia-std", "chia_seeds", "Chia seeds 12 oz", _q(12, Unit.OZ), "4.49"),
    ("flax-std", "flax_seeds", "Flax seeds 1 lb", _q(1, Unit.LB), "2.99"),
    ("hemp-std", "hemp_seeds", "Hemp seeds 8 oz", _q(8, Unit.OZ), "6.49"),
    ("maple-std", "maple_syrup", "Maple syrup 12 fl oz", _q(12, Unit.FL_OZ), "6.99"),
    ("df-yogurt-std", "dairy_free_yogurt", "Dairy-free yogurt 24 oz", _q(24, Unit.OZ), "4.49"),
    ("protein-std", "protein_powder", "Protein powder 1 lb", _q(1, Unit.LB), "12.99"),
]

_PRODUCTS += [
    ("parsley-std", "parsley", "Parsley bunch", _q(1, Unit.EACH), "1.29"),
    ("cilantro-std", "cilantro", "Cilantro bunch", _q(1, Unit.EACH), "0.99"),
    ("basil-std", "basil", "Fresh basil 1 oz", _q(1, Unit.OZ), "2.49"),
    ("mint-std", "mint", "Fresh mint 1 oz", _q(1, Unit.OZ), "2.49"),
    ("thyme-std", "thyme", "Thyme 1 oz", _q(1, Unit.OZ), "2.29"),
    ("oregano-std", "oregano", "Oregano 1 oz", _q(1, Unit.OZ), "2.29"),
    ("rosemary-std", "rosemary", "Rosemary 1 oz", _q(1, Unit.OZ), "2.29"),
    ("bay-leaf-std", "bay_leaf", "Bay leaves 0.5 oz", _q(0.5, Unit.OZ), "2.19"),
    ("paprika-std", "paprika", "Paprika 2 oz", _q(2, Unit.OZ), "2.39"),
    ("cayenne-std", "cayenne", "Cayenne pepper 2 oz", _q(2, Unit.OZ), "2.49"),
    ("chili-powder-std", "chili_powder", "Chili powder 2 oz", _q(2, Unit.OZ), "2.39"),
    ("chile-std", "chile_pepper", "Chile peppers 4 oz", _q(4, Unit.OZ), "1.49"),
    ("nutmeg-std", "nutmeg", "Ground nutmeg 2 oz", _q(2, Unit.OZ), "3.49"),
    ("allspice-std", "allspice", "Ground allspice 2 oz", _q(2, Unit.OZ), "3.29"),
    ("garam-masala-std", "garam_masala", "Garam masala 2 oz", _q(2, Unit.OZ), "2.99"),
    ("baking-soda-std", "baking_soda", "Baking soda 16 oz", _q(16, Unit.OZ), "1.29"),
    ("cornstarch-std", "cornstarch", "Cornstarch 16 oz", _q(16, Unit.OZ), "1.99"),
    ("vinegar-std", "vinegar", "White vinegar 32 fl oz", _q(32, Unit.FL_OZ), "1.99"),
    ("celery-std", "celery", "Celery stalks, bunch of 10", _q(10, Unit.EACH), "1.79"),
    ("cabbage-std", "cabbage", "Cabbage", _q(1, Unit.EACH), "2.29"),
    ("scallion-std", "scallion", "Scallions bunch", _q(8, Unit.EACH), "0.99"),
    ("apple-std", "apple", "Apple", _q(1, Unit.EACH), "0.79"),
    ("raisins-std", "raisins", "Raisins 12 oz", _q(12, Unit.OZ), "2.99"),
    ("cocoa-std", "cocoa_powder", "Cocoa powder 8 oz", _q(8, Unit.OZ), "3.99"),
    ("cornmeal-std", "cornmeal", "Cornmeal 24 oz", _q(24, Unit.OZ), "2.29"),
    ("yeast-std", "yeast", "Dry yeast, 3 packets", _q(0.75, Unit.OZ), "1.99"),
    ("ketchup-std", "ketchup", "Ketchup 20 oz", _q(20, Unit.OZ), "2.49"),
    ("walnuts-std", "walnuts", "Walnuts 8 oz", _q(8, Unit.OZ), "4.99"),
    ("almonds-std", "almonds", "Almonds 8 oz", _q(8, Unit.OZ), "4.49"),
    ("sesame-std", "sesame_seeds", "Sesame seeds 4 oz", _q(4, Unit.OZ), "2.99"),
    ("breadcrumbs-std", "breadcrumbs", "Breadcrumbs 15 oz", _q(15, Unit.OZ), "2.19"),
    ("chicken-breast-std", "chicken_breast", "Chicken breast 2 lb", _q(2, Unit.LB), "8.99"),
    ("chicken-whole-std", "chicken", "Whole chicken 4 lb", _q(4, Unit.LB), "8.49"),
    ("beef-std", "beef", "Stewing beef 1 lb", _q(1, Unit.LB), "6.99"),
    ("pork-std", "pork", "Pork shoulder 2 lb", _q(2, Unit.LB), "7.49"),
    ("bacon-std", "bacon", "Bacon 12 oz", _q(12, Unit.OZ), "5.49"),
    ("fish-std", "fish", "White fish fillets 1 lb", _q(1, Unit.LB), "9.99"),
    (
        "worcestershire-std", "worcestershire", "Worcestershire sauce 10 fl oz",
        _q(10, Unit.FL_OZ), "2.99",
    ),
    ("chicken-stock-std", "chicken_stock", "Chicken stock 32 fl oz", _q(32, Unit.FL_OZ), "2.49"),
    ("stock-cubes-std", "stock_cubes", "Stock cubes, box of 12", _q(12, Unit.EACH), "2.29"),
    ("margarine-std", "margarine", "Margarine 15 oz", _q(15, Unit.OZ), "2.79"),
    ("mayonnaise-std", "mayonnaise", "Mayonnaise 30 fl oz", _q(30, Unit.FL_OZ), "4.49"),
    ("choc-chips-std", "chocolate_chips", "Chocolate chips 12 oz", _q(12, Unit.OZ), "3.49"),
    ("ghee-std", "ghee", "Ghee 8 oz", _q(8, Unit.OZ), "6.99"),
]

PRODUCTS = [
    Product(sku=sku, ingredient_id=f"ing:{key}", name=name, pack=pack)
    for sku, key, name, pack, _ in _PRODUCTS
]
# The retailer's own label: same thing, usually cheaper.
_OWN_BRAND = [
    ("own-rice-2lb", "rice", "Long grain rice 2 lb", _q(2, Unit.LB), "2.49"),
    ("own-spaghetti-1lb", "spaghetti", "Spaghetti 1 lb", _q(1, Unit.LB), "1.29"),
    ("own-milk-half-gal", "milk", "Milk, half gallon", _q(1.9, Unit.L), "2.19"),
    ("own-eggs-12", "egg", "Large eggs, dozen", _q(12, Unit.EACH), "2.59"),
    ("own-chickpeas", "chickpeas", "Chickpeas 15 oz", _q(15, Unit.OZ), "0.89"),
]
PRODUCTS += [
    Product(sku=sku, ingredient_id=f"ing:{key}", name=name, pack=pack, store_brand=True)
    for sku, key, name, pack, _ in _OWN_BRAND
]
BASE_PRICES = {row[0]: Decimal(row[4]) for row in [*_PRODUCTS, *_OWN_BRAND]}

# Offers running now: (store, sku) -> share of the usual price charged.
DEALS = {
    ("elm", "butter-1lb"): "0.80",
    ("elm", "paneer-std"): "0.75",
    ("north", "broccoli-std"): "0.70",
    ("north", "spaghetti-1lb"): "0.60",
    ("oak", "paneer-std"): "0.80",
}

SUBSTITUTIONS = [
    Substitution(ingredient_id="ing:onion", substitute_id="ing:shallot", quality=0.8, ratio=3),
    Substitution(ingredient_id="ing:saffron", substitute_id="ing:turmeric", quality=0.5),
    Substitution(ingredient_id="ing:lemon", substitute_id="ing:lime", quality=0.8, ratio=1),
    Substitution(ingredient_id="ing:paneer", substitute_id="ing:tofu", quality=0.6),
    # Only for rewriting a recipe around an allergy (see core/domain/adapt.py).
    Substitution(
        ingredient_id="ing:milk", substitute_id="ing:coconut_milk", quality=0.6, allergy_only=True
    ),
    Substitution(
        ingredient_id="ing:cream", substitute_id="ing:coconut_milk", quality=0.7, allergy_only=True
    ),
    Substitution(
        ingredient_id="ing:yogurt", substitute_id="ing:coconut_milk", quality=0.5, allergy_only=True
    ),
    Substitution(
        ingredient_id="ing:butter",
        substitute_id="ing:oil",
        quality=0.7,
        ratio=0.75,
        allergy_only=True,
    ),
    Substitution(
        ingredient_id="ing:shrimp", substitute_id="ing:tofu", quality=0.5, allergy_only=True
    ),
]


def _recipe(
    key: str,
    title: str,
    minutes: int,
    *lines,
    side: bool = False,
    photo: bool = True,
    dinner: bool = True,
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
        steps=STEPS[f"rcp:{key}"],
        dinner=dinner,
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
        dinner=False,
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
    _recipe(
        "vegetable_fried_rice",
        "Vegetable fried rice",
        25,
        ("rice", _q(1.5, Unit.CUP), True),
        ("carrot", _q(2, Unit.EACH), True),
        ("bell_pepper", _q(1, Unit.EACH), True),
        ("egg", _q(2, Unit.EACH), True),
        ("soy_sauce", _q(3, Unit.TBSP), True),
        ("garlic", _q(2, Unit.EACH), True),
        ("oil", None, True),
    ),
    _recipe(
        "chickpea_curry",
        "Chickpea coconut curry",
        35,
        ("chickpeas", _q(30, Unit.OZ), True),
        ("coconut_milk", _q(13.5, Unit.FL_OZ), True),
        ("onion", _q(1, Unit.EACH), True),
        ("tomato", _q(2, Unit.EACH), True),
        ("garlic", _q(3, Unit.EACH), True),
        ("curry_powder", _q(2, Unit.TBSP), True),
        ("salt", None, True),
        ("oil", None, True),
    ),
    _recipe(
        "lentil_soup",
        "Lentil vegetable soup",
        45,
        ("lentils", _q(1.5, Unit.CUP), True),
        ("carrot", _q(2, Unit.EACH), True),
        ("onion", _q(1, Unit.EACH), True),
        ("garlic", _q(2, Unit.EACH), True),
        ("cumin", _q(1, Unit.TSP), True),
        ("lemon", _q(1, Unit.EACH), False),
        ("salt", None, True),
    ),
    _recipe(
        "palak_paneer",
        "Spinach paneer curry",
        40,
        ("spinach", _q(10, Unit.OZ), True),
        ("paneer", _q(14, Unit.OZ), True),
        ("onion", _q(1, Unit.EACH), True),
        ("tomato", _q(1, Unit.EACH), True),
        ("ginger", _q(1, Unit.TBSP), True),
        ("cream", _q(0.25, Unit.CUP), False),
        ("cumin", _q(1, Unit.TSP), True),
        ("salt", None, True),
    ),
    _recipe(
        "mushroom_pasta",
        "Creamy mushroom spaghetti",
        30,
        ("spaghetti", _q(1, Unit.LB), True),
        ("mushroom", _q(8, Unit.OZ), True),
        ("cream", _q(1, Unit.CUP), True),
        ("garlic", _q(2, Unit.EACH), True),
        ("parmesan", _q(0.5, Unit.CUP), False),
        ("salt", None, True),
        ("black_pepper", None, True),
    ),
    _recipe(
        "shrimp_stir_fry",
        "Shrimp broccoli stir-fry",
        20,
        ("shrimp", _q(1, Unit.LB), True),
        ("broccoli", _q(1, Unit.EACH), True),
        ("soy_sauce", _q(3, Unit.TBSP), True),
        ("ginger", _q(1, Unit.TBSP), True),
        ("garlic", _q(2, Unit.EACH), True),
        ("honey", _q(1, Unit.TBSP), False),
        ("oil", None, True),
    ),
    _recipe(
        "tofu_stir_fry",
        "Tofu vegetable stir-fry",
        25,
        ("tofu", _q(14, Unit.OZ), True),
        ("broccoli", _q(1, Unit.EACH), True),
        ("bell_pepper", _q(1, Unit.EACH), True),
        ("soy_sauce", _q(3, Unit.TBSP), True),
        ("garlic", _q(2, Unit.EACH), True),
        ("oil", None, True),
    ),
    _recipe(
        "beef_tacos",
        "Beef tacos",
        30,
        ("ground_beef", _q(1, Unit.LB), True),
        ("tortilla", _q(8, Unit.EACH), True),
        ("onion", _q(1, Unit.EACH), True),
        ("tomato", _q(2, Unit.EACH), True),
        ("lettuce", _q(1, Unit.EACH), False),
        ("cheese", _q(1, Unit.CUP), False),
        ("lime", _q(1, Unit.EACH), False),
        ("cumin", _q(2, Unit.TSP), True),
        ("salt", None, True),
    ),
    _recipe(
        "bean_quesadillas",
        "Black bean quesadillas",
        15,
        ("black_beans", _q(15, Unit.OZ), True),
        ("tortilla", _q(8, Unit.EACH), True),
        ("cheese", _q(2, Unit.CUP), True),
        ("bell_pepper", _q(1, Unit.EACH), False),
    ),
    _recipe(
        "potato_curry",
        "Spiced potato curry",
        35,
        ("potato", _q(4, Unit.EACH), True),
        ("onion", _q(1, Unit.EACH), True),
        ("tomato", _q(2, Unit.EACH), True),
        ("turmeric", _q(1, Unit.TSP), True),
        ("cumin", _q(1, Unit.TSP), True),
        ("salt", None, True),
        ("oil", None, True),
    ),
    _recipe(
        "french_toast",
        "French toast",
        15,
        ("bread", _q(8, Unit.EACH), True),
        ("egg", _q(3, Unit.EACH), True),
        ("milk", _q(0.5, Unit.CUP), True),
        ("butter", _q(2, Unit.TBSP), True),
        ("honey", _q(2, Unit.TBSP), False),
        dinner=False,
    ),
    _recipe(
        "banana_oatmeal",
        "Banana oatmeal",
        10,
        ("oats", _q(2, Unit.CUP), True),
        ("milk", _q(3, Unit.CUP), True),
        ("banana", _q(2, Unit.EACH), True),
        ("honey", _q(2, Unit.TBSP), False),
        dinner=False,
    ),
    _recipe(
        "mango_lassi",
        "Mango lassi",
        10,
        ("mango", _q(2, Unit.EACH), True),
        ("yogurt", _q(2, Unit.CUP), True),
        ("milk", _q(1, Unit.CUP), True),
        ("sugar", _q(2, Unit.TBSP), False),
        dinner=False,
    ),
    _recipe(
        "garlic_bread",
        "Garlic bread",
        10,
        ("bread", _q(8, Unit.EACH), True),
        ("butter", _q(4, Unit.TBSP), True),
        ("garlic", _q(3, Unit.EACH), True),
        ("salt", None, True),
        side=True,
    ),
    _recipe(
        "green_salad",
        "Lemon green salad",
        10,
        ("lettuce", _q(1, Unit.EACH), True),
        ("cucumber", _q(1, Unit.EACH), True),
        ("lemon", _q(1, Unit.EACH), True),
        ("oil", None, True),
        ("salt", None, True),
        side=True,
    ),
    _recipe(
        "roasted_potatoes",
        "Roasted potatoes",
        40,
        ("potato", _q(6, Unit.EACH), True),
        ("garlic", _q(3, Unit.EACH), True),
        ("oil", None, True),
        ("salt", None, True),
        ("black_pepper", None, True),
        side=True,
    ),
]

# main dish -> sides that go with it (from curated menus and baskets in production)
PAIRINGS = {
    "rcp:saffron_chicken_rice": ("rcp:cucumber_raita",),
    "rcp:tomato_spaghetti": ("rcp:tomato_cucumber_salad", "rcp:garlic_bread"),
    "rcp:mushroom_pasta": ("rcp:garlic_bread", "rcp:green_salad"),
    "rcp:chickpea_curry": ("rcp:cucumber_raita",),
    "rcp:palak_paneer": ("rcp:cucumber_raita",),
    "rcp:lentil_soup": ("rcp:garlic_bread",),
    "rcp:beef_tacos": ("rcp:green_salad", "rcp:roasted_potatoes"),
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
