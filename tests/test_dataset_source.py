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


REPORT = 'https://github.com/templateflow/intake-previews/actions/runs/987654321'


def _profile(submission, tmp_path, validation):
    """The profile page of tpl-Sub, built with mkdocs (strict) from this validation record."""
    mkdocs_build = pytest.importorskip('mkdocs.commands.build')
    from mkdocs.config import load_config

    out = tmp_path / 'gallery'
    source = DatasetSource(submission, data_base_url='https://data.example.org', available={})
    review = {'tpl-Sub': {'pr': 7, 'validation': validation}}
    build_index(source, out, offline=True, review=review)
    docs = tmp_path / 'docs'
    docs.mkdir(exist_ok=True)
    (docs / 'index.md').write_text('# Previews\n')
    config_file = tmp_path / 'mkdocs.yml'
    config_file.write_text(
        f'site_name: Test\ntheme: {{name: mkdocs}}\nplugins:\n  - tfgallery:\n'
        f'      data_dir: {out}\n'
    )
    mkdocs_build.build(load_config(str(config_file), strict=True))
    html = (tmp_path / 'site' / 'templates' / 'Sub' / 'index.html').read_text()
    start = html.index('tfg-review__validation')
    return html[start : html.index('</p>', start)]


def test_validation_mark_passed(submission, tmp_path):
    block = _profile(
        submission, tmp_path, {'status': 'pass', 'errors': 0, 'warnings': 3, 'report_url': REPORT}
    )
    assert 'is-pass' in block
    assert 'tfg-mark--pass' in block
    assert 'Validation passed' in block
    assert f'<a href="{REPORT}" rel="noopener">Full report</a>' in block
    assert 'tfg-mark--fail' not in block


@pytest.mark.parametrize(
    ('warnings', 'text'),
    [
        (0, 'Validation passed'),
        (1, 'Validation passed, 1 warning'),
        (3, 'Validation passed, 3 warnings'),
    ],
)
def test_validation_mark_passed_counts_warnings(submission, tmp_path, warnings, text):
    import re

    block = _profile(
        submission,
        tmp_path,
        {'status': 'pass', 'errors': 0, 'warnings': warnings, 'report_url': REPORT},
    )
    assert 'tfg-mark--pass' in block
    shown = re.search(r'&#10003;</span>\s*(.*?)\s*<span class="tfg-sep">', block, re.DOTALL)
    assert shown.group(1) == text


def test_validation_mark_failed(submission, tmp_path):
    block = _profile(
        submission,
        tmp_path,
        {'status': 'fail', 'errors': 1, 'warnings': 2, 'report_url': REPORT, 'mode': 'strict'},
    )
    assert 'is-fail' in block
    assert 'tfg-mark--fail' in block
    assert '1 error, 2 warnings' in block
    assert 'Full report' in block
    assert 'Validation passed' not in block


def test_validation_not_checked_has_no_report(submission, tmp_path):
    block = _profile(submission, tmp_path, {'status': 'not-run', 'report_url': REPORT})
    assert 'not checked' in block
    assert 'Full report' not in block
    assert 'tfg-mark' not in block


def test_validation_counts_only_record(submission, tmp_path):
    """Records written by earlier intake-previews: counts, no status and no report."""
    block = _profile(
        submission,
        tmp_path,
        {'ruleset': '26.0.0', 'mode': 'strict', 'summary': {'error': 2, 'warning': 1}},
    )
    assert 'tfg-mark--fail' in block
    assert '2 errors, 1 warning' in block
    assert '(strict mode, rule set 26.0.0)' in block
    assert 'Full report' not in block


@pytest.mark.parametrize(
    'url',
    [
        'javascript:alert(1)',
        'https://github.com/evil/intake-previews/actions/runs/1',
        'https://github.com/templateflow/x"><script>alert(1)</script>/actions/runs/1',
    ],
)
def test_validation_hostile_values_are_dropped_or_escaped(submission, tmp_path, url):
    block = _profile(
        submission,
        tmp_path,
        {
            'status': 'fail" onmouseover="alert(1)',
            'errors': 1,
            'warnings': 0,
            'report_url': url,
            'ruleset': '"><script>alert(1)</script>',
            'mode': 'strict',
        },
    )
    assert 'Full report' not in block
    assert '<script>' not in block
    assert 'onmouseover' not in block
    assert 'javascript:' not in block
    assert '&#34;&gt;&lt;script&gt;' in block or '&quot;&gt;&lt;script&gt;' in block
    # An unknown status is not taken: the counts say it failed
    assert 'is-fail' in block
