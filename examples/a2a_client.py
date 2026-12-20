"""Plays another agent that asks Pantry-to-Plate for dinner, over A2A.

Start the server first, then:

    .venv/bin/python examples/a2a_client.py [http://127.0.0.1:8000]
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid

import httpx
from a2a.client import ClientConfig, create_client
from a2a.helpers.proto_helpers import new_data_part, new_text_part
from a2a.types.a2a_pb2 import Message, Role, SendMessageRequest, TaskState
from google.protobuf.json_format import MessageToDict

LOCATION = {"lat": 41.88, "lon": -87.64}


def press(screen: dict, name: str, context: dict) -> dict:
    action = {
        "name": name,
        "surfaceId": screen["surfaceId"],
        "sourceComponentId": "ok",
        "timestamp": "2026-12-20T12:00:00Z",
        "context": context,
    }
    return {"version": "1.0", "action": action}


def answer(screen: dict) -> tuple[str, dict] | None:
    """What this pretend agent does with each screen. It takes the first choice offered."""
    data = screen["dataModel"]
    if "recipes" in data:
        chosen = data["recipes"][0]["id"]
        return "pick_recipe", {"recipe_id": chosen}
    if "sides" in data:
        return "skip_sides", {}
    if "options" in data:
        in_store = next(o for o in data["options"] if o["fulfillment"] == "in_store")
        return "choose_plan", {"option_id": in_store["id"]}
    if "swaps" in data:
        return "check_items", {"items": data["items"], "swaps": data["swaps"]}
    if "items" in data:
        return "confirm_pantry", {"items": data["items"]}
    return None


class Agent:
    def __init__(self, client) -> None:
        self.client, self.context_id = client, uuid.uuid4().hex

    async def send(self, *parts) -> tuple[str, str, dict | None]:
        """Returns (task state, reply text, the new screen if there is one)."""
        message = Message(
            message_id=uuid.uuid4().hex,
            context_id=self.context_id,
            role=Role.ROLE_USER,
            parts=list(parts),
        )
        task = None
        async for event in self.client.send_message(SendMessageRequest(message=message)):
            task = event.task
        text, screen = "", None
        for part in task.artifacts[-1].parts if task.artifacts else task.status.message.parts:
            if part.HasField("text"):
                text = part.text
            elif "createSurface" in (data := MessageToDict(part.data)):
                screen = data["createSurface"]
        return TaskState.Name(task.status.state), text, screen


async def main() -> None:
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    headers = {
        "X-Edge-Key": os.environ.get("PANTRY_EDGE_KEY") or "local-development-key",
        "X-Customer-Ref": "a2a-demo-customer",
    }
    async with httpx.AsyncClient(headers=headers, timeout=60) as http:
        config = ClientConfig(httpx_client=http, streaming=False)
        client = await create_client(url, config)
        agent = Agent(client)
        print("> I have garlic and rice")
        state, text, screen = await agent.send(
            new_text_part("I have garlic and rice"), new_data_part({"location": LOCATION})
        )
        for _ in range(10):
            print(f"[{state}]\n{text}\n")
            if not screen or not (step := answer(screen)):
                break
            name, context = step
            print(f"> presses {name}")
            state, text, screen = await agent.send(new_data_part(press(screen, name, context)))


if __name__ == "__main__":
    asyncio.run(main())
