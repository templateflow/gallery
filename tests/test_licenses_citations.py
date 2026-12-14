"""License normalization and citation formatting."""

import json

from tfgallery import licenses
from tfgallery.citations import CitationCache, extract_doi, format_citation, resolve_references


def test_curated_template():
    record = licenses.resolve('MNI152Lin', 'See LICENSE file', 'Base License\n...')
    assert record['id'] == 'LicenseRef-HPND-MNI'
    assert record['commercial'] is True
    assert record['curated'] is True
    assert record['also'][0]['id'] == 'GPL-2.0-or-later'


def test_metadata_win_over_the_curated_map():
    # An SPDX License field, or the SPDX line of LICENSE, comes before the curated entry
    assert licenses.resolve('MNI152Lin', 'LicenseRef-HPND-MNI')['curated'] is False
    header = 'SPDX-License-Identifier: LicenseRef-HPND-MNI\n\nCopyright ...'
    record = licenses.resolve('MNI152Lin', 'See LICENSE file', header)
    assert (record['id'], record['curated'], record['also']) == (
        'LicenseRef-HPND-MNI',
        False,
        [],
    )
    # Templates without a curated entry and without SPDX data are unclear
    unclear = licenses.resolve('MNI152NLin6Asym', 'See LICENSE file', 'FSL licence text')
    assert (unclear['id'], unclear['family']) == (None, 'unreviewed')


def test_spdx_expressions():
    fsl = licenses.resolve('X', 'LicenseRef-FMRIB-FSL')
    assert (fsl['label'], fsl['family'], fsl['commercial']) == (
        'FSL licence',
        'noncommercial',
        False,
    )
    both = licenses.resolve('X', 'CC0-1.0 AND LicenseRef-D99')
    assert (both['id'], both['family'], both['derivatives']) == (
        'CC0-1.0 AND LicenseRef-D99',
        'restricted',
        False,
    )
    either = licenses.resolve('X', 'MIT OR GPL-2.0-or-later')
    assert (either['family'], either['share_alike'], either['commercial']) == (
        'permissive',
        False,
        True,
    )
    # Unknown custom ids are shown as given, never dropped
    unknown = licenses.resolve('X', 'LicenseRef-Somewhere')
    assert (unknown['id'], unknown['label'], unknown['family']) == (
        'LicenseRef-Somewhere',
        'LicenseRef-Somewhere',
        'unreviewed',
    )
    assert licenses.parse_expression('MIT AND') is None
    assert licenses.parse_expression('(MIT') is None


def test_mixed_expressions_keep_their_grouping():
    # OR offers a choice: MIT alone allows commercial use
    choice = licenses.resolve('X', 'MIT OR (CC-BY-NC-4.0 AND LicenseRef-D99)')
    assert (choice['label'], choice['family'], choice['commercial']) == (
        'MIT OR (CC BY-NC 4.0 AND D99 terms)',
        'permissive',
        True,
    )
    assert choice['ids'] == ['MIT', 'CC-BY-NC-4.0', 'LicenseRef-D99']
    # AND binds tighter than OR, as in SPDX
    assert licenses.parse_tree('MIT OR CC-BY-NC-4.0 AND LicenseRef-D99') == licenses.parse_tree(
        'MIT OR (CC-BY-NC-4.0 AND LicenseRef-D99)'
    )
    # Every option of the AND applies
    both = licenses.resolve('X', '(MIT OR CC0-1.0) AND CC-BY-NC-4.0')
    assert (both['label'], both['family'], both['commercial']) == (
        '(MIT OR CC0 1.0) AND CC BY-NC 4.0',
        'noncommercial',
        False,
    )
    for broken in ('MIT OR', '(MIT AND)', 'MIT CC0-1.0', 'MIT WITH', '()', 'MIT) OR (CC0-1.0'):
        assert licenses.parse_tree(broken) is None, broken


def test_unknown_template_uses_aliases():
    assert licenses.resolve('NewTemplate', 'CC-BY 4.0')['id'] == 'CC-BY-4.0'
    assert licenses.resolve('NewTemplate', 'CC-by-nc-sa-4.0 International')['family'] == (
        'noncommercial'
    )
    unclear = licenses.resolve('NewTemplate', 'CC-BY')  # unversioned: not guessed
    assert unclear['family'] == 'unreviewed'
    assert unclear['raw'] == 'CC-BY'
    assert licenses.resolve('NewTemplate', ['CC0', 'MIT'])['raw'] == 'CC0; MIT'


def test_every_template_entry_is_defined():
    data = licenses._load()
    for name, entry in data['templates'].items():
        if entry.get('license'):
            assert entry['license'] in data['definitions'], name
    for spdx in data['aliases'].values():
        assert spdx in data['definitions']
    for spdx, definition in data['definitions'].items():
        assert definition['family'] in licenses.FAMILIES, spdx
        assert licenses.parse_expression(spdx) == ([spdx], ''), spdx
    # Only templates whose metadata cannot say (TemplateFlow 1.x) are curated
    assert list(data['templates']) == ['MNI152Lin']


def test_extract_doi():
    assert extract_doi('https://dx.doi.org/10.3389/fninf.2017.00001') == '10.3389/fninf.2017.00001'
    assert extract_doi('10.1038/nrn756') == '10.1038/nrn756'
    assert extract_doi('http://www.nitrc.org/projects/validate29') is None


CSL = {
    'type': 'article-journal',
    'title': 'Unbiased average age-appropriate atlases for pediatric studies',
    'container-title': 'NeuroImage',
    'volume': '54',
    'issue': '1',
    'page': '313–327',
    'issued': {'date-parts': [[2011, 1]]},
    'author': [{'family': 'Fonov', 'given': 'Vladimir'}, {'family': 'Evans', 'given': 'Alan C.'}],
}


def test_format_citation():
    assert format_citation(CSL) == (
        'Fonov V, Evans AC (2011). Unbiased average age-appropriate atlases for pediatric '
        'studies. NeuroImage, 54(1), 313-327.'
    )


def test_resolve_from_cache(tmp_path):
    cache_file = tmp_path / 'cache.json'
    cache_file.write_text(json.dumps({'10.1000/abc': {'csl': CSL, 'bibtex': '@article{x}'}}))
    refs = resolve_references(
        ['doi:10.1000/abc', 'https://example.org'], CitationCache(cache_file), offline=True
    )
    assert refs[0]['citation'].startswith('Fonov V, Evans AC (2011)')
    assert refs[0]['bibtex'] == '@article{x}'
    assert refs[0]['url'] == 'https://doi.org/10.1000/abc'
    assert refs[1] == {
        'raw': 'https://example.org',
        'doi': None,
        'url': 'https://example.org',
        'citation': None,
        'bibtex': None,
    }


def test_asset_licenses():
    template = licenses.resolve('MNI152NLin2009cAsym', 'LicenseRef-HPND-MNI')
    # Sidecar License fields
    assert licenses.asset(template, {}, 'See LICENSE file', is_atlas=True) is None
    mial = licenses.asset(template, {'atlas': 'MIAL67ThalamicNuclei'}, 'CC-BY-4', is_atlas=True)
    assert (mial['status'], mial['id'], mial['source']) == ('different', 'CC-BY-4.0', 'metadata')
    own = licenses.asset(template, {}, 'Property of the Brainnetome Center', is_atlas=True)
    assert (own['status'], own['label'], own['family']) == ('different', 'Own terms', 'unreviewed')
    assert own['raw'].startswith('Property')
    # No information: atlases are unrecorded, other files follow the template
    assert licenses.asset(template, {'atlas': 'Schaefer2018'}, None, is_atlas=True) == {
        'status': 'unrecorded'
    }
    assert licenses.asset(template, {'res': '01'}, None) is None
    # Curated subsets
    mni152lin = licenses.resolve('MNI152Lin', 'See LICENSE file')
    spm = licenses.asset(mni152lin, {'res': '02', 'desc': 'SPM12'})
    assert (spm['status'], spm['id'], spm['source']) == (
        'different',
        'GPL-2.0-or-later',
        'curated',
    )
    assert licenses.asset(mni152lin, {'res': '02', 'desc': 'brain'}) is None
    # The license of the atlas (TemplateFlow 2.0), after the file's own sidecar
    atlas = licenses.from_expression('CC-BY-SA-4.0')
    found = licenses.asset(template, {'atlas': 'HOCPA'}, None, is_atlas=True, atlas_license=atlas)
    assert (found['status'], found['id'], found['source']) == (
        'different',
        'CC-BY-SA-4.0',
        'atlas',
    )
    found = licenses.asset(template, {}, 'CC-BY-4.0', is_atlas=True, atlas_license=atlas)
    assert (found['id'], found['source']) == ('CC-BY-4.0', 'metadata')
    # Same license as the template
    assert licenses.asset(template, {}, 'MNI license', is_atlas=True)['status'] == 'different'
    assert licenses.asset(template, {}, 'LicenseRef-HPND-MNI')['status'] == 'same'
    cc = licenses.resolve('NKI', 'CC BY 4.0')
    assert licenses.asset(cc, {}, 'CC-BY-4.0', is_atlas=True)['status'] == 'same'
