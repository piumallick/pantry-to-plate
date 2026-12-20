from pantry_agent.core.views import trip_summary


def item(store, sku, name, instead_of=None):
    return {"store_name": store, "sku": sku, "name": name, "packs": 1, "instead_of": instead_of}


def test_the_summary_lists_each_store_once_and_each_product_once():
    option = {
        "store_names": ["Oak", "Elm"],
        "travel_min": 24,
        "items": [
            item("Oak", "turmeric", "Turmeric", instead_of="saffron"),
            item("Oak", "rice", "Rice"),
            item("Oak", "turmeric", "Turmeric"),
        ],
    }
    assert trip_summary(option).split("\n")[1:] == [
        "",
        "Oak",
        "- 2 x Turmeric (partly instead of saffron)",
        "- 1 x Rice",
        "",
        "Elm",
        "- Backup stop: only if something was missing elsewhere",
    ]
