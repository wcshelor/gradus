# Machine-local configuration and maintenance

This directory is ignored except for this guide and `datasets.example.toml`.
Configure corpus roots in `datasets.toml`; environment variables and CLI overrides
retain their existing precedence. `reorganization/` preserves maintenance records
and previous local metadata. User-facing generated outputs belong in `artifacts`,
not here and not in system temporary directories.
