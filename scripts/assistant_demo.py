"""Headless demo for assistant — reproduces first end-to-end example."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    from scripts._bootstrap import add_repo_root_to_sys_path, ensure_usable_python
except ModuleNotFoundError:
    from _bootstrap import add_repo_root_to_sys_path, ensure_usable_python  # type: ignore

add_repo_root_to_sys_path()
ensure_usable_python()

from gradus.assistant.contracts import AssistantRequest
from gradus.assistant.orchestrator import Orchestrator
from gradus.assistant.providers.fake import FakeProvider
from gradus.assistant.score_registry import ScoreRegistry
from gradus.knowledge.retriever import KnowledgeRetriever
from gradus.learner_context.store import LearnerStore
from gradus.learner_context.difficulty_store import DifficultyStore
from experiments.assistant.fixtures import fixture_clean_two_measures

from gradus.assistant.practice_proposal import build_practice_proposal


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", default="Look at measures 11-12. What patterns are there, and how could I practise them? Remember that I prefer short practice sessions.")
    parser.add_argument("--score", default="clean_11_12")
    parser.add_argument("--server", action="store_true", help="run local web UI")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--provider", default=None, help="fake|openai|anthropic|local (see --help-providers)")
    parser.add_argument("--model", default=None, help="LLM model name (e.g. gpt-4o-mini, claude-3-5-sonnet-20241022, llama3.1)")
    parser.add_argument("--base-url", default=None, help="Override LLM base URL (e.g. http://localhost:11434/v1 for Ollama)")
    parser.add_argument("--help-providers", action="store_true", help="show provider help and exit")
    args = parser.parse_args()

    if args.help_providers:
        from gradus.assistant.providers.factory import provider_help
        print(provider_help())
        return

    if args.server:
        from gradus.app.assistant_server import run_server

        run_server(args.port, provider=args.provider, model=args.model, base_url=args.base_url)
        return

    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    store = LearnerStore("artifacts/runs/assistant/demo_learner.db")
    dstore = DifficultyStore("artifacts/runs/assistant/demo_learner.db")
    retriever = KnowledgeRetriever()
    from gradus.assistant.providers.factory import get_provider
    provider = get_provider(args.provider, model=args.model, base_url=args.base_url)
    print(f"Provider: {provider.__class__.__name__} (use --provider fake|openai|anthropic|local, --help-providers for env)")
    orch = Orchestrator(provider, reg, learner_store=store, retriever=retriever, difficulty_store=dstore)

    # optional override demo: if default text, also show difficulty marking second turn
    texts = [args.text]
    if args.text == "Look at measures 11-12. What patterns are there, and how could I practise them? Remember that I prefer short practice sessions.":
        texts = [args.text, "Mark measures 11-12 as difficult, it's a leap to chord"]

    last_resp = None
    history = []
    for idx, t in enumerate(texts):
        req = AssistantRequest(request_id=f"demo_req_{idx+1}", session_id="demo_sess", text=t, score_revision=rev.revision, user_id="synthetic_user")
        resp = orch.handle(req, score, history=history)
        last_resp = resp
        history.append({"role": "user", "content": t})
        history.append({"role": "assistant", "content": resp.explanation})
        print(f"\n=== Turn {idx+1}: {t[:60]} ===")
        print(json.dumps(resp.to_dict(), indent=2))
        print("\n=== Mutation receipts ===")
        for r in resp.mutation_receipts:
            print(r)
    resp = last_resp  # for proposal below
    # Also show practice proposal
    # Need view: resolve selection for 11-12 explicitly
    from gradus.assistant.contracts import SelectionRequest
    from gradus.assistant.selection_resolver import resolve_selection
    from gradus.assistant.analysis_adapter import build_analysis_view

    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12")))
    if not isinstance(sel, str) and hasattr(sel, "selection_handle"):
        view = build_analysis_view(score, sel, reg)
        proposal = build_practice_proposal(view, store.read("synthetic_user"), retriever)
        print("\n=== Practice proposal ===")
        print(json.dumps(proposal, indent=2)[:3000])
        # Write artifact
        Path("artifacts/runs/assistant").mkdir(parents=True, exist_ok=True)
        Path("artifacts/runs/assistant/demo_output.json").write_text(json.dumps({"response": resp.to_dict(), "proposal": proposal}, indent=2))
        print("\nWrote artifacts/runs/assistant/demo_output.json")



if __name__ == "__main__":
    main()
