from pantry_agent.adapters.wikibooks import LICENSE, collection_rows


def item(title="Toast", url="https://en.wikibooks.org/wiki/Cookbook:Toast", lines=None, box=None):
    rows = [{"text": "Toast is bread.", "line_type": "p", "section": None}]
    for text in ["2 slices bread", "1 tbsp butter"] if lines is None else lines:
        rows.append({"text": text, "line_type": "ul", "section": "Ingredients"})
    rows.append({"text": "Toast the bread.", "line_type": "ol", "section": "Procedure"})
    box = {"servings": "2", "time": "5 minutes"} if box is None else box
    return {"recipe_data": {"title": title, "url": url, "text_lines": rows, "infobox": box}}


def test_a_row_holds_the_title_ingredients_source_licence_and_link():
    [row] = collection_rows([item()])
    assert row["text"] == (
        "Toast\nServings: 2\nTime: 5 minutes\nIngredients:\n2 slices bread\n1 tbsp butter"
    )
    assert row["license"] == LICENSE and row["url"].endswith("Cookbook:Toast")
    assert "Toast the bread" not in row["text"]  # the method is not kept


def test_recipes_without_ingredients_or_a_link_are_left_out():
    rows = collection_rows([item(lines=[]), item(url=""), item(title="Soup")])
    assert [r["title"] for r in rows] == ["Soup"]
    assert rows[0]["recipe_id"] == "wikibooks:2"


def test_a_missing_infobox_leaves_servings_and_time_out():
    [row] = collection_rows([item(box={"servings": None, "time": None})])
    assert row["text"] == "Toast\nIngredients:\n2 slices bread\n1 tbsp butter"
