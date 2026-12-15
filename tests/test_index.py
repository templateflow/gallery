"""The gallery index: file classification, default views, snippets, metadata."""

import json

from tfgallery.entities import parse
from tfgallery.index import build_template, snippet_query
from tfgallery.sources import TemplateFiles


def _row(template, path):
    return next(f for f in template['files'] if f['path'] == path)


def test_index_written(index):
    data = json.loads((index['dir'] / 'templates.json').read_text())
    assert [t['id'] for t in data['templates']] == ['Foo', 'Rat', 'Surf']
    assert data['schema'] == 2
    assert data['archive'] is None


def test_default_view_is_the_finest_plain_image(index):
    foo = index['templates']['Foo']
    assert foo['default']['kind'] == 'volume'
    assert foo['default']['layers'] == ['tpl-Foo_res-01_T1w.nii.gz']
    assert [v['res'] for v in foo['default']['variants']] == ['01', '02']
    # Thumbnails come from the coarsest resolution
    assert foo['thumbnail_source'] == 'tpl-Foo_res-02_T1w.nii.gz'


def test_default_view_of_surface_templates(index):
    surf = index['templates']['Surf']
    assert surf['kind'] == 'surface'
    assert surf['default'] == {
        'kind': 'mesh',
        'layers': [
            'tpl-Surf_hemi-L_den-164k_inflated.surf.gii',
            'tpl-Surf_hemi-R_den-164k_inflated.surf.gii',
        ],
        'variants': [],
    }
    # Thumbnails: left hemisphere, anatomical shape first, coarsest density
    assert surf['thumbnail_source'] == 'tpl-Surf_hemi-L_den-32k_midthickness.surf.gii'


def test_cohorts(index):
    rat = index['templates']['Rat']
    assert rat['default']['layers'] == ['cohort-1/tpl-Rat_cohort-1_T2w.nii.gz']
    assert [v['cohort'] for v in rat['default']['variants']] == ['1', '2']
    assert rat['age'] == '2 cohorts, 4 to 12 weeks'
    # Thumbnails use the oldest cohort
    assert rat['thumbnail_source'] == 'cohort-2/tpl-Rat_cohort-2_T2w.nii.gz'
    # Labels for the cohort selector
    assert [c['label'] for c in rat['cohorts']] == [
        'cohort-1 · 4 to 8 weeks',
        'cohort-2 · 8 to 12 weeks',
    ]


def test_cohorts_from_file_names():
    from tfgallery.entities import parse
    from tfgallery.index import _cohorts

    files = [
        parse('cohort-1/tpl-X_cohort-1_T1w.nii.gz'),
        parse('cohort-02/tpl-X_cohort-02_T1w.nii.gz'),
    ]
    cohorts = _cohorts({'cohort': {'1': {'age': [0, 2], 'units': 'months'}}}, files)
    # cohort-02 is not described in the metadata: still listed, after cohort-1
    assert [(c['id'], c['label']) for c in cohorts] == [
        ('1', 'cohort-1 · 0 to 2 months'),
        ('02', 'cohort-02'),
    ]


def test_sections_and_sidecars(index):
    foo = index['templates']['Foo']
    sections = {f['path']: f['section'] for f in foo['files']}
    assert sections['tpl-Foo_res-01_T1w.nii.gz'] == 'images'
    assert sections['tpl-Foo_res-01_desc-brain_mask.nii.gz'] == 'segmentations'
    assert sections['tpl-Foo_from-Bar_mode-image_xfm.h5'] == 'transforms'
    assert sections['template_description.json'] == 'other'
    atlas = _row(foo, 'tpl-Foo_res-02_atlas-Schaefer2018_desc-100Parcels7Networks_dseg.nii.gz')
    assert atlas['section'] == 'atlases'
    assert atlas['family'] == 'Schaefer2018'
    # The shared TSV (no res-) and JSON (no desc-) sidecars apply to every resolution
    assert atlas['tsv'] == 'tpl-Foo_atlas-Schaefer2018_desc-100Parcels7Networks_dseg.tsv'
    assert atlas['json'] == 'tpl-Foo_atlas-Schaefer2018_dseg.json'
    # Attached sidecars are not listed on their own
    assert atlas['tsv'] not in sections
    assert foo['atlases'][0]['family'] == 'Schaefer2018'
    assert foo['atlases'][0]['meta']['Name'] == 'Schaefer 2018'


def test_label_tables(index):
    foo = index['templates']['Foo']
    atlas = _row(foo, 'tpl-Foo_res-01_atlas-Schaefer2018_desc-100Parcels7Networks_dseg.nii.gz')
    cmap = json.loads((index['dir'] / atlas['lut']).read_text())
    assert cmap['I'] == [0, 1, 2, 3]  # index 0 prepended, transparent
    assert cmap['A'][0] == 0
    assert cmap['labels'][1:] == ['Vis_1', 'Vis_2', 'SomMot_1']
    assert (cmap['R'][1], cmap['G'][1], cmap['B'][1]) == (0x78, 0x11, 0x80)

    rat = index['templates']['Rat']
    cmap = json.loads(
        (index['dir'] / _row(rat, 'tpl-Rat_atlas-v4_dseg.nii.gz')['lut']).read_text()
    )
    assert dict(zip(cmap['I'], cmap['labels'], strict=True))[96] == 'Right Cortex'


def test_snippets_are_unambiguous(index):
    foo = index['templates']['Foo']
    t1w = _row(foo, 'tpl-Foo_res-01_T1w.nii.gz')
    assert t1w['snippet'] == (
        "tflow.get('Foo', resolution=1, desc=None, suffix='T1w', extension='.nii.gz')"
    )
    xfm = _row(foo, 'tpl-Foo_from-Bar_mode-image_xfm.h5')
    assert "**{'from': 'Bar'}" in xfm['snippet']
    assert _row(foo, 'template_description.json')['snippet'] == "tflow.get_metadata('Foo')"


def test_snippet_query_minimal():
    files = [parse(p) for p in ('tpl-X_res-01_T1w.nii.gz', 'tpl-X_res-02_T1w.nii.gz')]
    assert snippet_query(files[0], files) == {'res': '01'}


def test_metadata(index):
    foo = index['templates']['Foo']
    assert foo['rrid'] == {
        'id': 'RRID:SCR_000001',
        'url': 'https://scicrunch.org/resolver/RRID:SCR_000001',
    }
    assert [r['label'] for r in foo['resolutions']] == ['1 mm', '2 mm']
    assert foo['modalities'] == ['T1w', 'T2w']
    assert foo['license']['text'].startswith('Attribution 4.0')
    assert foo['references'][0]['doi'] == '10.1000/xyz123'
    assert foo['references'][1]['doi'] is None
    rat = index['templates']['Rat']
    assert rat['species_common'] == 'Rat'
    assert rat['license']['id'] == 'CC-BY-NC-SA-4.0'


def test_missing_files(tmp_path):
    from tfgallery.citations import CitationCache

    tpl = TemplateFiles(
        id='Foo',
        paths=['tpl-Foo_res-01_T1w.nii.gz', 'tpl-Foo_res-02_T1w.nii.gz'],
        available={'tpl-Foo_res-02_T1w.nii.gz'},
        data_base_url='https://example.org/tpl-Foo/',
    )
    record = build_template(tpl, CitationCache(None), tmp_path, offline=True)
    assert record['default']['layers'] == ['tpl-Foo_res-02_T1w.nii.gz']
    assert record['n_missing'] == 1
    assert _row(record, 'tpl-Foo_res-01_T1w.nii.gz')['missing'] is True


def test_probseg_frames_from_the_dseg_table(skeleton, tmp_path):
    """A 4D atlas without its own table takes frame names from the atlas' dseg table."""
    import zipfile

    from tfgallery.index import build_index
    from tfgallery.sources import SkeletonSource

    with zipfile.ZipFile(skeleton, 'a') as archive:
        archive.writestr('tpl-Foo/tpl-Foo_res-01_atlas-HOCPA_probseg.nii.gz', '')
        archive.writestr('tpl-Foo/tpl-Foo_res-01_atlas-HOCPA_dseg.nii.gz', '')
        archive.writestr(
            'tpl-Foo/tpl-Foo_atlas-HOCPA_dseg.tsv',
            'index\tname\n0\tBackground\n1\tFrontal Pole\n2\tInsular Cortex\n',
        )
    out = tmp_path / 'out'
    data = build_index(SkeletonSource(skeleton, list_s3=False), out, offline=True)
    foo = next(t for t in data['templates'] if t['id'] == 'Foo')
    probseg = _row(foo, 'tpl-Foo_res-01_atlas-HOCPA_probseg.nii.gz')
    dseg = _row(foo, 'tpl-Foo_res-01_atlas-HOCPA_dseg.nii.gz')
    assert probseg['frames'] != dseg['lut']  # separate files
    frames = json.loads((out / probseg['frames']).read_text())['frames']
    assert frames == ['Frontal Pole', 'Insular Cortex']
    assert json.loads((out / dseg['lut']).read_text())['I'] == [0, 1, 2]


def test_unsafe_names_are_skipped(tmp_path):
    """Identifiers and paths that could escape folders or break copyable commands."""
    import zipfile

    from tfgallery.sources import SkeletonSource

    path = tmp_path / 'skel.zip'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('tpl-../index.md', 'overwrite the home page')
        archive.writestr("tpl-Ev'il/tpl-Ev'il_T1w.nii.gz", '')
        archive.writestr('tpl-Ok/$(touch pwned)/tpl-Ok_T1w.nii.gz', '')
        archive.writestr('tpl-Ok/../escape.json', '{}')
        archive.writestr('tpl-Ok/tpl-Ok_res-1_T1w.nii.gz', '')
        archive.writestr('tpl-Ok/cohort-1/tpl-Ok_cohort-1_T1w.nii.gz', '')
        archive.writestr('tpl-Ok/tpl-Ok_from-A+B_mode-image_xfm.h5', '')
    templates = SkeletonSource(path, list_s3=False).templates()
    assert [t.id for t in templates] == ['Ok']
    assert templates[0].paths == [
        'cohort-1/tpl-Ok_cohort-1_T1w.nii.gz',
        'tpl-Ok_from-A+B_mode-image_xfm.h5',
        'tpl-Ok_res-1_T1w.nii.gz',
    ]


def test_odd_metadata_does_not_break_the_build(tmp_path):
    """Malformed cohort/resolution fields are dropped, not fatal."""
    from tfgallery.citations import CitationCache

    description = json.dumps(
        {
            'Identifier': 'Odd',
            'cohort': {'1': {'age': [None, 8], 'units': ['weeks']}, '2': {'age': ['birth', '8']}},
            'res': {'01': {'zooms': 1, 'shape': 'big'}},
            'Species': ['Homo sapiens'],
            'ReferencesAndLinks': 'https://doi.org/10.1000/abc',
        }
    )
    tpl = TemplateFiles(
        id='Odd',
        paths=['template_description.json', 'tpl-Odd_res-01_T1w.nii.gz'],
        texts={'template_description.json': description},
        data_base_url='https://example.org/tpl-Odd/',
    )
    record = build_template(tpl, CitationCache(None), tmp_path, offline=True)
    assert [c['age'] for c in record['cohorts']] == [None, None]
    assert record['age'] == '2 cohorts'
    assert record['resolutions'][0]['zooms'] is None
    assert record['resolutions'][0]['label'] == 'res-01'


def test_species_whitespace_is_normalized():
    from tfgallery.index import _species

    assert _species('Homo  sapiens ') == ('Homo sapiens', 'Human')
    assert _species(['Saimiri sciureus', ' ']) == ('Saimiri sciureus', 'Squirrel monkey')


def test_partial_s3_listing_is_not_trusted(skeleton, monkeypatch):
    """A listing that fails halfway must not mark the remaining files as missing."""
    import http.client
    import io
    import urllib.request

    from tfgallery.sources import SkeletonSource

    page = (
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        '<IsTruncated>true</IsTruncated><NextContinuationToken>t</NextContinuationToken>'
        '<Contents><Key>tpl-Foo/tpl-Foo_res-01_T1w.nii.gz</Key><Size>10</Size>'
        '<ETag>"e"</ETag></Contents></ListBucketResult>'
    )

    def fake_urlopen(request, timeout=None):
        if 'continuation-token' in request.full_url:
            raise http.client.IncompleteRead(b'')
        return io.BytesIO(page.encode())

    monkeypatch.setattr(urllib.request, 'urlopen', fake_urlopen)
    templates = {t.id: t for t in SkeletonSource(skeleton).templates()}
    assert templates['Foo'].available is None  # unknown, not "only one file"


def test_gifti_kinds():
    """GIFTI data files are surface data; region surfaces are meshes (``_boundary``)."""
    assert parse('tpl-X_hemi-L_den-32k_atlas-Y_dseg.label.gii').kind == 'meshdata'
    assert parse('tpl-X_hemi-L_den-32k_desc-vaavg_midthickness.shape.gii').kind == 'meshdata'
    assert parse('tpl-NMT31Sym_atlas-CHARM_scale-3_label-ACC_boundary.surf.gii').kind == 'mesh'


def test_asset_licenses_in_the_index(tmp_path):
    from tfgallery.citations import CitationCache

    tpl = TemplateFiles(
        id='MNI152Lin',
        paths=[
            'tpl-MNI152Lin_res-01_T1w.nii.gz',
            'tpl-MNI152Lin_res-02_desc-SPM12_T1w.nii.gz',
            'tpl-MNI152Lin_res-02_desc-SPM12_T1w.json',
            'tpl-MNI152Lin_res-01_atlas-A_dseg.nii.gz',
            'tpl-MNI152Lin_atlas-A_dseg.json',
            'tpl-MNI152Lin_res-01_atlas-B_dseg.nii.gz',
        ],
        texts={
            'tpl-MNI152Lin_res-02_desc-SPM12_T1w.json': json.dumps(
                {'License': 'GPL-2.0-or-later'}
            ),
            'tpl-MNI152Lin_atlas-A_dseg.json': json.dumps({'License': 'CC-BY-4'}),
        },
        data_base_url='https://example.org/tpl-MNI152Lin/',
    )
    record = build_template(tpl, CitationCache(None), tmp_path, offline=True)
    assert 'asset_license' not in _row(record, 'tpl-MNI152Lin_res-01_T1w.nii.gz')
    assert _row(record, 'tpl-MNI152Lin_res-01_atlas-A_dseg.nii.gz')['asset_license']['id'] == (
        'CC-BY-4.0'
    )
    assert _row(record, 'tpl-MNI152Lin_res-01_atlas-B_dseg.nii.gz')['asset_license'] == {
        'status': 'unrecorded'
    }
    assert [(a['name'], a['id']) for a in record['asset_licenses']] == [
        ('tpl-MNI152Lin_res-02_desc-SPM12_T1w.nii.gz', 'GPL-2.0-or-later'),
        ('A', 'CC-BY-4.0'),
    ]


def test_default_view_with_bids_and_non_mr_images():
    from tfgallery.entities import parse
    from tfgallery.index import default_view

    # T2starw (BIDS) is an anatomical image, preferred over the CT/PET/diffusion maps
    paths = [
        'cohort-1/anat/tpl-X_cohort-1_res-1_T2starw.nii.gz',
        'cohort-1/anat/tpl-X_cohort-1_res-1_label-gm_probseg.nii.gz',
        'cohort-1/dwi/tpl-X_cohort-1_res-2_FA.nii.gz',
        'cohort-2/ct/tpl-X_cohort-2_res-1_ct.nii.gz',
    ]
    view = default_view([parse(p) for p in paths], {}, {})
    assert view['layers'] == ['cohort-1/anat/tpl-X_cohort-1_res-1_T2starw.nii.gz']

    # Without anatomical images or surfaces, any plain image will do (largest first)
    paths = [
        'tpl-Y_res-1_ct.nii.gz',
        'tpl-Y_res-1_trc-18FDG_pet.nii.gz',
        'tpl-Y_res-1_mask.nii.gz',
    ]
    sizes = {'tpl-Y_res-1_ct.nii.gz': 10, 'tpl-Y_res-1_trc-18FDG_pet.nii.gz': 20}
    view = default_view([parse(p) for p in paths], {}, sizes)
    assert view['kind'] == 'volume'
    assert view['layers'] == ['tpl-Y_res-1_trc-18FDG_pet.nii.gz']


def test_default_view_with_named_cohorts_and_sexes():
    from tfgallery.entities import parse
    from tfgallery.index import default_view

    # As CDIP: named cohorts, each with an average of all subjects and per-sex variants
    paths = [
        f'cohort-{c}/tpl-Z_cohort-{c}{sex}_res-01_T1w.nii.gz'
        for c in ('VAD', 'AD', 'CIE')
        for sex in ('', '_sex-F', '_sex-M')
    ]
    sizes = {p: (2 if 'sex-M' in p else 1) for p in paths}
    view = default_view([parse(p) for p in paths], {}, sizes)
    assert view['layers'] == ['cohort-AD/tpl-Z_cohort-AD_res-01_T1w.nii.gz']
