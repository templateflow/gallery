"""The skeleton of TemplateFlow 2.0: renames, legacy names, sizes, atlases, cohorts, root."""

import json
import zipfile

import pytest

from tfgallery.index import build_index
from tfgallery.sources import SkeletonSource

DESCRIPTION = {
    'Identifier': 'Neo',
    'Name': 'A neonatal template',
    'Authors': ['Doe J'],
    'License': 'CC-BY-4.0',
    'Species': 'Homo sapiens',
    'BIDSVersion': '1.11.0',
    'TemplateFlowVersion': '2.0.0',
    'res': {'1': {'zooms': [1, 1, 1], 'shape': [10, 10, 10], 'origin': [0, 0, 0]}},
    'cohort': {
        '36': {'age': [36, 36], 'units': 'weeks', 'age_reference': 'postmenstrual'},
        '40': {'age': [40, 40], 'units': 'weeks', 'age_reference': 'postmenstrual'},
    },
}
ATLASES = (
    'atlas_id\tname\tlicense\tdescription\tauthors\tcurators\treferences_and_links\treadme\n'
    'atlas-Lobes\tLobes of the neonatal brain\tLicenseRef-Lobes\tFour lobes.\t["Roe R"]\t'
    '["Esteban O"]\t["https://doi.org/10.1000/lobes"]\tdocs/atlases/Lobes.md\n'
    'atlas-Tissue\tTissue classes\tCC0-1.0\tThree tissues.\t["Poe P"]\tn/a\tn/a\tn/a\n'
)
COHORTS = (
    'cohort_id\tdescription\tage_min\tage_max\tage_units\tage_reference\tsample_size\tsex\n'
    'cohort-36\tAge 36 weeks\t36\t36\tweeks\tpostmenstrual\t20\tn/a\n'
    'cohort-40\tterm\t39\t41\tweeks\tpostmenstrual\tn/a\t10M/12F\n'
)
LOBES_TSV = 'index\tname\tcolor\n1\tfrontal\t#ff0000\n2\toccipital\t#00ff00\n'
V2 = {
    'tpl-Neo/template_description.json': json.dumps(DESCRIPTION),
    'tpl-Neo/LICENSE': 'SPDX-License-Identifier: CC-BY-4.0\n\nAttribution 4.0 International\n',
    'tpl-Neo/README.md': '# Neo\n\nThe atlas page is `tf::docs/atlases/Lobes.md`.\n',
    'tpl-Neo/tpl-Neo_atlases.tsv': ATLASES,
    'tpl-Neo/atlas-Lobes_description.json': json.dumps(
        {
            'Name': 'Lobes of the neonatal brain',
            'License': 'LicenseRef-Lobes',
            'Authors': ['Roe R'],
        }
    ),
    'tpl-Neo/docs/atlases/Lobes.md': '# Lobes\n',
    'tpl-Neo/docs/licenses/LicenseRef-Lobes.txt': 'Do not redistribute.\n',
    'tpl-Neo/tpl-Neo_cohorts.tsv': COHORTS,
    'tpl-Neo/tpl-Neo_participants.tsv': 'participant_id\tage\nsub-1\t36\nsub-2\t40\n',
    'tpl-Neo/cohort-36/tpl-Neo_cohort-36_res-1_T1w.nii.gz': None,
    'tpl-Neo/cohort-40/tpl-Neo_cohort-40_res-1_T1w.nii.gz': None,
    'tpl-Neo/cohort-40/tpl-Neo_cohort-40_inv-1_res-1_MP2RAGE.nii.gz': None,
    'tpl-Neo/cohort-40/tpl-Neo_cohort-40_inv-2_res-1_MP2RAGE.nii.gz': None,
    'tpl-Neo/tpl-Neo_cohort-40_atlas-Lobes_res-1_dseg.nii.gz': None,
    'tpl-Neo/tpl-Neo_atlas-Lobes_dseg.tsv': LOBES_TSV,
    'tpl-Neo/tpl-Neo_cohort-40_atlas-Lobes_res-1_stat-confidence_statmap.nii.gz': None,
    'tpl-Neo/tpl-Neo_cohort-40_atlas-Tissue_res-1_dseg.nii.gz': None,
    'tpl-Neo/tpl-Neo_cohort-40_res-1_label-CSF+GM_probseg.nii.gz': None,
    'renames.tsv': (
        'old_path\tnew_path\n'
        'tpl-Neo/tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz\t'
        'tpl-Neo/tpl-Neo_cohort-40_atlas-Lobes_res-1_dseg.nii.gz\n'
        'tpl-Neo/tpl-Neo_atlas-v1_dseg.tsv\ttpl-Neo/tpl-Neo_atlas-Lobes_dseg.tsv\n'
        'tpl-Neo/tpl-Neo_cohort-40_res-01_atlas-v1_desc-confidence_dseg.nii.gz\t'
        'tpl-Neo/tpl-Neo_cohort-40_atlas-Lobes_res-1_stat-confidence_statmap.nii.gz\n'
        'tpl-Neo/tpl-Neo_template_sample.tsv\tn/a\n'
    ),
    'templates.tsv': 'template_id\tdescription\tspecies\tlicense\tcohorts\tatlases\n',
}
#: What clients 25.x see: the old names, and no file that is new in TemplateFlow 2.0
LEGACY = [
    'tpl-Neo/template_description.json',
    'tpl-Neo/LICENSE',
    'tpl-Neo/README.md',
    'tpl-Neo/tpl-Neo_template_sample.tsv',
    'tpl-Neo/cohort-36/tpl-Neo_cohort-36_res-1_T1w.nii.gz',
    'tpl-Neo/cohort-40/tpl-Neo_cohort-40_res-1_T1w.nii.gz',
    'tpl-Neo/cohort-40/tpl-Neo_cohort-40_inv-1_res-1_MP2RAGE.nii.gz',
    'tpl-Neo/cohort-40/tpl-Neo_cohort-40_inv-2_res-1_MP2RAGE.nii.gz',
    'tpl-Neo/tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz',
    'tpl-Neo/tpl-Neo_atlas-v1_dseg.tsv',
    'tpl-Neo/tpl-Neo_cohort-40_res-01_atlas-v1_desc-confidence_dseg.nii.gz',
    'tpl-Neo/tpl-Neo_cohort-40_atlas-Tissue_res-1_dseg.nii.gz',
    'tpl-Neo/tpl-Neo_cohort-40_res-1_label-CSF+GM_probseg.nii.gz',
]


@pytest.fixture
def archive2(tmp_path):
    """The skeletons of a small TemplateFlow 2.0 Archive and a checkout of its root."""
    v2 = tmp_path / 'templateflow-skel-v2.zip'
    manifest = ['path\tsize\tmd5']
    with zipfile.ZipFile(v2, 'w') as archive:
        for name, content in V2.items():
            archive.writestr(name, content or '')
            if name.startswith('tpl-'):
                size = len(content.encode()) if content else 1000
                manifest.append(f'{name}\t{size}\t0123456789abcdef0123456789abcdef')
        archive.writestr('.templateflow/manifest.tsv', '\n'.join(manifest) + '\n')
    legacy = tmp_path / 'templateflow-skel.zip'
    with zipfile.ZipFile(legacy, 'w') as archive:
        for name in LEGACY:
            archive.writestr(name, V2.get(name) or '')
    root = tmp_path / 'templateflow'
    (root / 'docs' / 'atlases').mkdir(parents=True)
    (root / 'docs' / 'licenses').mkdir()
    (root / 'docs' / 'licenses' / 'CC0-1.0.txt').write_text('CC0 1.0 Universal\n')
    (root / 'docs' / 'atlases' / 'Shared.md').write_text('# A shared atlas\n')
    (root / 'docs' / 'atlases' / 'notes.txt').write_text('not an atlas page\n')
    (root / 'dataset_description.json').write_text(json.dumps({'Name': 'TemplateFlow'}))
    return {'v2': v2, 'legacy': legacy, 'root': root, 'manifest': manifest}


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
    assert (neo['license']['id'], neo['license']['curated']) == ('CC-BY-4.0', False)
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
    assert record['validation'] == {
        'ruleset': '26.0.0rc15',
        'mode': 'strict',
        'summary': {'error': 1, 'warning': 4, 'info': 0},
    }
    assert review_record({'validation': 'bad'})['validation'] is None
