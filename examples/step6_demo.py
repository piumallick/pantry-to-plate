"""A scripted conversation with the agent:  .venv/bin/python examples/step6_demo.py"""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.sample_metro import HOME
from pantry_agent.adapters.memory.scripted_model import ScriptedModel
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.orders import Confirmations

CONFIG = {"configurable": {"thread_id": "demo"}}


def show(result: dict) -> dict | None:
    if "__interrupt__" not in result:
        print(f"AGENT: {result['reply']}")
        return None
    screen = result["__interrupt__"][0].value
    print(f"AGENT shows [{screen['surface']}]")
    for row in screen.get("items", []):
        print(f"    {row['name']}  {row.get('why', '')}")
    for side in screen.get("sides", []):
        print(f"    side: {side['title']}")
    for card in screen.get("recipes", []):
        print(f"    {card['title']}: {card['to_buy']} to buy")
    for o in screen.get("options", []):
        where = " -> ".join(o["stores"])
        print(f"    {o['id']} {'/'.join(o['labels'])}: {o['fulfillment']} {where}, ${o['price']}")
    if "total" in screen:
        print(f"    total ${screen['total']}  [Confirm] [Cancel]")
    return screen


def main() -> None:
    deps = Deps(
        sample_ports(), ScriptedModel(), MemoryOrderGateway(), Confirmations(b"demo-secret")
    )
    graph = build_graph(deps, InMemorySaver())

    def turn(label: str, value) -> dict | None:
        print(f"\nUSER {label}")
        return show(graph.invoke(value, CONFIG))

    text = "I have 2 lb chicken thighs and garlic"
    screen = turn(
        f'types: "{text}"',
        {"customer_ref": "demo", "location": HOME.model_dump(), "message": text},
    )
    turn("presses: looks right", Command(resume={"items": screen["items"]}))
    screen = turn(
        "picks: Garlic tomato spaghetti",
        Command(resume={"recipe_id": "rcp:tomato_spaghetti"}),
    )
    turn("skips the sides", Command(resume={"side_ids": []}))
    screen = turn("ticks: yes, I have the garlic", Command(resume={"have": ["ing:garlic"]}))
    delivery = next(o for o in screen["options"] if o["fulfillment"] == "delivery")
    screen = turn("chooses: delivery", Command(resume={"option_id": delivery["id"]}))
    turn(
        "presses: Confirm",
        Command(resume={"confirm": True, "token": screen["confirmation_token"]}),
    )


if __name__ == "__main__":
    main()
