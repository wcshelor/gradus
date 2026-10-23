# Generated evidence and review outputs

All retained Gradus outputs live inside this repository. Being inside the
repository does not mean being committed to Git.

- `score_understanding/reviews/<piece_span>/`: current selectable passage/unit
  review pages, machine payloads and notation snippets.
- `score_understanding/semantic_breakdown/`: detailed semantic inspection reports.
- `score_understanding/visual_checks/`: manual review evidence.
- `<experiment>/`: existing corpus exports and research evidence, preserved.
- `runs/`: ignored ad hoc analyses and experiments; use a meaningful run name.
- `_scratch/`: ignored disposable intermediate and automated test files.
- `retired/`: previously archived evidence, retained for provenance.

Track small, intentional reference evidence when it is legally redistributable.
Bulk exports, local trials, scratch and timestamps are ignored according to
`.gitignore`. Existing tracked evidence is not silently removed by migration.
Each reference review contains `index.html`, `chunks.json` (historical filename,
now including native passages/units), `review.md` and `snippets/`.

Regenerate reviews from the root:

```bash
python scripts/review_score_understanding.py --all-clair
```

Use `scripts/clair_de_lune_review_manifest.json` for the reference spans.
The latest reference review index is [score understanding](score_understanding/README.md).
Historical outputs may still embed original paths; those fields record the run
that produced them, not current defaults. Restricted inputs and outputs retain
their licensing boundaries even when locally generated.
