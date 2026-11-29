from fractions import Fraction
from pathlib import Path

from gradus.normalize.schema import DirectionIR, MeasureIR, ScoreIR
from gradus.difficulty_analysis.dynamics.core import _slice_score_to_region
from gradus.temporal.windows import ScoreRegion


def test_wedge_spanning_region_is_included():
    measures = [
        MeasureIR(measure_index=1, measure_number="1", start=Fraction(0), end=Fraction(4)),
        MeasureIR(measure_index=2, measure_number="2", start=Fraction(4), end=Fraction(8)),
    ]
    direction = DirectionIR(
        direction_id="w1",
        kind="wedge",
        value="crescendo",
        start=Fraction(0),
        end=Fraction(8),
        measure_index=1,
        staff=1,
    )
    score = ScoreIR(source_path=Path("x"), measures=measures, directions=[direction])
    region = ScoreRegion(
        score_id="x",
        window_index=0,
        measure_start=2,
        measure_end=2,
        measure_numbers=("2",),
        start_offset=Fraction(4),
        end_offset=Fraction(8),
    )
    sliced = _slice_score_to_region(score, region)
    assert [d.direction_id for d in sliced.directions] == ["w1"]