"""One real Azure Maps request, to check the key. Saves the picture as azure-map.jpg.

    .venv/bin/python examples/maps_live_check.py

Reads PANTRY_MAPS_KEY from the environment or .env. The key is never printed.
"""

import base64
import os
import sys
from pathlib import Path

import httpx

from pantry_agent.adapters.azure.static_map import AzureStaticMap, map_params
from pantry_agent.adapters.http.main import maps_key_from_file
from pantry_agent.adapters.memory import sample_metro
from pantry_agent.adapters.memory.repos import sample_ports

key = os.environ.get("PANTRY_MAPS_KEY") or maps_key_from_file(Path(".env"))
if not key:
    sys.exit("PANTRY_MAPS_KEY is empty. Add it to .env (don't paste it into a chat).")
home = sample_metro.HOME.model_dump()
stores = [
    {"id": s.id, "name": s.name, **s.location.model_dump()}
    for s in sample_ports().stores.nearby(sample_metro.HOME, 10)
]
try:
    url = AzureStaticMap(key).fetch(map_params(home, stores, [stores[0]["id"]], False))
except httpx.HTTPStatusError as error:
    sys.exit(f"Azure Maps refused: {error.response.status_code} {error.response.text[:300]}")
except (httpx.HTTPError, ValueError) as error:
    sys.exit(f"Could not get a map: {error}")
Path("azure-map.jpg").write_bytes(base64.b64decode(url.split(",", 1)[1]))
print("Saved azure-map.jpg")
