from pathlib import Path

from gradus.assistant.piece_catalog import PieceCatalog


def test_piece_library_lists_reference_pieces():
    catalog = PieceCatalog()
    pieces = catalog.list_pieces()
    assert len(pieces) >= 1
    assert all("piece_id" in piece and "title" in piece for piece in pieces)


def test_add_uploaded_piece_then_analyze():
    catalog = PieceCatalog(cache_dir="artifacts/_scratch/pytest/piece_library_pieces")
    source = Path("data/scores/reference/chopin_prelude-e-minor-op-28-no-4.musicxml")
    record = catalog.add_uploaded("uploaded_prelude.musicxml", source.read_bytes())
    assert record.measure_count > 0
    assert record.revision is not None
    assert any(piece["piece_id"] == record.piece_id for piece in catalog.list_pieces())

    analyzed = catalog.preanalyze(record.piece_id)
    assert analyzed.bundle is not None
    assert analyzed.revision == record.revision


def test_add_uploaded_rejects_bad_file():
    catalog = PieceCatalog(cache_dir="artifacts/_scratch/pytest/piece_library_pieces")
    try:
        catalog.add_uploaded("bad.musicxml", b"<not xml>")
    except Exception as exc:
        assert "malformed" in str(exc).lower() or "musicxml" in str(exc).lower()
    else:
        raise AssertionError("expected upload parsing to fail")