"""Personalized practice proposals with applicability checks.

Separates score evidence, learner reports, sourced claims, adaptations.
Unsupported advice abstains or qualifies. Keeps rule baseline comparison.
"""
from __future__ import annotations

from typing import Any

from gradus.assistant.contracts import AnalysisView
from gradus.knowledge.retriever import KnowledgeRetriever
from gradus.pedagogy.object_practice import render_object_practice_progressions


def build_practice_proposal(
    view: AnalysisView,
    learner_records: list[dict[str, Any]],
    retriever: KnowledgeRetriever | None,
    *,
    query: str = "practice",
) -> dict[str, Any]:
    # 1. Detected objects already in view
    objects = list(view.objects)
    # 2. Form retrieval query using musical concept, goal, constraints — not entire history
    concepts = {o.catalog_id for o in objects}
    # Retrieve
    retrieved = []
    if retriever is not None:
        q_terms = " ".join(sorted(concepts)[:3]) or query
        # Include learner goal if present
        for rec in learner_records[:2]:
            if rec.get("kind") == "goal":
                q_terms += " " + rec.get("verbatim_text", "")[:50]
        retrieved = retriever.search(q_terms, max_results=5)

    # 3. Evaluate applicability
    # Each strategy card applicable only if its families intersect concepts
    applicable: list[dict] = []
    inapplicable: list[dict] = []
    has_conflict = False
    for r in retrieved:
        if r.get("kind") != "strategy_card":
            continue
        fams = set(r.get("applicable_families", []))
        if fams & concepts:
            applicable.append(r)
        else:
            inapplicable.append(r)
    # Detect conflicting advice (two applicable with different goals for same family could conflict)
    if len(applicable) > 1 and len({a["goal"] for a in applicable}) > 1:
        has_conflict = True  # illustrative

    # 4. Produce proposal linked to ids, with citations
    proposal_parts: list[str] = []
    citations: list[str] = []
    adaptations: list[str] = []

    if not objects:
        proposal_parts.append("No specific musical object detected in this selection — general slow practice with attention to pulse is proposed (no object-specific citation).")
        # No citation
        proposal_parts.append("Status: unsourced adaptation — no object evidence to ground a specific strategy.")
    else:
        for o in objects[:2]:
            proposal_parts.append(f"Score fact: {o.label} ({o.catalog_id}) at m.{','.join(o.measure_numbers)} with events {','.join(o.constituent_event_ids[:2])} [occurrence {o.occurrence_id}]")
        # Add actionable follow-up
        proposal_parts.append("Did isolating that arrival help? (self-reported feedback, not measured progress)")

    # Sourced claims
    for r in retrieved:
        if r.get("kind") == "passage":
            citations.append(f"{r.get('provenance')} — '{r.get('text')[:80]}'")
            proposal_parts.append(f"Sourced claim from {r.get('doc_id')} {r.get('section')} {r.get('page')}: {r.get('text')[:120]}")
        elif r.get("kind") == "strategy_card" and r in applicable:
            citations.append(f"Card {r.get('card_id')} ({r.get('review_status')})")
            proposal_parts.append(f"Strategy card {r.get('card_id')} — goal: {r.get('goal')} steps: {'; '.join(r.get('steps', [])[:2])}")
        elif r.get("kind") == "strategy_card" and r in inapplicable:
            proposal_parts.append(f"Not applicable: card {r.get('card_id')} requires {r.get('applicable_families')} but detected {sorted(concepts)}")

    # Adaptations are unsourced proposals when no retrieved evidence
    if not retrieved:
        adaptations.append("General suggestion (unsourced): practice slowly, isolate hands if needed — no pedagogy source matched, status qualified.")
        proposal_parts.append(adaptations[-1])

    # Conflicting advice qualification
    if has_conflict:
        proposal_parts.append("Note: conflicting strategies retrieved — applicability requires human judgment; do not automatically merge.")

    # Learner report integration — keep distinct
    learner_notes: list[str] = []
    for rec in learner_records[:3]:
        if rec.get("kind") in ("report", "preference", "goal"):
            learner_notes.append(f"Learner {rec['kind']}: '{rec['verbatim_text']}' [record {rec['id']}] — self-report, not measured ability")

    # Baseline comparison via rule-based progressions
    # Render baseline for measure range in view
    try:
        start_label = view.resolved_selection.canonical_measure_ids[0]
        end_label = view.resolved_selection.canonical_measure_ids[-1]
        m_start = int(start_label) if start_label.isdigit() else 1
        m_end = int(end_label) if end_label.isdigit() else m_start
        baseline = render_object_practice_progressions(
            [{"object_id": o.catalog_id, "occurrence_id": o.occurrence_id, "hand": None, "payload": o.payload, "measure_numbers": list(o.measure_numbers), "constituent_event_ids": list(o.constituent_event_ids), "start_onset": str(o.start)} for o in objects],
            measure_start=m_start, measure_end=m_end,
        )
    except Exception:
        baseline = "Baseline pilot progressions unavailable."

    # Unsupported advice handling: if no applicable card and objects require specific card family absent, abstain
    if objects and not applicable and retrieved:
        proposal_parts.append("No applicable strategy card for detected objects — abstaining from specific sourced recommendation; general practice offered with qualification.")

    return {
        "proposal": "\n".join(proposal_parts),
        "citations": citations,
        "learner_notes": learner_notes,
        "adaptations": adaptations,
        "applicable_cards": applicable,
        "inapplicable_cards": inapplicable,
        "baseline": baseline,
        "has_conflict": has_conflict,
        "retrieved": retrieved,
    }
