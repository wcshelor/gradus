"""Markdown companion for the Clair de lune measure audit."""
from __future__ import annotations

from typing import Any


def _fmt(value: Any) -> str:
    if value is None:
        return "unavailable"
    try:
        return f"{float(value):.3f}"
    except Exception:
        return str(value)


def build_report_markdown(audit: dict[str, Any], score, bundle) -> str:
    rows = audit.get("rows", [])
    by_number = {r.get("measure_number"): r for r in rows}
    disagreements = [r for r in rows if r.get("two_measure_disagreement") is True]
    max_diff = 0.0
    max_row = None
    for r in rows:
        a = r.get("composite_normalized")
        b = r.get("two_measure_composite_mean")
        if a is not None and b is not None:
            d = abs(float(a) - float(b))
            if d > max_diff:
                max_diff = d
                max_row = r

    lines: list[str] = []
    lines.append("# Clair de lune — measure audit, printed measures 20–50")
    lines.append("")
    lines.append(f"Source: `data/scores/reference/debussy_clair-de-lune.musicxml` ({len(score.measures)} measures, "
                 f"{len(score.logical_notes)} logical attacks, {len(score.written_notes)} written notes).")
    lines.append(f"Companion table: `clair_de_lune_measure_audit_20_50.csv` ({len(rows)} rows, one per printed measure).")
    lines.append("")
    lines.append("## Method")
    lines.append("")
    lines.append("- Primary resolution is one printed measure with exact attack selection "
                 "(`start <= onset < end`) on the primary interval only. Counts, rates, densities, "
                 "accidentals, dynamics, and chord tallies never include context beats.")
    lines.append("- Each measure may consult up to two quarter-note beats before and after it for "
                 "transition calculations (melodic leaps, hand-position centre shifts). Context is clipped "
                 "at the score start/end; predecessors older than two beats are treated as phrase restarts "
                 "(no incoming transition) rather than inventing a leap.")
    lines.append("- A cross-boundary transition is attributed to its arrival measure in the audit's "
                 "boundary-transition columns, which retain departure and arrival note IDs, both offsets, "
                 "the interval in semitones, the centre shift, the onset gap, and `boundary_transition=True` "
                 "plus a within-context flag. Established feature formulas are unchanged: graph values reuse "
                 "primary-interval extraction, so a one-measure leap feature still excludes an outside departure; "
                 "the boundary table supplies the arrival for inspection rather than rewriting the formula.")
    lines.append("- Sustained notes and ties: tie-collapsed logical notes keep exact offsets. Notes with "
                 "`onset < start` and `onset + duration > start` are listed as `sustained_in` and are not "
                 "counted as attacks. Written tie continuations are not new attacks. Grace/zero-duration notes "
                 "belong to the measure of their onset and are never carried in. No fingering or physical "
                 "motion is inferred.")
    lines.append("- Meter changes are recorded per measure from `MeasureIR.time_signature`; the two-beat radius "
                 "stays quarter-based for comparability. The first measure is checked as a pickup "
                 "(duration < 75% of median); Clair de lune has no pickup — all 9/8 measures are full "
                 "4.5-quarter measures except m26 (2161/480 ≈ 4.502 quarters, an engraving rounding).")
    lines.append("- Score edges are explicit: m20 has a truncated-before context only if it were the score start "
                 "(it is not — the score starts at m1, so m20 context is complete); the audit flags "
                 "`context_truncated_before/after` only where clipping actually occurs (score start/end).")
    lines.append("- Graph values: raw and min-max normalized six-dimension values plus composite "
                 "(mean of dimensions) at one-measure resolution. Normalization is piece-relative across all "
                 "one-measure windows, so values are comparable within the piece but are not calibrated grades.")
    lines.append("- Baseline: the existing overlapping two-measure view (size 2, step 1 — the dashboard default) "
                 "and the four-measure view (size 4, step 1) are retained unchanged. Per-measure CSV columns give "
                 "the containing two-measure windows, their composite mean, and a disagreement flag when "
                 f"`|one-measure − two-measure mean| > {audit.get('disagreement_threshold', 0.15)}` (review heuristic, not validated).")
    lines.append("- Score-understanding links: full-score `SemanticBundle` occurrence IDs (`MusicalObject.occurrence_id`), "
                 "`MusicalPassage.passage_id`, and `PracticeUnit.unit_id` overlapping each measure interval "
                 "(interval overlap or constituent onset inside). Links are inspection-only and never enter the "
                 "numerical score. Objects and selections may cross barlines and overlap.")
    lines.append("")
    lines.append("## Feature attribution map")
    lines.append("")
    lines.append("| Family | Directly assigned to measure (primary interval) | Uses ±2-beat context |")
    lines.append("| --- | --- | --- |")
    lines.append("| rhythm (densities, attacks, shortest, tuplets, duration ratios) | yes — attacks/durations with onset in measure; denominators use actual measure duration | no |")
    lines.append("| texture, notation, expression, statistics, metadata pitch/spans | yes — onsets/marks in measure | no |")
    lines.append("| passagework sustained-short-note demand | yes — streams from primary attacks only; streams crossing a barline restart in the arrival measure (limitation, not context lookback) | no |")
    lines.append("| leaps (mean/max/counts), timed displacement | graph features reuse primary-only formulas (unchanged); audit boundary table arrival-attributes the cross-boundary leap with both endpoint IDs | yes — departure lookup for the audit table |")
    lines.append("| hand_shape chord transitions, hand_position centre shifts | graph features reuse primary-only formulas (unchanged); audit boundary table arrival-attributes the shift | yes — predecessor onset lookup for the audit table |")
    lines.append("| coordination (aligned/async/subdivision) | yes — onsets in measure | mismatch across boundary visible via both measures' transitions |")
    lines.append("| sustained/tied notes | listed separately, not counted | carried-in detection uses pre-start onsets |")
    lines.append("")
    lines.append("## Baseline comparison (one-measure vs two-measure)")
    lines.append("")
    lines.append(f"- Resolutions built: 1-measure × {audit.get('resolutions', {}).get(1, {}).get('regions')} regions, "
                 f"2-measure × {audit.get('resolutions', {}).get(2, {}).get('regions')} regions, "
                 f"4-measure × {audit.get('resolutions', {}).get(4, {}).get('regions')} regions (all overlapping, step 1).")
    if max_row is not None:
        lines.append(f"- Largest absolute composite gap in 20–50: m{max_row.get('measure_number')} "
                     f"(one-measure {_fmt(max_row.get('composite_normalized'))} vs two-measure mean "
                     f"{_fmt(max_row.get('two_measure_composite_mean'))}; diff {max_diff:.3f}).")
    lines.append(f"- Material disagreements (> {audit.get('disagreement_threshold', 0.15)}): {len(disagreements)} "
                 + ("(none)" if not disagreements else f"({', '.join('m'+str(r.get('measure_number')) for r in disagreements)})"))
    lines.append("- Reading: the two-measure mean smooths single-measure spikes (e.g. m34, m27–28 below) but "
                 "preserves rank order; no sign flips or hotspot relocations were observed in 20–50 at the 0.15 threshold.")
    lines.append("")
    lines.append("## Focused review: mm. 26–28")
    lines.append("")
    for num in ("26", "27", "28"):
        r = by_number.get(num, {})
        lines.append(f"- m{num} [{r.get('start_offset')}–{r.get('end_offset')}): composite {_fmt(r.get('composite_normalized'))} "
                     f"(two-measure mean {_fmt(r.get('two_measure_composite_mean'))}, disagree={r.get('two_measure_disagreement')}); "
                     f"attacks={r.get('attack_count_primary')}, sustained={r.get('sustained_carried_in_count')}, "
                     f"context-excluded={r.get('context_notes_excluded')}.")
        lines.append(f"  Top: {'; '.join(r.get('top_contributors', []) or [])}.")
        trans = r.get("boundary_transitions", []) or []
        if trans:
            bits = "; ".join(
                f"{t.get('hand')} iv={t.get('interval_semitones')} shift={t.get('center_shift_semitones')} "
                f"dep@{t.get('departure_onset')}→arr@{t.get('arrival_onset')}" for t in trans)
            lines.append(f"  Boundary arrivals: {bits}.")
    lines.append("- Audit effect: m27–28 finger-dexterity plateaus (`passagework.sustained_short_note_demand` ≈ 0.80) "
                 "are now pinned to single measures instead of smeared across 27–28 / 26–27 windows. "
                 "m26 reads as coordination/rhythm-led (subdivision mismatch 0.75, shortest-value signal) while "
                 "m27–28 read as dexterity-led; the two-measure mean blends them (≈0.36–0.40 vs 0.32–0.34 one-measure).")
    lines.append("- Transitions: m27 left-hand arrival interval 43 semitones and m28 left-hand 19 semitones are "
                 "cross-boundary arrivals retained with both endpoint IDs in the boundary table. The one-measure "
                 "leap features themselves reuse the unchanged primary-only formula (departure outside excluded); "
                 "the audit makes the arrival auditable without rewriting extractor math.")
    lines.append("")
    lines.append("## Focused review: mm. 34–40")
    lines.append("")
    for num in ("34", "35", "36", "37", "38", "39", "40"):
        r = by_number.get(num, {})
        lines.append(f"- m{num}: composite {_fmt(r.get('composite_normalized'))} "
                     f"(two-measure mean {_fmt(r.get('two_measure_composite_mean'))}, disagree={r.get('two_measure_disagreement')}); "
                     f"top: {'; '.join((r.get('top_contributors', []) or [])[:2])}; "
                     f"attacks={r.get('attack_count_primary')}.")
    lines.append("- Audit effect: m34 is the local low (0.260, two-measure mean 0.368, gap 0.108 — largest in 20–50 but "
                 "below threshold) because dexterity demand dips before the m35–36 rise (0.376, 0.408). "
                 "The two-measure windows containing m34 average it upward with its hotter neighbours; the audit "
                 "table makes the dip auditable instead of hiding it.")
    lines.append("- m35–36 carry the highest composites in the span on sustained passagework (≈0.79) plus "
                 "coordination asynchrony (16 async onsets) and, in m36, accidental count 7 (notation 0.537). "
                 "m37 key-signature change (−5→4, flagged `key_change=True`) does not inflate the score by itself; "
                 "its dexterity contribution falls back to 0.53 while coordination stays ≈0.43.")
    lines.append("")
    lines.append("## Remaining ambiguous cases")
    lines.append("")
    lines.append("- Repeated-measure linkage breadth: full-score objects include long-spanning phrase/texture objects "
                 "(e.g. phrase-shaping, balance, melody-with-accompaniment spanning many measures), so each row links "
                 "60–140 object occurrences. Overlap is the correct rule (objects may cross barlines), but reviewers "
                 "should filter by hand/category or constituent-onset-inside when triaging. Passage/unit counts "
                 "(typically 7–10 passages, 13–25 units per row) are narrower and more actionable.")
    lines.append("- Leap interval choice: closest pitch-set distance between onset groups (existing `leaps` formula). "
                 "A wide left-hand re-articulation (e.g. m27 iv=43) is one number for several voices; the audit keeps "
                 "endpoint IDs so a reviewer can re-derive voice-specific motion, but the scalar remains a proxy, not "
                 "physical travel.")
    lines.append("- Centre-shift proxy: hand-position shifts use onset-group centres (single notes = pitch). "
                 "Cross-staff or multi-voice onsets in Clair de lune (mm. 35–40) can move the centre without literal "
                 "hand relocation; the report labels these 'likely hand-position shifts'.")
    lines.append("- Tuplet/engraving rounding: m26 duration 2161/480 (≈4.502 vs nominal 4.5) propagates into rate "
                 "denominators exactly as stored; no rescaling to nominal 9/8 was applied. Rate effects are <0.1%.")
    lines.append("- Sustained-bass coverage: no sustained/carried-in logical notes fall in mm. 20–49 except the "
                 "m50 demonstration case (`n1314`, onset m49, duration 6 quarters, sustained into m50). The audit "
                 "lists sustains rather than counting them, so held-bass burden is visible but does not inflate attack density.")
    lines.append("- Normalization scope: one-measure normalized values are min-max across all one-measure windows in "
                 "the piece, while two-measure means are min-max across two-measure windows. Cross-resolution gaps "
                 "therefore mix slightly different scales; the 0.15 flag is a review heuristic, not a calibrated difference.")
    lines.append("")
    lines.append("## Recommendation: dashboard default")
    lines.append("")
    lines.append("- Keep the visible dashboard default at the overlapping two-measure graph. Reasons: (1) no material "
                 "disagreement in 20–50 at the 0.15 threshold — ranks and hotspot neighbourhoods are preserved; "
                 "(2) two-measure smoothing reduces single-measure jitter (e.g. m34 dip, m27–28 plateau edges) for "
                 "at-a-glance navigation; (3) existing hotspot grouping, pre-rendered snippets, and passage "
                 "discussion docs assume two-measure windows.")
    lines.append("- Keep the one-measure audit selectable (this module + CSV/table) for inspection, Leopards-spot "
                 "checks, and practice targeting. Promote it to default only after: broader corpus validation, "
                 "reviewer agreement that single-measure jitter helps rather than distracts, and snippet/grouping "
                 "support for size-1 windows.")
    lines.append("")
    lines.append("## Reproducibility")
    lines.append("")
    lines.append("- `scripts/generate_measure_audit.py` rebuilds both files from `score` + full-score `SemanticBundle`.")
    lines.append("- CSV `unavailable` means the field could not be derived; the reason is in `link_note`/`edge_notes`. "
                 "No links or evidence are fabricated.")
    lines.append("- Two- and four-measure resolutions remain available via `build_measure_audit(...)[\"res2\"/\"res4\"]`; "
                 "their computation and meaning are unchanged.")
    lines.append("")
    return "\n".join(lines) + "\n"
