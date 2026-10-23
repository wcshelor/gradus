# Runtime software

`gradus` is the active package. Keep reusable score import, normalization,
analysis, practice representation and serialization here. Do not import
`experiments`, `tests` or archived applications in normal runtime paths.
Explicit CLI research commands may lazily dispatch to repository experiments;
those commands require a checkout, not merely an installed wheel.
Use `artifacts/` inside the repository for retained outputs and scratch work.
Serialized schema identifiers may retain historical names for compatibility;
a directory rename is not a schema-version change.
