"""Pages of TemplateFlow 2.0: READMEs, atlas pages, documents, license texts, snippets."""

import json
import re
from html import unescape

import pytest

from tfgallery.documents import relative_path, render, uri_path
from tfgallery.index import build_index
from tfgallery.sources import SkeletonSource

mkdocs_build = pytest.importorskip('mkdocs.commands.build')
from mkdocs.config import load_config  # noqa: E402

KNOWN = {
    'docs/atlases/HOCPAL.md': '/atlases/HOCPAL/',
    'tpl-WHS/docs/atlases/Osen2019.md': 'atlases/Osen2019/',
    'tpl-fsLR/README.md': '/templates/fsLR/#about',
}


def test_markdown_is_sanitised():
    doc = render(
        '# Waxholm\n\n'
        'Text <N>, `tf::docs/atlases/HOCPAL.md`, tf:fsLR:README.md.'
        ' [Osen](docs/atlases/Osen2019.md)'
        ' [js](javascript:alert(1)) [JS](JaVaScRiPt:alert(1)) [data](data:text/html,x)'
        ' ![pixel](https://e.org/p.png) [up](../../x) [ok](https://a.org "T") [far](//e.org/x)\n'
        '<script>alert(1)</script>\n<div onclick="x">raw</div>\n\n'
        '## Methods\n\n### Detail `tf::docs/unknown.md`\n\n```\n<b>code</b>\n```\n',
        'tpl-WHS/README.md',
        KNOWN.get,
        level=3,
    )
    html = str(doc.html)
    assert doc.title == 'Waxholm'
    assert '<h1' not in html
    assert '<h3>Methods</h3>' in html
    assert '<h4>Detail <code>tf::docs/unknown.md</code></h4>' in html
    assert '<a href="/atlases/HOCPAL/"><code>tf::docs/atlases/HOCPAL.md</code></a>' in html
    assert '<a href="/templates/fsLR/#about">tf:fsLR:README.md</a>.' in html
    assert '<a href="atlases/Osen2019/">Osen</a>' in html
    assert '<a href="https://a.org" rel="noopener" title="T">ok</a>' in html
    # Raw HTML is escaped, never passed through; unsafe links and images are dropped
    assert '&lt;script&gt;' in html
    assert '&lt;N&gt;' in html
    assert '&lt;b&gt;code&lt;/b&gt;' in html
    assert '<script' not in html
    assert '<div' not in html
    assert '<img' not in html
    assert 'javascript' not in html.lower().replace('&lt;', '')
    assert 'data:' not in html
    assert 'e.org' not in html
    for text in ('js', 'JS', 'data', 'pixel', 'up', 'far'):
        assert f'<span>{text}</span>' in html


def test_uris_and_relative_links():
    assert uri_path('tf::docs/licenses/MIT.txt') == 'docs/licenses/MIT.txt'
    assert uri_path('tf:NMT31Sym:docs/atlases/D99.md') == 'tpl-NMT31Sym/docs/atlases/D99.md'
    for bad in ('tf::', 'tf::/etc/passwd', 'tf::docs/../x', 'tf::docs//x', 'tf::docs\\x'):
        assert uri_path(bad) is None
    assert relative_path('docs/atlases/A.md', 'B.md') == 'docs/atlases/B.md'
    assert relative_path('tpl-A/README.md', '../tpl-B/README.md') == 'tpl-B/README.md'
    assert relative_path('tpl-A/README.md', '/etc/passwd') is None
    assert relative_path('tpl-A/README.md', '../../x') is None


def _site(archive2, tmp_path, release=None, root=True, archive_url=None):
    source = SkeletonSource(
        archive2['v2'],
        list_s3=False,
        legacy_skeleton=archive2['legacy'],
        archive_root=archive2['root'] if root else None,
    )
    data_dir = tmp_path / 'data'
    build_index(source, data_dir, offline=True)
    docs = tmp_path / 'docs'
    docs.mkdir(exist_ok=True)
    (docs / 'index.md').write_text('# Home\n')
    config_file = tmp_path / 'mkdocs.yml'
    config_file.write_text(
        'site_name: Test\n'
        'theme: {name: mkdocs}\n'
        'plugins:\n'
        '  - tfgallery:\n'
        f'      data_dir: {data_dir}\n'
        + (f'      client_release: {release}\n' if release else '')
        + (f'      archive_url: {archive_url}\n' if archive_url else '')
    )
    mkdocs_build.build(load_config(str(config_file), strict=True))
    return tmp_path / 'site'


@pytest.fixture
def site2(archive2, tmp_path):
    return _site(archive2, tmp_path)


def _main(path):
    """The plugin's part of a built page."""
    html = path.read_text()
    return html[html.index('<div class="tfg') :]


def test_generated_pages(site2):
    for page in (
        'templates/Neo',
        'templates/Neo/atlases/Lobes',
        'templates/Neo/atlases/Tissue',
        'templates/Neo/licenses/LicenseRef-Lobes',
        'atlases/Shared',
        'licenses/CC0-1.0',
    ):
        assert (site2 / page / 'index.html').exists(), page
    # The atlas page of Lobes is its atlas page, not a separate document
    assert not (site2 / 'templates/Neo/docs').exists()


def test_profile_readme_and_clients(site2):
    html = _main(site2 / 'templates/Neo/index.html')
    about = html[html.index('id="about"') : html.index('id="publications"')]
    assert '<h1' not in about
    assert '<h3>Methods</h3>' in about
    assert '<a href="atlases/Lobes/"><code>tf:Neo:docs/atlases/Lobes.md</code></a>' in about
    assert '<a href="atlases/Lobes/">here</a>' in about
    assert '<a href="../../atlases/Shared/"><code>tf::docs/atlases/Shared.md</code></a>' in about
    assert '<a href="../../licenses/CC0-1.0/">tf::docs/licenses/CC0-1.0.txt</a>' in about
    assert '&lt;script&gt;' in about
    assert '<script' not in about
    assert '<img' not in about
    assert 'javascript' not in about
    assert 'etc/passwd' not in about
    assert '<a href="#about">About</a>' in html
    # One tab per client: 26.0 first (a pre-release), then 25.x with the earlier names
    tabs = re.findall(r'data-client="(\d+)">([^<]+)<', html)
    assert tabs == [('26', '26.0 (pre-release)'), ('25', '25.x')]
    assert 'pip install --pre templateflow' in html
    assert 'pip install &#34;templateflow&lt;26&#34;' in html
    assert '3 files of Neo had another name' in html
    pages = json.loads(re.search(r'data-tfg-pages="([^"]+)"', html).group(1).replace('&#34;', '"'))
    assert pages['atlases'] == {'Lobes': 'atlases/Lobes/', 'Tissue': 'atlases/Tissue/'}
    assert pages['licenses'] == {
        'template:LicenseRef-Lobes': 'licenses/LicenseRef-Lobes/',
        'archive:CC0-1.0': '../../licenses/CC0-1.0/',
    }


def test_client_release(archive2, tmp_path):
    site = _site(archive2, tmp_path, release='final')
    html = _main(site / 'templates/Neo/index.html')
    tabs = re.findall(r'data-client="(\d+)">([^<]+)<', html)
    assert tabs == [('26', '26.0'), ('25', '25.x (earlier)')]
    assert 'pip install templateflow' in html
    assert '--pre' not in html


def test_atlas_page(site2):
    html = _main(site2 / 'templates/Neo/atlases/Lobes/index.html')
    assert 'Lobes of the neonatal brain' in html
    assert 'Roe R' in html
    assert (
        '<a href="../../licenses/LicenseRef-Lobes/">Read the text of LicenseRef-Lobes</a>' in html
    )
    assert '<h2>About this atlas</h2>' in html
    # Each file opens in the viewer of the profile, over the image of its cohort
    view = re.search(
        r'tpl-Neo_cohort-40_atlas-Lobes_res-1_dseg.nii.gz</code>.*?href="([^"]+)"', html, re.DOTALL
    )
    assert unescape(view.group(1)) == (
        '../../#cohort=40&res=1&layers=cohort-40%2Ftpl-Neo_cohort-40_res-1_T1w.nii.gz,'
        'tpl-Neo_cohort-40_atlas-Lobes_res-1_dseg.nii.gz'
    )
    tissue = _main(site2 / 'templates/Neo/atlases/Tissue/index.html')
    assert '<a href="../../../../licenses/CC0-1.0/">Read the text of CC0-1.0</a>' in tissue
    assert 'About this atlas' not in tissue


def test_archive_links_without_the_archive(archive2, tmp_path):
    """Without the Archive's pages (previews), tf:: links go to the site that has them."""

    def about(site):
        html = _main(site / 'templates/Neo/index.html')
        return html[html.index('id="about"') : html.index('id="publications"')]

    plain = about(_site(archive2, tmp_path / 'plain', root=False))
    assert not (tmp_path / 'plain/site/atlases').exists()
    assert '<code>tf::docs/atlases/Shared.md</code>' in plain
    assert 'atlases/Shared/' not in plain
    linked = about(
        _site(archive2, tmp_path / 'linked', root=False, archive_url='https://example.org/')
    )
    assert (
        '<a href="https://example.org/atlases/Shared/"><code>tf::docs/atlases/Shared.md</code></a>'
        in linked
    )
    assert '<a href="https://example.org/licenses/CC0-1.0/">' in linked
    # The template's own pages stay on this site
    assert '<a href="atlases/Lobes/"><code>tf:Neo:docs/atlases/Lobes.md</code></a>' in linked


def test_license_and_shared_pages(site2):
    cc0 = _main(site2 / 'licenses/CC0-1.0/index.html')
    assert 'CC0 1.0 Universal' in cc0
    assert '<a href="../../templates/Neo/atlases/Tissue/">Tissue (Neo)</a>' in cc0
    own = _main(site2 / 'templates/Neo/licenses/LicenseRef-Lobes/index.html')
    assert 'Do not redistribute.' in own
    assert 'Lobes (Neo)' in own
    assert 'TemplateFlow has not summarized this license' in own
    shared = _main(site2 / 'atlases/Shared/index.html')
    assert 'No template of the Archive holds an atlas labelled Shared' in shared


def test_payload_leaves_atlas_publications_out(site2):
    payload = json.loads((site2 / 'templates/_data/Neo.json').read_text())
    assert all('references' not in a for a in payload['atlases'])
    dseg = next(f for f in payload['files'] if f['path'].endswith('Lobes_res-1_dseg.nii.gz'))
    assert dseg['formerly'] == ['tpl-Neo_cohort-40_res-01_atlas-v1_dseg.nii.gz']
    assert dseg['legacy_snippet'].startswith("tflow.get('Neo', cohort=40, resolution=1")
