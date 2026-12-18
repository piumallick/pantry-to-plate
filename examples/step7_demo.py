"""See the A2UI messages the app would receive:  .venv/bin/python examples/step7_demo.py"""

import json

from langgraph.checkpoint.memory import InMemorySaver

from pantry_agent.adapters.memory.orders import MemoryOrderGateway
from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.adapters.memory.sample_metro import HOME
from pantry_agent.adapters.memory.scripted_model import ScriptedModel
from pantry_agent.core.graph import Deps, build_graph
from pantry_agent.core.orders import Confirmations
from pantry_agent.core.session import AgentSession


def main() -> None:
    deps = Deps(sample_ports(), ScriptedModel(), MemoryOrderGateway(), Confirmations(b"demo"))
    session = AgentSession(build_graph(deps, InMemorySaver()))
    turn = session.send_text("demo", "demo-user", HOME, "I have 2 lb chicken thighs and garlic")
    print("TEXT FALLBACK\n" + turn.text)
    print("\nA2UI MESSAGE\n" + json.dumps(turn.a2ui[0], indent=2))


if __name__ == "__main__":
    main()
