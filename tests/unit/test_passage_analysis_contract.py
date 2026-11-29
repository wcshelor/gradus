from fractions import Fraction

from gradus.assistant.analysis_adapter import build_analysis_view
from gradus.assistant.contracts import AnalysisView
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.selection_resolver import resolve_selection
from gradus.assistant.contracts import SelectionRequest
from experiments.assistant.fixtures import fixture_clean_two_measures


def test_passage_view_keeps_graph_context_objects_revision_aligned():
    score = fixture_clean_two_measures()
    reg = ScoreRegistry()
    rev = reg.register(score)
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase="measures 11 through 12", measure_labels=("11", "12")))
    view = build_analysis_view(score, sel, reg)
    assert isinstance(view, AnalysisView)
    assert view.score_revision == rev.revision
    assert view.analysis_run_id
    assert view.context_window_start <= view.resolved_selection.start
    assert view.context_window_end >= view.resolved_selection.end
    # context evidence present as list of dicts
    assert isinstance(view.context_evidence, tuple)
    # provenance present
    assert view.provenance
    # direct/temporal/context refs align with objects
    assert len(view.temporal_overlap_refs) == len(view.objects)
    # serialization round trip preserves new fields
    rt = AnalysisView.from_dict(view.to_dict())
    assert rt.context_evidence == view.context_evidence
    assert rt.priority_reasons == view.priority_reasons


def test_passage_analysis_aliases_importable():
    import gradus.passage_analysis as pa
    import gradus.assistant.passage_analysis as apa
    assert pa.build_passage_analysis is not None
    assert apa.build_passage_analysis_view is not None