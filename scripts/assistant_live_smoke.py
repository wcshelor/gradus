"""Live provider smoke test — uses configured credentials; never prints secrets."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.factory import get_provider
from gradus.assistant.score_registry import ScoreRegistry
from gradus.learner_context.store import LearnerStore
from gradus.learner_context.difficulty_store import DifficultyStore
from experiments.assistant.fixtures import fixture_clean_two_measures

from gradus.assistant.selection_resolver import resolve_selection
from gradus.assistant.contracts import SelectionRequest


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--text", default="Look at measures 11-12. What patterns are there?")
    p.add_argument("--provider", default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--base-url", default=None)
    args = p.parse_args()

    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    store = LearnerStore("artifacts/runs/assistant/smoke_learner.db")
    dstore = DifficultyStore("artifacts/runs/assistant/smoke_learner.db")
    provider = get_provider(args.provider, model=args.model, base_url=args.base_url)
    orch = Orchestrator(provider, reg, learner_store=store, difficulty_store=dstore)
    req = AssistantRequest(request_id="smoke_1", session_id="smoke", text=args.text, score_revision=rev.revision)
    resp = orch.handle(req, score)
    print(json.dumps(resp.to_dict(), indent=2))
    # sanity: selection handle resolution not printed with secrets
    print("provider:", provider.__class__.__name__)
    print("mutations:", [m.kind for m in resp.mutation_receipts])


if __name__ == "__main__":
    main()
