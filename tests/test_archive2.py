"""The skeleton of TemplateFlow 2.0: renames, legacy names, sizes, atlases, cohorts, root."""

import pytest

from tfgallery.index import build_index
from tfgallery.sources import SkeletonSource


def _build(archive2, tmp_path, **kwargs):
    source = SkeletonSource(archive2['v2'], list_s3=False, **kwargs)
    data = build_index(source, tmp_path / 'gallery', offline=True)
    return data, data['templates'][0]


def _row(template, path):
    return next(f for f in template['files'] if f['path'] == path)


def test_names_for_both_clients(archive2, tmp_path):
    data, neo = _build(archive2, tmp_path, legacy_skeleton=archive2['legacy'])
    assert data['source']['legacy_names'] is True
    dseg = _row(neo, 'tpl-Neo_cohort-40_atlas-Lobes_res-1_dseg.nii.gz')
    assert dseg['formerly'] == ['tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz']
    assert dseg['legacy_name'] == 'tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz'
    # Arguments in the order of the file name for 26.0, as before for 25.x
    assert dseg['snippet'] == (
        "tflow.get('Neo', cohort=40, atlas='Lobes', resolution=1, suffix='dseg', "
        "extension='.nii.gz')"
    )
    assert dseg['legacy_snippet'] == (
        "tflow.get('Neo', cohort=40, resolution=1, atlas='v1', desc=None, suffix='dseg', "
        "extension='.nii.gz')"
    )
    assert 'snippet_exact' not in dseg
    assert 'legacy_snippet_exact' not in dseg
    # The lookup table is attached to its image under the new names
    assert dseg['tsv'] == 'tpl-Neo_atlas-Lobes_dseg.tsv'
    # Unchanged names; inv- is queryable by 26.0 only
    inv = _row(neo, 'cohort-40/tpl-Neo_cohort-40_inv-1_res-1_MP2RAGE.nii.gz')
    assert 'legacy_name' not in inv
    assert 'formerly' not in inv
    assert 'inversion=1' in inv['snippet']
    assert 'snippet_exact' not in inv
    assert inv['legacy_snippet_exact'] is False
    # stat- (26.0) and label-CSF+GM read whole only by 26.0
    stat = _row(neo, 'tpl-Neo_cohort-40_atlas-Lobes_res-1_stat-confidence_statmap.nii.gz')
    assert "stat='confidence'" in stat['snippet']
    assert 'snippet_exact' not in stat
    assert "desc='confidence'" in stat['legacy_snippet']
    probseg = _row(neo, 'tpl-Neo_cohort-40_res-1_label-CSF+GM_probseg.nii.gz')
    assert "label='CSF+GM'" in probseg['snippet']
    assert 'snippet_exact' not in probseg
    assert probseg['legacy_snippet_exact'] is False
    # New in TemplateFlow 2.0; frozen earlier files (n/a rows) are not listed
    assert _row(neo, 'tpl-Neo_cohorts.tsv')['needs_26'] is True
    assert _row(neo, 'docs/atlases/Lobes.md')['needs_26'] is True
    assert not any('template_sample' in f['path'] for f in neo['files'])
    assert _row(neo, 'template_description.json')['legacy_snippet'] == "tflow.get_metadata('Neo')"


def test_without_the_legacy_skeleton(archive2, tmp_path):
    data, neo = _build(archive2, tmp_path)
    assert data['source']['legacy_names'] is False
    dseg = _row(neo, 'tpl-Neo_cohort-40_atlas-Lobes_res-1_dseg.nii.gz')
    assert dseg['formerly'] == ['tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz']
    assert not any(k in dseg for k in ('legacy_name', 'legacy_snippet', 'needs_26'))


def test_sizes_come_from_the_manifest(archive2, tmp_path, monkeypatch):
    # S3 also serves the earlier names: they must not count
    listing = {
        'tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz': (5000, 'old'),
        'cohort-36/tpl-Neo_cohort-36_res-1_T1w.nii.gz': (7, 'etag-t1w'),
    }
    monkeypatch.setattr(SkeletonSource, '_list_prefix', lambda self, prefix: listing)
    source = SkeletonSource(archive2['v2'], list_s3=True)
    neo = build_index(source, tmp_path / 'gallery', offline=True)['templates'][0]
    expected = sum(int(line.split('\t')[1]) for line in archive2['manifest'][1:])
    assert neo['total_size'] == expected
    assert _row(neo, 'cohort-36/tpl-Neo_cohort-36_res-1_T1w.nii.gz')['size'] == 1000
    # Availability still comes from S3
    assert neo['n_missing'] > 0


def test_atlases_of_templateflow_2(archive2, tmp_path):
    _, neo = _build(archive2, tmp_path, archive_root=archive2['root'])
    lobes, tissue = neo['atlases']
    assert lobes['family'] == 'Lobes'
    assert lobes['meta']['Name'] == 'Lobes of the neonatal brain'
    assert lobes['readme'] == 'docs/atlases/Lobes.md'
    assert (lobes['license']['id'], lobes['license']['family']) == (
        'LicenseRef-Lobes',
        'unreviewed',
    )
    assert lobes['license']['texts'] == [
        {
            'id': 'LicenseRef-Lobes',
            'scope': 'template',
            'path': 'docs/licenses/LicenseRef-Lobes.txt',
        }
    ]
    # Without a description file, the row of tpl-X_atlases.tsv describes the atlas
    assert tissue['meta'] == {
        'Name': 'Tissue classes',
        'Description': 'Three tissues.',
        'Authors': ['Poe P'],
        'License': 'CC0-1.0',
    }
    assert tissue['license']['texts'] == [
        {'id': 'CC0-1.0', 'scope': 'archive', 'path': 'docs/licenses/CC0-1.0.txt'}
    ]
    assert tissue['readme'] is None
    # The files of an atlas carry its license
    found = _row(neo, 'tpl-Neo_cohort-40_atlas-Tissue_res-1_dseg.nii.gz')['asset_license']
    assert (found['id'], found['source'], found['status']) == ('CC0-1.0', 'atlas', 'different')


def test_template_metadata_of_templateflow_2(archive2, tmp_path):
    data, neo = _build(archive2, tmp_path, archive_root=archive2['root'])
    assert neo['archive_version'] == '2.0'
    assert neo['license']['id'] == 'CC-BY-4.0'
    assert neo['readme'].startswith('# Neo')
    assert sorted(neo['docs']) == ['docs/atlases/Lobes.md', 'docs/licenses/LicenseRef-Lobes.txt']
    assert neo['participants'] == 2
    assert data['archive'] == {
        'docs': {
            'docs/atlases/Shared.md': '# A shared atlas\n',
            'docs/licenses/CC0-1.0.txt': 'CC0 1.0 Universal\n',
        },
        'description': {'Name': 'TemplateFlow'},
    }


def test_cohorts_table(archive2, tmp_path):
    _, neo = _build(archive2, tmp_path)
    first, term = neo['cohorts']
    assert first['label'] == 'cohort-36 · 36 weeks postmenstrual'
    assert (first['sample_size'], first['sex'], first['description']) == (20, None, 'Age 36 weeks')
    assert term['label'] == 'cohort-40 · term (39 to 41 weeks postmenstrual)'
    assert (term['age'], term['sex'], term['sample_size']) == ([39.0, 41.0], '10M/12F', None)
    assert neo['age'] == '2 cohorts, 36 to 41 weeks'


def test_cohorts_of_the_description_leave_res_out():
    from tfgallery.index import _cohorts

    cohorts = _cohorts(
        {
            'cohort': {
                '1': {
                    'name': '3 months',
                    'age': [11.86, 14.43],
                    'units': 'weeks',
                    'samplesize': 48,
                    'sex': 'M',
                    'res': {'1': {'origin': [1, 2, 3]}},
                    'scanner': '7T',
                }
            }
        }
    )
    assert cohorts[0]['label'] == 'cohort-1 · 3 months (11.86 to 14.43 weeks)'
    assert (cohorts[0]['sample_size'], cohorts[0]['sex']) == (48, 'M')
    assert cohorts[0]['extra'] == {'scanner': '7T'}


def test_archive_root_skips_links_and_other_files(archive2, tmp_path):
    from tfgallery.sources import read_archive_root

    root = archive2['root']
    (root / 'docs' / 'atlases' / 'Link.md').symlink_to(root / 'docs' / 'atlases' / 'Shared.md')
    found = read_archive_root(root)
    assert sorted(found.docs) == ['docs/atlases/Shared.md', 'docs/licenses/CC0-1.0.txt']


def test_review_keeps_the_validation_summary():
    from tfgallery.index import review_record

    record = review_record(
        {
            'pr': 3,
            'validation': {
                'ruleset': '26.0.0rc15',
                'mode': 'strict',
                'summary': {'error': 1, 'warning': 4, 'info': 0},
                'issues': ['not kept'],
            },
        }
    )
    # Records of earlier intake-previews (counts only) get their status from the counts
    assert record['validation'] == {
        'ruleset': '26.0.0rc15',
        'mode': 'strict',
        'summary': {'error': 1, 'warning': 4, 'info': 0},
        'status': 'fail',
        'errors': 1,
        'warnings': 4,
        'report_url': None,
    }
    assert review_record({'validation': 'bad'})['validation'] is None


REPORT = 'https://github.com/templateflow/intake-previews/actions/runs/123456'


@pytest.mark.parametrize(
    'url',
    [
        'javascript:alert(1)',
        'https://github.com/evil/intake-previews/actions/runs/1',
        'https://github.com/templateflow/intake-previews/actions/runs/1/../../../evil',
        'https://github.com/templateflow/intake-previews/actions/runs/1?x=1',
        'https://github.com/templateflow/intake-previews/actions/runs/1#x',
        'https://github.com/templateflow/intake-previews/actions/runs/1\n',
        'https://github.com/templateflow/intake-previews/actions/runs/',
        'https://github.com/templateflow/../actions/runs/1',
        'https://github.com.evil.org/templateflow/x/actions/runs/1',
        'http://github.com/templateflow/intake-previews/actions/runs/1',
        'https://github.com/templateflow/x"onmouseover="alert(1)/actions/runs/1',
        f' {REPORT}',
        ['list'],
        42,
    ],
)
def test_review_drops_other_report_urls(url):
    from tfgallery.index import review_record

    record = review_record({'validation': {'status': 'pass', 'report_url': url}})
    assert record['validation']['report_url'] is None
    assert record['validation']['status'] == 'pass'


def test_review_validation_mark():
    from tfgallery.index import review_record

    def mark(**validation):
        return review_record({'validation': validation})['validation']

    record = mark(status='fail', errors=3, warnings=2, report_url=REPORT, issues=['dropped'])
    assert record['status'] == 'fail'
    assert (record['errors'], record['warnings'], record['report_url']) == (3, 2, REPORT)
    assert 'issues' not in record
    assert mark(status='pass', errors=0, warnings=5)['status'] == 'pass'
    # A pass with errors is a failure; unknown statuses and odd counts are dropped
    assert mark(status='pass', errors=2)['status'] == 'fail'
    assert mark(status='<b>ok</b>')['status'] is None
    assert mark(status='not-run', errors=True, warnings=-1)['errors'] is None
    assert mark(status='not-run', errors=True, warnings=-1)['warnings'] is None
    assert mark(status='not-run')['status'] == 'not-run'
