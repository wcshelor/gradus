# Tests

Run `python -m pytest` from the Gradus root after installing `.[dev]`, or use
`PYTHONPATH=src python -m pytest`. Unit, integration and regression suites cover
active runtime and explicit research contracts. Tiny score fixtures remain in
`fixtures/`. Implementations live in `src/gradus` and `experiments`, not here.
Generated results belong in `artifacts`; pytest scratch is repository-local.
Retired application tests run separately with
`python -m pytest -c pytest.archive.ini`.
