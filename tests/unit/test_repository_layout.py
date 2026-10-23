"""The repository map is an executable ownership contract."""
from pathlib import Path
import importlib.util
import json
import re
import tomllib

from gradus.paths import repository_root, scratch_directory

ROOT = Path(__file__).resolve().parents[2]


def test_runtime_experiments_and_sources_have_one_canonical_home():
    import gradus
    import experiments.shared.dataset_config as config

    assert Path(gradus.__file__).resolve().is_relative_to(ROOT / 'src/gradus')
    assert repository_root() == ROOT
    assert config.REPO_ROOT == ROOT
    assert config.DEFAULT_LOCAL_CONFIG_PATH == ROOT / '.local/datasets.toml'
    assert not (ROOT / 'research/piano_difficulty').exists()
    assert not (ROOT / 'src/gradus/score_understanding/practice_chunks.py').exists()
    assert (ROOT / 'archive/legacy_runtime/practice_chunks.py').is_file()


def test_package_metadata_exposes_gradus_without_changing_schema_ids():
    metadata = tomllib.loads((ROOT / 'pyproject.toml').read_text())
    assert metadata['project']['name'] == 'gradus'
    assert metadata['project']['scripts']['gradus'] == 'gradus.cli.main:main'
    from gradus.output.json_export import PAYLOAD_SCHEMA
    assert PAYLOAD_SCHEMA == 'piano_difficulty.score_payload'


def test_reference_review_manifest_has_repo_local_inputs_and_outputs():
    manifest = json.loads((ROOT / 'scripts/clair_de_lune_review_manifest.json').read_text())
    assert (ROOT / manifest['source_score']).is_file()
    for span in manifest['spans']:
        output = (ROOT / span['output_dir']).resolve()
        assert output.is_relative_to(ROOT / 'artifacts/score_understanding/reviews')
    assert scratch_directory().is_relative_to(ROOT / 'artifacts')


def test_current_entrypoint_markdown_links_resolve():
    for relative in ['README.md','docs/README.md','docs/repository_structure.md','docs/architecture.md','experiments/README.md','data/README.md','data/scores/README.md','artifacts/README.md']:
        document = ROOT / relative
        for target in re.findall(r'\]\(([^)]+)\)', document.read_text()):
            if '://' in target or target.startswith('#'):
                continue
            assert (document.parent / target.split('#')[0]).exists(), (relative, target)


def test_review_defaults_are_cwd_independent_and_outputs_stay_in_repo(monkeypatch, tmp_path):
    from experiments.score_understanding import review
    monkeypatch.chdir(tmp_path)
    assert review.CLAIR_DE_LUNE_SOURCE.is_file()
    assert review.CLAIR_DE_LUNE_REVIEW_OUTPUT_ROOT.is_relative_to(ROOT / 'artifacts')
    import pytest
    with pytest.raises(ValueError, match='inside the Gradus repository'):
        review.run(review.CLAIR_DE_LUNE_SOURCE, '27-28', ROOT.parent / 'outside-gradus-review')


def test_workflow_entrypoints_work_outside_the_repository(tmp_path):
    import os
    import subprocess
    import sys

    env = os.environ.copy()
    env.pop('PYTHONPATH', None)
    for script in ('review_score_understanding.py', 'build_cipi_dataset_catalog.py', 'run_difficulty_dynamics.py'):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts' / script), '--help'], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, (script, result.stderr)
        assert 'usage:' in result.stdout


def test_active_and_archive_test_discovery_are_separate():
    import configparser

    active = configparser.ConfigParser()
    active.read(ROOT / 'pytest.ini')
    archived = configparser.ConfigParser()
    archived.read(ROOT / 'pytest.archive.ini')
    assert active['pytest']['testpaths'] == 'tests'
    assert all(path.startswith('archive/learning_support/') for path in archived['pytest']['testpaths'].split())
