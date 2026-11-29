from pathlib import Path

from gradus.io.musicxml import load_musicxml_document
from gradus.normalize.converters import build_score_ir
from gradus.assistant.score_registry import ScoreRegistry
from gradus.assistant.selection_resolver import resolve_selection
from gradus.assistant.contracts import SelectionRequest
from gradus.assistant.analysis_adapter import build_analysis_view


def _score():
    doc = load_musicxml_document(Path(__file__).resolve().parents[2] / "data/scores/reference/debussy_clair-de-lune.musicxml")
    return build_score_ir(doc)


def _view(measures):
    score = _score()
    reg = ScoreRegistry()
    rev = reg.register(score)
    sel = resolve_selection(score, rev.revision, SelectionRequest(original_phrase=f"measures {measures[0]}-{measures[-1]}", measure_labels=(str(measures[0]), str(measures[-1]))))
    return build_analysis_view(score, sel, reg), score


def test_clair_26_27_builds_view():
    view, _ = _view([26, 27])
    assert view.score_revision
    assert isinstance(view.objects, tuple)
    # objects should preserve occurrence ids
    for o in view.objects:
        assert o.occurrence_id


def test_clair_35_40_builds_view():
    view, _ = _view([35, 40])
    assert view.score_revision
    assert view.context_window_start <= view.resolved_selection.start


def test_clair_65_67_builds_view():
    view, _ = _view([65, 67])
    assert view.score_revision
    # m.66 accompaniment-only vs m.67 melody entry distinction: at least view builds
    assert isinstance(view.objects, tuple)