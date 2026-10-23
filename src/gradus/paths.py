"""Paths for repository workflows and repository-local intermediate files."""
from pathlib import Path


def repository_root() -> Path:
    """Locate a Gradus checkout without relying on the process working directory.

    Repository workflows require a checkout. A wheel installation outside one
    must be given an explicit output location rather than writing into site-packages.
    """
    for parent in Path(__file__).resolve().parents:
        if (parent / 'pyproject.toml').is_file() and (parent / 'src' / 'gradus').is_dir():
            return parent
    raise RuntimeError('This workflow requires a Gradus checkout with an explicit artifact destination.')


def scratch_directory() -> Path:
    path = repository_root() / 'artifacts' / '_scratch'
    path.mkdir(parents=True, exist_ok=True)
    return path
