"""License normalization and citation formatting."""

import json

from tfgallery import licenses
from tfgallery.citations import CitationCache, extract_doi, format_citation, resolve_references


def test_license_from_the_metadata():
    # An SPDX License field, or the SPDX line of LICENSE
    record = licenses.resolve('LicenseRef-HPND-MNI')
    assert (record['id'], record['commercial']) == ('LicenseRef-HPND-MNI', True)
    header = 'SPDX-License-Identifier: LicenseRef-HPND-MNI\n\nCopyright ...'
    assert licenses.resolve('See LICENSE file', header)['id'] == 'LicenseRef-HPND-MNI'
    # Without SPDX data (TemplateFlow 1.x), the license is unclear
    unclear = licenses.resolve('See LICENSE file', 'FSL licence text')
    assert (unclear['id'], unclear['family']) == (None, 'unreviewed')
    assert not {'curated', 'also', 'note'} & set(unclear)


def test_spdx_expressions():
    fsl = licenses.resolve('LicenseRef-FMRIB-FSL')
    assert (fsl['label'], fsl['family'], fsl['commercial']) == (
        'FSL licence',
        'noncommercial',
        False,
    )
    both = licenses.resolve('CC0-1.0 AND LicenseRef-D99')
    assert (both['id'], both['family'], both['derivatives']) == (
        'CC0-1.0 AND LicenseRef-D99',
        'restricted',
        False,
    )
    either = licenses.resolve('MIT OR GPL-2.0-or-later')
    assert (either['family'], either['share_alike'], either['commercial']) == (
        'permissive',
        False,
        True,
    )
    # Unknown custom ids are shown as given, never dropped
    unknown = licenses.resolve('LicenseRef-Somewhere')
    assert (unknown['id'], unknown['label'], unknown['family']) == (
        'LicenseRef-Somewhere',
        'LicenseRef-Somewhere',
        'unreviewed',
    )
    assert licenses.parse_expression('MIT AND') is None
    assert licenses.parse_expression('(MIT') is None


def test_mixed_expressions_keep_their_grouping():
    # OR offers a choice: MIT alone allows commercial use
    choice = licenses.resolve('MIT OR (CC-BY-NC-4.0 AND LicenseRef-D99)')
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
    both = licenses.resolve('(MIT OR CC0-1.0) AND CC-BY-NC-4.0')
    assert (both['label'], both['family'], both['commercial']) == (
        '(MIT OR CC0 1.0) AND CC BY-NC 4.0',
        'noncommercial',
        False,
    )
    for broken in ('MIT OR', '(MIT AND)', 'MIT CC0-1.0', 'MIT WITH', '()', 'MIT) OR (CC0-1.0'):
        assert licenses.parse_tree(broken) is None, broken


def test_unknown_template_uses_aliases():
    assert licenses.resolve('CC-BY 4.0')['id'] == 'CC-BY-4.0'
    assert licenses.resolve('CC-by-nc-sa-4.0 International')['family'] == ('noncommercial')
    unclear = licenses.resolve('CC-BY')  # unversioned: not guessed
    assert unclear['family'] == 'unreviewed'
    assert unclear['raw'] == 'CC-BY'
    assert licenses.resolve(['CC0', 'MIT'])['raw'] == 'CC0; MIT'


def test_every_alias_is_defined():
    data = licenses._load()
    # Licenses come from the metadata only: no curated licenses of templates
    assert sorted(data) == ['aliases', 'definitions']
    for spdx in data['aliases'].values():
        assert spdx in data['definitions']
    for spdx, definition in data['definitions'].items():
        assert definition['family'] in licenses.FAMILIES, spdx
        assert licenses.parse_expression(spdx) == ([spdx], ''), spdx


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
    template = licenses.resolve('LicenseRef-HPND-MNI')
    # Sidecar License fields
    assert licenses.asset(template, 'See LICENSE file', is_atlas=True) is None
    mial = licenses.asset(template, 'CC-BY-4', is_atlas=True)
    assert (mial['status'], mial['id'], mial['source']) == ('different', 'CC-BY-4.0', 'metadata')
    own = licenses.asset(template, 'Property of the Brainnetome Center', is_atlas=True)
    assert (own['status'], own['label'], own['family']) == ('different', 'Own terms', 'unreviewed')
    assert own['raw'].startswith('Property')
    # No information: atlases are unrecorded, other files follow the template
    assert licenses.asset(template, None, is_atlas=True) == {'status': 'unrecorded'}
    assert licenses.asset(template, None) is None
    # A subset of files with its own license (MNI152Lin's SPM12 images)
    spm = licenses.asset(template, 'GPL-2.0-or-later')
    assert (spm['status'], spm['id'], spm['source']) == (
        'different',
        'GPL-2.0-or-later',
        'metadata',
    )
    # The license of the atlas (TemplateFlow 2.0), after the file's own sidecar
    atlas = licenses.from_expression('CC-BY-SA-4.0')
    found = licenses.asset(template, None, is_atlas=True, atlas_license=atlas)
    assert (found['status'], found['id'], found['source']) == (
        'different',
        'CC-BY-SA-4.0',
        'atlas',
    )
    found = licenses.asset(template, 'CC-BY-4.0', is_atlas=True, atlas_license=atlas)
    assert (found['id'], found['source']) == ('CC-BY-4.0', 'metadata')
    # Same license as the template
    assert licenses.asset(template, 'MNI license', is_atlas=True)['status'] == 'different'
    assert licenses.asset(template, 'LicenseRef-HPND-MNI')['status'] == 'same'
    cc = licenses.resolve('CC BY 4.0')
    assert licenses.asset(cc, 'CC-BY-4.0', is_atlas=True)['status'] == 'same'
