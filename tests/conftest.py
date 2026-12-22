"""Every screen any test produces is checked against the official A2UI schemas."""

import pytest

from pantry_agent.core import session
from tests.a2ui_check import apply, check_surface


@pytest.fixture(autouse=True)
def a2ui_messages(monkeypatch):
    sent: list[dict] = []
    surfaces: dict = {}
    transition = session.transition

    def checked(old, new, catalogs, maps):
        messages = transition(old, new, catalogs, maps)
        # A test may start several sessions; each has its own renderer.
        if old and old[1] not in surfaces:
            raise AssertionError(f"update or delete for a surface never created: {old[1]}")
        for message in messages:
            apply(surfaces, message)
        if new:
            check_surface(surfaces[new[1]])
        sent.extend(messages)
        return messages

    monkeypatch.setattr(session, "transition", checked)
    return sent


@pytest.fixture(autouse=True)
def audit_file_in_tmp(monkeypatch, tmp_path):
    """A test that builds the app must not leave an audit file in the project folder."""
    from pathlib import Path

    from pantry_agent.adapters.http import main

    monkeypatch.setattr(
        main,
        "audit_file",
        lambda env: Path(env.get("PANTRY_AUDIT_FILE") or tmp_path / "audit.jsonl"),
    )
