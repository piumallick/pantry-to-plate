"""Check messages against the official A2UI 1.0 schemas (tests/a2ui_v1_0/).

The message schema only checks each component's envelope, so components are also
checked against their catalog, and the rules the spec states in prose are checked here.
"""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry, Resource

from pantry_agent.core.ui.composers import CATALOG_PATH

_DIR = Path(__file__).with_name("a2ui_v1_0")
_SPEC = "https://a2ui.org/specification/v1_0/"
_COMMON_KEYS = {"id", "component", "@catalogId", "@accessibility", "@metadata"}


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


OURS = _load(CATALOG_PATH)
BASIC = _load(_DIR / "basic_catalog.json")
CATALOGS = {c["catalogId"]: c for c in (OURS, BASIC)}
_COMMON = Resource.from_contents(_load(_DIR / "common_types.json"))
# Catalogs refer to "common_types.json" relative to their own address.
_REGISTRY = Registry().with_resources(
    [
        (_SPEC + "common_types.json", _COMMON),
        (BASIC["$id"].rsplit("/", 1)[0] + "/common_types.json", _COMMON),
        (OURS["$id"].rsplit("/", 1)[0] + "/common_types.json", _COMMON),
        (BASIC["$id"], Resource.from_contents(BASIC)),
        (OURS["$id"], Resource.from_contents(OURS)),
    ]
)


def _pattern(validator, pattern, instance, schema):
    # Python's re has no \p{XID_Start}; identifiers follow the same Unicode rule.
    if r"\p{XID" in pattern:
        if isinstance(instance, str) and not instance.isidentifier():
            yield ValidationError(f"{instance!r} is not a Unicode identifier")
        return
    yield from Draft202012Validator.VALIDATORS["pattern"](validator, pattern, instance, schema)


_Validator = validators.extend(Draft202012Validator, {"pattern": _pattern})


def _validate(instance, schema) -> None:
    _Validator(schema, registry=_REGISTRY, format_checker=FormatChecker()).validate(instance)


def check_catalog() -> None:
    _validate(OURS, _load(_DIR / "catalog_definition.json"))


def check_client_message(message: dict) -> None:
    _validate(message, _load(_DIR / "renderer_to_agent.json"))


def _pointers(value):
    if isinstance(value, dict):
        if "@path" in value:
            yield value["@path"]
        for item in value.values():
            yield from _pointers(item)
    elif isinstance(value, list):
        for item in value:
            yield from _pointers(item)


def _resolve(data, pointer: str) -> None:
    for part in pointer.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        data = data[int(key)] if isinstance(data, list) else data[key]


def check_server_message(message: dict) -> None:
    _validate(message, _load(_DIR / "agent_to_renderer.json"))
    json.dumps(message, allow_nan=False)
    surface = message["createSurface"]  # the only message we send
    assert surface["catalogId"] in CATALOGS

    components = surface["components"]
    ids = [c["id"] for c in components]
    assert len(ids) == len(set(ids)), "duplicate component id"
    assert "root" in ids, "no root component"

    for component in components:
        catalog = CATALOGS[component.get("@catalogId", surface["catalogId"])]
        name = component["component"]
        definition = catalog["components"][name]
        _validate(component, {"$ref": f"{catalog['$id']}#/components/{name}"})
        parts = [definition, *definition.get("allOf", [])]
        known = _COMMON_KEYS | {key for part in parts for key in part.get("properties", {})}
        known |= {"@checks"}
        assert set(component) <= known, f"{name}: unknown {set(component) - known}"
        for child in [component.get("child"), *component.get("children", [])]:
            assert child is None or child in ids, f"{name} points at missing {child}"
        for pointer in _pointers(component):
            _resolve(surface["dataModel"], pointer)  # raises if it leads nowhere
