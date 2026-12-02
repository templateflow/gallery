"""Local template datasets (templates under review): untrusted content, previews."""

import json
import os
from pathlib import Path

import pytest

from tfgallery.index import build_index
from tfgallery.sources import DatasetSource, annex_key

KEY = 'MD5E-s1234--0123456789abcdef0123456789abcdef.nii.gz'
POINTER_KEY = 'MD5E-s99--fedcba9876543210fedcba9876543210.nii.gz'


def _description(**extra):
    return json.dumps(
        {
            'Identifier': 'Sub',
            'Name': 'A submitted template',
            'Authors': ['Doe J'],
            'License': 'CC BY 4.0',
            'Species': 'Homo sapiens',
            **extra,
        }
    )


@pytest.fixture
def submission(tmp_path):
    """A submission as cloned with git (no annexed content), with a malicious symlink."""
    secret = tmp_path / 'runner-secret.txt'
    secret.write_text('SECRET-TOKEN')
    root = tmp_path / 'clones'
    tpl = root / 'tpl-Sub'
    tpl.mkdir(parents=True)
    (tpl / 'template_description.json').write_text(_description())
    # Locked annexed file: a symlink into .git/annex/objects (content not retrieved)
    os.symlink(f'.git/annex/objects/Xx/Yy/{KEY}/{KEY}', tpl / 'tpl-Sub_res-1_T1w.nii.gz')
    # Unlocked annexed file without content: a pointer file
    (tpl / 'tpl-Sub_res-1_desc-brain_mask.nii.gz').write_text(f'/annex/objects/{POINTER_KEY}\n')
    # A sidecar committed to git, and a symlink pointing outside the dataset
    (tpl / 'tpl-Sub_res-1_T1w.json').write_text('{"Description": "fine"}')
    os.symlink(secret, tpl / 'tpl-Sub_res-1_T2w.json')
    os.symlink(secret, tpl / 'README.md')
    return root


def test_symlinks_are_never_followed(submission):
    (tpl,) = DatasetSource(submission, data_base_url='https://data.example.org').templates()
    assert 'tpl-Sub_res-1_T2w.json' not in tpl.paths
    assert 'README.md' not in tpl.paths
    assert all('SECRET' not in text for text in tpl.texts.values())
    assert tpl.texts['tpl-Sub_res-1_T1w.json'] == '{"Description": "fine"}'


def test_annexed_files_are_sized_from_their_key(submission):
    (tpl,) = DatasetSource(submission, data_base_url='https://data.example.org').templates()
    assert tpl.sizes['tpl-Sub_res-1_T1w.nii.gz'] == 1234
    assert tpl.sizes['tpl-Sub_res-1_desc-brain_mask.nii.gz'] == 99
    # No content here: not available, and never read
    assert 'tpl-Sub_res-1_T1w.nii.gz' not in tpl.available
    assert 'tpl-Sub_res-1_desc-brain_mask.nii.gz' not in tpl.available
    assert annex_key(submission / 'tpl-Sub' / 'tpl-Sub_res-1_T1w.nii.gz') == KEY
    assert annex_key(submission / 'tpl-Sub' / 'tpl-Sub_res-1_T1w.json') is None


def test_annexed_content_inside_the_dataset_counts(submission):
    tpl_dir = submission / 'tpl-Sub'
    obj = tpl_dir / '.git' / 'annex' / 'objects' / 'Xx' / 'Yy' / KEY / KEY
    obj.parent.mkdir(parents=True)
    obj.write_bytes(b'\0' * 1234)
    (tpl,) = DatasetSource(submission, data_base_url='https://data.example.org').templates()
    assert 'tpl-Sub_res-1_T1w.nii.gz' in tpl.available


def test_explicit_availability(submission):
    available = {'tpl-Sub': ['tpl-Sub_res-1_T1w.nii.gz', 'not/listed.nii.gz']}
    source = DatasetSource(
        submission, data_base_url='https://data.example.org', available=available
    )
    (tpl,) = source.templates()
    assert tpl.available == {'tpl-Sub_res-1_T1w.nii.gz'}


def test_previews_have_no_archive_snippets_and_carry_review(submission, tmp_path):
    source = DatasetSource(
        submission,
        data_base_url='https://data.example.org',
        available={'tpl-Sub': ['tpl-Sub_res-1_T1w.nii.gz']},
    )
    review = {
        'tpl-Sub': {
            'pr': 200,
            'pr_url': 'https://github.com/templateflow/templateflow/pull/200',
            'title': 'ADD: <b>tpl-Sub</b>',
            'author': 'someone',
            'repo': 'https://github.com/someone/tpl-Sub',
            'commit': 'a' * 40,
            'problems': {'tpl-Sub_res-1_desc-brain_mask.nii.gz': 'no public URL'},
        }
    }
    data = build_index(source, tmp_path / 'out', offline=True, review=review)
    (record,) = data['templates']
    assert not any('snippet' in row for row in record['files'])
    assert record['review']['pr'] == 200
    assert record['review']['commit'] == 'a' * 40
    rows = {row['path']: row for row in record['files']}
    assert rows['tpl-Sub_res-1_desc-brain_mask.nii.gz']['missing_reason'] == 'no public URL'
    assert 'missing' not in rows['tpl-Sub_res-1_T1w.nii.gz']


def test_symlinked_template_folders_are_skipped(tmp_path, submission):
    os.symlink(submission / 'tpl-Sub', submission / 'tpl-Other')
    names = [t.id for t in DatasetSource(submission, data_base_url='x').templates()]
    assert names == ['Sub']


def test_review_rendering_is_escaped(submission, tmp_path):
    mkdocs_build = pytest.importorskip('mkdocs.commands.build')
    from mkdocs.config import load_config

    out = tmp_path / 'gallery'
    source = DatasetSource(submission, data_base_url='https://data.example.org', available={})
    review = {
        'tpl-Sub': {
            'pr': 7,
            'pr_url': 'https://github.com/templateflow/templateflow/pull/7',
            'repo': 'https://github.com/someone/tpl-Sub',
            'commit': 'b' * 40,
        }
    }
    build_index(source, out, offline=True, review=review)
    docs = tmp_path / 'docs'
    docs.mkdir()
    (docs / 'index.md').write_text('# Previews\n')
    config_file = tmp_path / 'mkdocs.yml'
    config_file.write_text(
        'site_name: Test\n'
        'theme: {name: mkdocs}\n'
        'plugins:\n'
        '  - tfgallery:\n'
        f'      data_dir: {out}\n'
        '      banner: Under review\n'
    )
    mkdocs_build.build(load_config(str(config_file), strict=True))
    site = tmp_path / 'site'
    html = (site / 'templates' / 'Sub' / 'index.html').read_text()
    assert 'Pull request #7' in html
    assert 'someone/tpl-Sub@bbbbbbb' in html
    assert 'not in this preview' in html
    gallery = (site / 'templates' / 'index.html').read_text()
    assert 'Under review &middot; PR #7' in gallery
    payload = json.loads((site / 'templates' / '_data' / 'Sub.json').read_text())
    assert payload['missing_label'] == 'not in preview'
    assert Path(site / 'templates' / '_data' / 'Sub.json').exists()
