"""Pedagogy retrieval baseline — lexical search over small authorized corpus.

Two representations: source passages and reviewed strategy cards.
Start with ~10-20 cards covering pilot object families.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SourcePassage:
    doc_id: str
    title: str
    author: str | None
    section: str
    page: str | None
    text: str
    provenance: str  # e.g., "Book p. 42, PDF p. 45"


@dataclass(frozen=True, slots=True)
class StrategyCard:
    card_id: str
    goal: str
    applicable_object_families: tuple[str, ...]
    prerequisites: tuple[str, ...]
    constraints: tuple[str, ...]
    steps: tuple[str, ...]
    source_passage_ids: tuple[str, ...]
    review_status: str  # reviewed|draft


# Small illustrative corpus — NOT claimed as externally validated; clearly labeled
ILLUSTRATIVE_PASSAGES: list[SourcePassage] = [
    SourcePassage(doc_id="ST-001", title="Example Keyboard Method", author="Synthetic Author", section="Ch.2 Scales", page="p. 12", text="For scalar runs, isolate small groups of 4-5 notes, practice slowly with even rhythm, then reconnect.", provenance="Synthetic Example p.12"),
    SourcePassage(doc_id="ST-002", title="Example Keyboard Method", author="Synthetic Author", section="Ch.3 Arpeggios", page="p. 27", text="Broken-chord accompaniments benefit from blocking the harmony, then rolling evenly.", provenance="Synthetic Example p.27"),
    SourcePassage(doc_id="ST-003", title="Example Keyboard Method", author="Synthetic Author", section="Ch.4 Voicing", page="p. 34", text="Voicing melody over accompaniment: play melody alone, then ghost the accompaniment.", provenance="Synthetic Example p.34"),
]

ILLUSTRATIVE_CARDS: list[StrategyCard] = [
    StrategyCard(card_id="card_scalar", goal="Evenness in scalar runs", applicable_object_families=("ascending_scalar_run", "descending_scalar_run", "stepwise_melody"), prerequisites=("basic fingering",), constraints=("slow tempo first",), steps=("Group 4-5 notes", "Slow even rhythm", "Reconnect"), source_passage_ids=("ST-001",), review_status="draft"),
    StrategyCard(card_id="card_arpeggio", goal="Fluid arpeggios", applicable_object_families=("arpeggiated_accompaniment", "broken_chord_accompaniment"), prerequisites=(), constraints=(), steps=("Block harmony", "Roll evenly", "Restore context"), source_passage_ids=("ST-002",), review_status="draft"),
    StrategyCard(card_id="card_voicing", goal="Balance melody over accompaniment", applicable_object_families=("melody_with_accompaniment", "melody_voicing_over_accompaniment"), prerequisites=(), constraints=(), steps=("Melody alone", "Ghost accompaniment", "Layered rebuild"), source_passage_ids=("ST-003",), review_status="draft"),
]


class KnowledgeRetriever:
    def __init__(self, passages: list[SourcePassage] | None = None, cards: list[StrategyCard] | None = None) -> None:
        self.passages = passages if passages is not None else list(ILLUSTRATIVE_PASSAGES)
        self.cards = cards if cards is not None else list(ILLUSTRATIVE_CARDS)

    def search(self, query: str, max_results: int = 5) -> list[dict]:
        q = query.lower()
        scored: list[tuple[int, SourcePassage]] = []
        for p in self.passages:
            score = 0
            for tok in re.findall(r"\w+", q):
                if tok in p.text.lower() or tok in p.section.lower() or tok in p.title.lower():
                    score += 1
            if score > 0:
                scored.append((score, p))
        scored.sort(key=lambda x: -x[0])
        # Also match cards
        card_results = []
        for c in self.cards:
            if any(tok in " ".join(c.applicable_object_families).lower() or tok in c.goal.lower() for tok in re.findall(r"\w+", q)):
                card_results.append(c)
        out: list[dict] = []
        for _, p in scored[:max_results]:
            out.append({"kind": "passage", "doc_id": p.doc_id, "section": p.section, "page": p.page, "text": p.text, "provenance": p.provenance})
        for c in card_results[:max_results]:
            out.append({"kind": "strategy_card", "card_id": c.card_id, "goal": c.goal, "applicable_families": list(c.applicable_object_families), "steps": list(c.steps), "review_status": c.review_status, "source_passage_ids": list(c.source_passage_ids), "provenance": "illustrative — not externally validated"})
        if not out:
            # Return empty but indicate no invented citation
            return []
        return out[:max_results]
