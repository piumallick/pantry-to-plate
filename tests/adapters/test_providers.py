import json

import httpx
import pytest

from pantry_agent.adapters.gateway.client import GatewayChat
from pantry_agent.adapters.gateway.providers import FallbackChat, chat_from_env, with_env_file
from pantry_agent.adapters.http.main import uses_real_model
from pantry_agent.core.model import ModelError

LIVE = {
    "LLM_MODE": "live",
    "OPENAI_API_KEY": "test-key",
    "SMALL_MODEL_PRIMARY": "small",
    "FRONTIER_MODEL_PRIMARY": "big",
}


class Fails:
    def complete(self, tier, system, user, image=None):
        raise ModelError("down")


class Answers:
    def complete(self, tier, system, user, image=None):
        return "backup"


def test_backup_answers_when_the_primary_fails():
    assert FallbackChat(Fails(), Answers()).complete("fast", "s", "u") == "backup"


def test_backup_is_used_only_with_its_key():
    assert isinstance(chat_from_env(LIVE), GatewayChat)
    both = LIVE | {
        "ANTHROPIC_API_KEY": "other-key",
        "SMALL_MODEL_BACKUP": "small",
        "FRONTIER_MODEL_BACKUP": "big",
    }
    assert isinstance(chat_from_env(both), FallbackChat)


def test_live_mode_names_what_is_missing():
    with pytest.raises(ModelError, match="OPENAI_API_KEY"):
        chat_from_env(LIVE | {"OPENAI_API_KEY": ""})


def test_newer_openai_limit_field_is_sent():
    sent = {}

    def reply(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    chat = GatewayChat(
        "https://example.test",
        "t",
        {"fast": "m"},
        limit_field="max_completion_tokens",
        transport=httpx.MockTransport(reply),
    )
    assert chat.complete("fast", "s", "u") == "ok"
    assert "max_completion_tokens" in sent and "max_tokens" not in sent


def test_env_file_gives_only_model_settings_and_never_overrides(tmp_path):
    path = tmp_path / ".env"
    path.write_text("LLM_MODE=live\nOPENAI_API_KEY='abc'\nPANTRY_GATEWAY_URL=https://x\n")
    assert with_env_file({"LLM_MODE": "fake"}, path) == {
        "LLM_MODE": "fake",
        "OPENAI_API_KEY": "abc",
    }


def test_which_model_runs():
    assert not uses_real_model({"PANTRY_DEV": "1"})
    assert not uses_real_model({"PANTRY_DEV": "1", "LLM_MODE": "fake"})
    assert uses_real_model({"PANTRY_DEV": "1", "LLM_MODE": "live"})
    assert uses_real_model({})
