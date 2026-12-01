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
