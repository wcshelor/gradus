# Assistant fine-tuning feasibility (A9)

Status: feasibility assessment only. No training run authorized.

## Demonstrated behavior problems (or lack thereof)

- Deterministic offline suite: 46/46 assistant tests pass with `FakeProvider` (selection, grounding, memory, retrieval, speech safety, difficulty flagging).
- Live LLM path not yet measured; no evidence of persistent failure type beyond generic instruction following.
- Current failures are likely due to missing tool-use calibration and prompt tuning, not model capability — per plan A9, fine-tune only if held-out eval shows persistent problems after prompt/tool improvements.

## Data suitability

- Need reviewed input/output examples (not raw books), split by piece/source/learner scenario to avoid near-duplicate leakage.
- Synthetic scenarios in `experiments/assistant/fixtures.py` provide 30 authored cases; need 30-50 with held-out reserved before tuning.
- No real learner data collected; synthetic histories only. Real data gated by data-handling decisions.

## Recommendation

- Defer fine-tuning. Invest in prompt/tool improvements + held-out evaluation first.
- If later needed, compare same base model, prompts, retrieved context, and evaluation cases; record provider availability/cost/data-use.
- No training run authorized by this assessment.
