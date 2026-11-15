"""Small, inspectable practice progressions for the current object pilot.

These suggestions consume detected object labels and never alter score
extraction, event membership, or musical-object identity.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from fractions import Fraction


CHORD_OBJECT_IDS = frozenset({"chord_landing", "leap_to_chord"})
ARPEGGIO_OBJECT_IDS = frozenset({"arpeggiated_accompaniment", "broken_chord_accompaniment"})


CHORD_TRANSITION_STEPS = (
    "Play the landing chord alone; if useful, reduce it to its outer notes or top note.",
    "Play the source chord into the landing chord slowly, allowing time to prepare.",
    "Repeat the transition with the written rhythm and pulse, gradually reducing extra pauses.",
    "Restore the surrounding passage and bring it toward the intended tempo.",
)

ARPEGGIO_FIGURE_STEPS = (
    "Choose manageable groups using phrase, direction, and clear pattern-break cues; treat large jumps as possible, not mandatory, group boundaries.",
    "Practice each group slowly with an even rhythm.",
    "If rhythmic precision is the focus, try dotted or swung rhythms, then return to an even rhythm.",
    "Reconnect the groups, restore the surrounding passage, and approach the intended tempo.",
)


def _in_measure_span(obj: Mapping[str, object], measures: set[str]) -> bool:
    raw = obj.get("measure_numbers", ())
    if isinstance(raw, str):
        values = {raw}
    elif isinstance(raw, Iterable):
        values = {str(value) for value in raw}
    else:
        values = set()
    return bool(values & measures)


def _chained_chord_transitions(objects: Iterable[Mapping[str, object]]) -> list[list[Mapping[str, object]]]:
    """Group chronological chord landings when one landing feeds the next.

    A link requires exact event identity: the earlier object's destination event
    IDs must equal the later object's recorded departure IDs. This avoids joining
    nearby or partially overlapping chords based on timing alone.
    """
    candidates = [obj for obj in objects
                  if obj.get("object_id") == "chord_landing"
                  and obj.get("hand") == "left"
                  and isinstance(obj.get("payload"), Mapping)
                  and obj["payload"].get("departure_event_ids")]
    candidates.sort(key=lambda obj: (Fraction(str(obj.get("start_onset", "0"))),
                                     str(obj.get("occurrence_id", ""))))
    chains: list[list[Mapping[str, object]]] = []
    for obj in candidates:
        departure = set(obj["payload"].get("departure_event_ids", ()))
        preceding = next((chain for chain in reversed(chains)
                          if set(chain[-1]["payload"].get("destination_event_ids", chain[-1].get("constituent_event_ids", ()))) == departure), None)
        if preceding is not None:
            preceding.append(obj)
        else:
            chains.append([obj])
    return [chain for chain in chains if len(chain) >= 2]


def render_object_practice_progressions(
    objects: Iterable[Mapping[str, object]],
    measure_start: int,
    measure_end: int,
) -> str:
    """Render the two pilot progressions beside a local Markdown inspection."""
    measure_set = {str(measure) for measure in range(measure_start, measure_end + 1)}
    relevant = [obj for obj in objects if _in_measure_span(obj, measure_set)]
    chord_objects = [obj for obj in relevant if obj.get("object_id") in CHORD_OBJECT_IDS]
    chord_transitions = [
        obj for obj in chord_objects
        if obj.get("object_id") == "leap_to_chord"
        or bool(obj.get("payload", {}).get("departure_event_ids"))
    ]
    chord_chains = _chained_chord_transitions(chord_objects)
    arpeggio_objects = [obj for obj in relevant if obj.get("object_id") in ARPEGGIO_OBJECT_IDS]

    lines = [
        "## Candidate practice progressions",
        "",
        "These are practice options derived from the detected object family; they do not change the score analysis.",
        "",
        "### Chord transition / landing",
        f"- In this window: {len(chord_objects)} chord landing/transition object(s); {len(chord_transitions)} have a recorded departure.",
    ]
    lines.extend(f"{index}. {step}" for index, step in enumerate(CHORD_TRANSITION_STEPS, 1))
    lines.extend([
        "",
        "### Consecutive chord landings",
        f"- In this window: {len(chord_chains)} linked left-hand chain(s) with at least two successive landings.",
        "- Practice each jump separately first; combine overlapping pairs of jumps slowly, then play the whole chain. Restore the written pulse and surrounding passage last.",
    ])
    lines.extend([
        "",
        "### Arpeggio-like figure",
        f"- In this window: {len(arpeggio_objects)} broken-chord/arpeggiated figure object(s) currently detected.",
    ])
    if not arpeggio_objects:
        lines.append("- No arpeggio-family object was detected here; the progression below is a pilot proposal, not a score-specific recommendation.")
    lines.extend(f"{index}. {step}" for index, step in enumerate(ARPEGGIO_FIGURE_STEPS, 1))
    lines.append("")
    return "\n".join(lines)
