from fractions import Fraction

from gradus.assistant.contracts import SelectionRequest
from gradus.assistant.selection_resolver import resolve_selection
from gradus.assistant.analysis_adapter import build_analysis_view
from gradus.assistant.score_registry import ScoreRegistry
from gradus.knowledge.retriever import KnowledgeRetriever
from gradus.assistant.practice_proposal import build_practice_proposal
from experiments.assistant.fixtures import fixture_clean_two_measures, fixture_empty


def test_retrieval_with_absent_evidence_no_invented_citation():
    retr = KnowledgeRetriever()
    res = retr.search("unknown technique xyz", max_results=5)
    assert res == []  # no invented citation


def test_retrieval_correct_provenance():
    retr = KnowledgeRetriever()
    res = retr.search("scalar run", max_results=5)
    assert any(r.get("provenance") for r in res)
    for r in res:
        if r.get("kind") == "passage":
            assert "p." in r.get("provenance") or "p" in r.get("page", "")
            assert r.get("doc_id") and r.get("section")


def test_retrieval_conflicting_passages_qualified():
    # Provide two cards with same family but different goals to simulate conflict
    from gradus.knowledge.retriever import StrategyCard, SourcePassage
    passages = [
        SourcePassage(doc_id="ST-001", title="T", author="A", section="Ch.1", page="p.1", text="For scales do X", provenance="p.1"),
        SourcePassage(doc_id="ST-002", title="T", author="A", section="Ch.2", page="p.2", text="For scales do Y opposite", provenance="p.2"),
    ]
    cards = [
        StrategyCard(card_id="c1", goal="Evenness", applicable_object_families=("ascending_scalar_run",), prerequisites=(), constraints=(), steps=("Step X",), source_passage_ids=("ST-001",), review_status="draft"),
        StrategyCard(card_id="c2", goal="Speed", applicable_object_families=("ascending_scalar_run",), prerequisites=(), constraints=(), steps=("Step Y",), source_passage_ids=("ST-002",), review_status="draft"),
    ]
    retr = KnowledgeRetriever(passages=passages, cards=cards)
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    assert not isinstance(sel, str) and hasattr(sel, "selection_handle")
    view = build_analysis_view(score, sel, reg)
    proposal = build_practice_proposal(view, [], retr, query="ascending_scalar_run")
    # Should detect conflict and qualify
    assert proposal["has_conflict"] is True or "conflicting" in proposal["proposal"].lower()


def test_practice_proposal_separates_claim_kinds():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    view = build_analysis_view(score, sel, reg)
    retr = KnowledgeRetriever()
    learner_records = [{"id":"rec_1","kind":"report","verbatim_text":"my left hand keeps missing this leap","normalized_value":None}]
    proposal = build_practice_proposal(view, learner_records, retr)
    # Every proposal separates score evidence, reports, sourced claims and adaptations
    assert "Score fact" in proposal["proposal"]
    assert any("Learner" in n for n in proposal["learner_notes"])
    assert proposal["citations"] or proposal["adaptations"] or proposal["applicable_cards"]
    # Should contain learner note distinct from score fact
    assert "self-report" in proposal["learner_notes"][0]


def test_unsupported_advice_abstains_or_qualifies():
    score = fixture_empty()
    reg = ScoreRegistry()
    rev = reg.register(score)
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 1 through 2", measure_labels=("1","2")))
    view = build_analysis_view(score, sel, reg)
    retr = KnowledgeRetriever()
    proposal = build_practice_proposal(view, [], retr)
    # No objects, so should contain unsourced adaptation qualified or general suggestion
    assert "No specific musical object" in proposal["proposal"] or "unsourced" in proposal["proposal"].lower()


def test_no_invented_citation_when_no_retrieval():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11","12")))
    view = build_analysis_view(score, sel, reg)
    # Empty retriever
    retr = KnowledgeRetriever(passages=[], cards=[])
    proposal = build_practice_proposal(view, [], retr)
    assert proposal["citations"] == []
    assert proposal["adaptations"]  # general suggestion with status clear
    assert "unsourced" in proposal["proposal"].lower() or "no pedagogy" in proposal["proposal"].lower() or "General suggestion" in proposal["proposal"]
