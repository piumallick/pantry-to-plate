"""Check messages against the official A2UI 1.0 schemas (tests/a2ui_v1_0/).

The message schema only checks each component's envelope, so components are also
checked against their catalog, and the rules the spec states in prose are checked here.
"""

from __future__ import annotations

import copy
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


def _pointers(value, scope):
    if isinstance(value, dict):
        if "@path" in value:
            path = value["@path"]
            yield path if path.startswith("/") else f"{scope}/{path}"
        for item in value.values():
            yield from _pointers(item, scope)
    elif isinstance(value, list):
        for item in value:
            yield from _pointers(item, scope)


def _calls(value):
    if isinstance(value, dict):
        if "@call" in value:
            yield value
        for item in value.values():
            yield from _calls(item)
    elif isinstance(value, list):
        for item in value:
            yield from _calls(item)


def _resolve(data, pointer: str):
    for part in pointer.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def check_surface(surface: dict) -> None:
    """A whole surface as the renderer holds it, after any updates."""
    assert surface["catalogId"] in CATALOGS
    components = surface["components"]
    by_id = {c["id"]: c for c in components}
    assert len(by_id) == len(components), "duplicate component id"
    assert "root" in by_id, "no root component"

    for component in components:
        catalog = CATALOGS[component.get("@catalogId", surface["catalogId"])]
        name = component["component"]
        definition = catalog["components"][name]
        _validate(component, {"$ref": f"{catalog['$id']}#/components/{name}"})
        parts = [definition, *definition.get("allOf", [])]
        known = _COMMON_KEYS | {key for part in parts for key in part.get("properties", {})}
        if any("Checkable" in part.get("$ref", "") for part in parts):
            known |= {"@checks"}
        assert set(component) <= known, f"{name}: unknown {set(component) - known}"
        for call in _calls(component):
            owner = CATALOGS[call.get("catalogId", surface["catalogId"])]
            schema = {"$ref": f"{owner['$id']}#/functions/{call['@call']}"}
            _validate({k: v for k, v in call.items() if k != "catalogId"}, schema)

    seen = set()

    def walk(component_id: str, scope: str) -> None:
        assert component_id in by_id, f"points at missing {component_id}"
        seen.add(component_id)
        component = by_id[component_id]
        for pointer in _pointers({k: v for k, v in component.items() if k != "children"}, scope):
            _resolve(surface["dataModel"], pointer)  # raises if it leads nowhere
        children = component.get("children", [])
        if isinstance(children, dict):  # a template, drawn once per list item
            path = children["path"]
            path = path if path.startswith("/") else f"{scope}/{path}"
            assert children["componentId"] in by_id
            for i in range(len(_resolve(surface["dataModel"], path))):
                walk(children["componentId"], f"{path}/{i}")
        else:
            for child in children:
                walk(child, scope)
        for key in ("child", "trigger", "content"):
            if key in component:
                walk(component[key], scope)

    walk("root", "")


def apply(surfaces: dict, message: dict) -> None:
    """Do what a renderer would with a message, refusing what it should refuse."""
    _validate(message, _load(_DIR / "agent_to_renderer.json"))
    json.dumps(message, allow_nan=False)
    if "createSurface" in message:
        surface = copy.deepcopy(message["createSurface"])
        assert surface["surfaceId"] not in surfaces, "surface already exists"
        ids = [c["id"] for c in surface["components"]]
        assert len(ids) == len(set(ids)), "duplicate component id"
        surfaces[surface["surfaceId"]] = surface
    elif "deleteSurface" in message:
        surfaces.pop(message["deleteSurface"]["surfaceId"], None)
        return
    elif "updateComponents" in message:
        change = message["updateComponents"]
        surface = surfaces[change["surfaceId"]]
        by_id = {c["id"]: c for c in surface["components"]}
        by_id |= {c["id"]: copy.deepcopy(c) for c in change["components"]}
        surface["components"] = list(by_id.values())
    else:
        change = message["updateDataModel"]
        surface = surfaces[change["surfaceId"]]
        *parents, last = change["path"].split("/")[1:]
        target = _resolve(surface["dataModel"], "/".join(["", *parents]))
        if change["value"] is None:
            target.pop(last, None)
        else:
            target[last] = copy.deepcopy(change["value"])


def check_server_message(message: dict) -> None:
    """A createSurface on its own."""
    surfaces: dict = {}
    apply(surfaces, message)
    check_surface(message["createSurface"])
