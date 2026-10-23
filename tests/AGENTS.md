# Verification

Keep automated tests and small synthetic fixtures here. Experiment implementations
live in `experiments/`, command workflows in `scripts/`, generated evidence in
`artifacts/`. Import runtime through `gradus`. Default pytest scratch is
`artifacts/_scratch/pytest`; never write manual review outputs to system tmp.
Legacy profile/comparison contracts may still be verified explicitly, but archived
learning-support application suites use their own configuration. Keep musical
invariants, evidence, exact timing and serialization regression coverage.
