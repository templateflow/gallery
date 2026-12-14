"""Shared fixtures: a small, synthetic TemplateFlow skeleton."""

import json
import zipfile

import pytest

SCHAEFER_TSV = 'index\tname\tcolor\n1\tVis_1\t#781180\n2\tVis_2\t#781181\n3\tSomMot_1\t#4682b4\n'
RAT_TSV = (
    'Left Label Value\tRight Label Value\tabbreviation\tstructure\n'
    '2\t2\tcc\tCorpus Callosum\n'
    '95\t96\tCx\tCortex\n'
)


def _description(identifier, **extra):
    return json.dumps(
        {
            'Identifier': identifier,
            'Name': f'The {identifier} template',
            'Authors': ['Doe J', 'Roe R'],
            'Curators': ['Esteban O'],
            'License': 'CC BY 4.0',
            'ReferencesAndLinks': ['https://doi.org/10.1000/xyz123', 'https://example.org/foo'],
            'Species': 'Homo sapiens',
            **extra,
        }
    )


SKELETON = {
    # A volume template: two resolutions, masks, an atlas with a lookup table, a transform
    'tpl-Foo/template_description.json': _description(
        'Foo',
        RRID='SCR_000001',
        res={
            '01': {'origin': [-90, -126, -72], 'shape': [181, 217, 181], 'zooms': [1, 1, 1]},
            '02': {'origin': [-90, -126, -72], 'shape': [91, 109, 91], 'zooms': [2, 2, 2]},
        },
    ),
    'tpl-Foo/LICENSE': 'Attribution 4.0 International\n...',
    'tpl-Foo/CHANGES': '1.0.0: first release\n',
    'tpl-Foo/tpl-Foo_res-01_T1w.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-02_T1w.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-01_desc-brain_T1w.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-01_T2w.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-01_desc-brain_mask.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-01_label-GM_probseg.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-01_atlas-Schaefer2018_desc-100Parcels7Networks_dseg.nii.gz': None,
    'tpl-Foo/tpl-Foo_res-02_atlas-Schaefer2018_desc-100Parcels7Networks_dseg.nii.gz': None,
    'tpl-Foo/tpl-Foo_atlas-Schaefer2018_desc-100Parcels7Networks_dseg.tsv': SCHAEFER_TSV,
    'tpl-Foo/tpl-Foo_atlas-Schaefer2018_dseg.json': json.dumps(
        {'Name': 'Schaefer 2018', 'ReferencesAndLinks': ['https://doi.org/10.1093/cercor/bhx179']}
    ),
    'tpl-Foo/tpl-Foo_from-Bar_mode-image_xfm.h5': None,
    # A surface-only template
    'tpl-Surf/template_description.json': _description('Surf', License='See LICENSE file'),
    'tpl-Surf/tpl-Surf_hemi-L_den-32k_inflated.surf.gii': None,
    'tpl-Surf/tpl-Surf_hemi-R_den-32k_inflated.surf.gii': None,
    'tpl-Surf/tpl-Surf_hemi-L_den-164k_inflated.surf.gii': None,
    'tpl-Surf/tpl-Surf_hemi-R_den-164k_inflated.surf.gii': None,
    'tpl-Surf/tpl-Surf_hemi-L_den-32k_midthickness.surf.gii': None,
    'tpl-Surf/tpl-Surf_hemi-L_den-32k_atlas-Glasser_dseg.label.gii': None,
    # A rodent template with cohorts and an unusual lookup table
    'tpl-Rat/template_description.json': _description(
        'Rat',
        Species='Rattus norvegicus',
        License='CC-by-nc-sa-4.0 International',
        Name='<script>alert(1)</script> Rat',
        cohort={'1': {'age': [4, 8], 'units': 'weeks'}, '2': {'age': [8, 12], 'units': 'weeks'}},
    ),
    'tpl-Rat/cohort-1/tpl-Rat_cohort-1_T2w.nii.gz': None,
    'tpl-Rat/cohort-2/tpl-Rat_cohort-2_T2w.nii.gz': None,
    'tpl-Rat/tpl-Rat_atlas-v4_dseg.nii.gz': None,
    'tpl-Rat/tpl-Rat_atlas-v4_dseg.tsv': RAT_TSV,
}


@pytest.fixture
def skeleton(tmp_path):
    """Path to a skeleton zip (annexed files are empty, like the real one)."""
    path = tmp_path / 'templateflow-skel.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        for name, content in SKELETON.items():
            archive.writestr(name, content or '')
    return path


@pytest.fixture
def index(skeleton, tmp_path):
    """The gallery index built from the synthetic skeleton (offline)."""
    from tfgallery.index import build_index
    from tfgallery.sources import SkeletonSource

    out = tmp_path / 'gallery'
    data = build_index(SkeletonSource(skeleton, list_s3=False), out, offline=True)
    return {'dir': out, 'data': data, 'templates': {t['id']: t for t in data['templates']}}


# --- A small Archive of TemplateFlow 2.0, with its legacy view and its root ---------------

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
    'tpl-Neo/README.md': (
        '# Neo\n\nThe atlas page is `tf:Neo:docs/atlases/Lobes.md`,'
        ' also [here](docs/atlases/Lobes.md); the shared page `tf::docs/atlases/Shared.md`'
        ' and tf::docs/licenses/CC0-1.0.txt.\n\n'
        '<script>alert(1)</script> [click](javascript:alert(1)) ![pixel](https://e.org/p.png)'
        ' [out](../../etc/passwd) [site](https://example.org)\n\n## Methods\n\nSee <N> scans.\n'
    ),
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
