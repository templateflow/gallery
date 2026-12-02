"""The mkdocs plugin builds the gallery, the profiles and the mosaic."""

import json

import pytest

mkdocs_build = pytest.importorskip('mkdocs.commands.build')
from mkdocs.config import load_config  # noqa: E402


@pytest.fixture
def site(index, tmp_path):
    docs = tmp_path / 'docs'
    docs.mkdir()
    (docs / 'index.md').write_text('# Home\n\n<!-- tfgallery:mosaic -->\n')
    thumbs = index['dir'] / 'thumbs'
    thumbs.mkdir()
    (thumbs / 'Foo.png').write_bytes(b'\x89PNG\r\n\x1a\n')
    config_file = tmp_path / 'mkdocs.yml'
    config_file.write_text(
        'site_name: Test\n'
        'theme: {name: mkdocs}\n'
        'plugins:\n'
        '  - tfgallery:\n'
        f'      data_dir: {index["dir"]}\n'
        '      figure: assets/fig\n'
    )
    config = load_config(str(config_file), strict=True)
    mkdocs_build.build(config)
    return tmp_path / 'site'


def test_pages(site):
    assert (site / 'templates' / 'index.html').exists()
    for tid in ('Foo', 'Rat', 'Surf'):
        assert (site / 'templates' / tid / 'index.html').exists()
        payload = json.loads((site / 'templates' / '_data' / f'{tid}.json').read_text())
        assert payload['id'] == tid
    assert (site / 'tfgallery' / 'profile.js').exists()
    assert (site / 'templates' / '_data' / 'thumbs' / 'Foo.png').exists()


def test_profile_content(site):
    html = (site / 'templates' / 'Foo' / 'index.html').read_text()
    assert 'data-tfg-data="../_data/Foo.json"' in html
    assert 'RRID:SCR_000001' in html
    assert 'tflow.ls(&#39;Foo&#39;)' in html
    assert 'datalad get tpl-Foo/tpl-Foo_res-01_T1w.nii.gz' in html


def test_profile_controls(site):
    foo = (site / 'templates' / 'Foo' / 'index.html').read_text()
    # Atlases get their own tab, opened first; the view mode is a dropdown
    assert 'role="tablist"' in foo
    assert 'id="tfg-tab-atlases" aria-controls="tfg-pane-atlases" aria-selected="true"' in foo
    assert '<select data-view-select>' in foo
    assert 'data-scope="res"' in foo
    # No cohorts: no cohort selector
    assert 'data-scope="cohort"' not in foo
    rat = (site / 'templates' / 'Rat' / 'index.html').read_text()
    assert '<select data-scope="cohort" disabled>' in rat
    assert '<option value="2">cohort-2 · 8 to 12 weeks</option>' in rat
    payload = json.loads((site / 'templates' / '_data' / 'Rat.json').read_text())
    assert payload['cohorts'][0] == {'id': '1', 'label': 'cohort-1 · 4 to 8 weeks'}
    payload = json.loads((site / 'templates' / '_data' / 'Foo.json').read_text())
    assert [r['id'] for r in payload['resolutions']] == ['01', '02']


def test_metadata_is_escaped(site):
    html = (site / 'templates' / 'Rat' / 'index.html').read_text()
    assert '<script>alert(1)</script>' not in html
    assert '&lt;script&gt;alert(1)&lt;/script&gt; Rat' in html


def test_gallery_and_mosaic(site):
    gallery = (site / 'templates' / 'index.html').read_text()
    assert gallery.count('class="tfg-card"') == 3
    home = (site / 'index.html').read_text()
    assert 'tfgallery:mosaic' not in home
    # Only templates with a thumbnail are tiled
    assert home.count('class="tfg-tile tfg-tile--') == 1
    assert 'href="templates/Foo/"' in home
    assert 'href="assets/fig.png"' in home


def test_front_matter_with_non_bmp_characters():
    from mkdocs.utils import meta

    from tfgallery.plugin import _front_matter

    _, data = meta.get_data(_front_matter('X', ('navigation', 'toc'), 'Brain \U0001f9e0 "atlas"'))
    assert data == {
        'title': 'X',
        'description': 'Brain \U0001f9e0 "atlas"',
        'hide': ['navigation', 'toc'],
    }
