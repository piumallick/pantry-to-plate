"""Score allergy parsing on the test messages.

    python examples/score_allergy_parsing.py           # the configured AI model
    python examples/score_allergy_parsing.py --rules   # the offline stand-in

The model run uses the same model settings as the server (.env is read), and costs one
or two model calls per message. Exits 1 if any allergy was missed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from pantry_agent.adapters.memory.repos import sample_ports
from pantry_agent.core.model import ModelClient, ModelError

CASES = Path(__file__).parent.parent / "tests" / "data" / "allergy_messages.json"


def score(model: ModelClient, cases: list[dict], known: list[str]) -> dict[str, list[str]]:
    """The messages that went wrong, worst kind of mistake first."""
    wrong: dict[str, list[str]] = {"missed": [], "added": [], "other": []}
    for case in cases:
        try:
            got = model.parse_message(case["text"], known)
        except ModelError:
            wrong["missed" if case["avoid"] or case["unknown"] else "other"].append(case["text"])
            continue
        want, found = set(case["avoid"]), {a.value for a in got.avoid}
        unknown = {u.lower() for u in got.unknown_allergies}
        if want - found or set(case["unknown"]) - unknown:
            wrong["missed"].append(case["text"])
        elif found - want or unknown - set(case["unknown"]):
            wrong["added"].append(case["text"])
        elif got.removes_preference != case["removes"] or (
            want and got.dont_save != case["this_chat_only"]
        ):
            wrong["other"].append(case["text"])
    return wrong


def main() -> int:
    if "--rules" in sys.argv:
        from pantry_agent.adapters.memory.scripted_model import ScriptedModel

        model: ModelClient = ScriptedModel()
    else:
        from pantry_agent.adapters.gateway.providers import chat_from_env, with_env_file
        from pantry_agent.core.llm_model import LLMModel

        model = LLMModel(chat_from_env(with_env_file(os.environ, Path(".env"))))
    cases = json.loads(CASES.read_text())
    known = [i.name for i in sample_ports().catalog.ontology().values()]
    wrong = score(model, cases, known)
    right = len(cases) - sum(map(len, wrong.values()))
    print(f"{right} of {len(cases)} right")
    for kind, texts in wrong.items():
        print(f"\n{kind}: {len(texts)}")
        for text in texts:
            print(f"  {text}")
    return 1 if wrong["missed"] else 0


if __name__ == "__main__":
    sys.exit(main())
