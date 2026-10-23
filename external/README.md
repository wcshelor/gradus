# External references

This directory preserves pinned third-party reference repositories and the Yan
reference materials. It is excluded from default test discovery and from the
installed Gradus package.

- `1.1/`: pinned miditoolbox reference submodule.
- `mxl-predict/`: pinned score-prediction reference submodule; local edits preserved.
- `yan-features/`: existing research reference material.

Use `git submodule update --init --recursive` for a fresh clone. The submodule
paths are now root-relative; their logical section names in `.gitmodules` retain
historical registration identities so local configuration remains compatible.
Do not change reference algorithms to make native Gradus tests pass. Legacy
ScoreAnalyzer comparison tools live in `experiments/scoreanalyzer/`; optional
local ScoreAnalyzer files remain ignored at `external/ScoreAnalyzer`.
