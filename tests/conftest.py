"""Every screen any test produces is checked against the official A2UI schemas."""

import pytest

from pantry_agent.core import session
from tests.a2ui_check import check_server_message


@pytest.fixture(autouse=True)
def a2ui_messages(monkeypatch):
    sent: list[dict] = []
    compose = session.compose

    def checked(screen, surface_id):
        messages = compose(screen, surface_id)
        for message in messages:
            check_server_message(message)
        sent.extend(messages)
        return messages

    monkeypatch.setattr(session, "compose", checked)
    return sent
