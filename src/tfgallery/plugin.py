"""The ``tfgallery`` mkdocs plugin: gallery page, one profile page per template, mosaic.

Pages are generated from ``templates.json`` (see ``tfgallery index``): the gallery, one
profile per template, one page per atlas of each template, the other Markdown documents
and the license texts of each template (``docs/``), and the shared atlas pages and license
texts of the Archive. Their HTML is rendered with the plugin's own Jinja environment
(autoescaping on: template metadata is untrusted on the intake site; Markdown goes through
``documents.render``) and replaces the page content in ``on_page_content``.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import jinja2
import yaml
from mkdocs.config import base
from mkdocs.config import config_options as c
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.plugins import BasePlugin
from mkdocs.structure.files import File, Files, InclusionLevel
from mkdocs.structure.pages import Page
from mkdocs.utils import get_relative_url

from . import NIIVUE_URL, licenses
from .documents import Resolver, render
from .index import SECTION_TITLES

LOGGER = logging.getLogger('mkdocs.plugins.tfgallery')
MOSAIC_MARKER = '<!-- tfgallery:mosaic -->'
STATIC_PREFIX = 'tfgallery'
# Explicit: mkdocs excludes /templates/ (the default route) unless told otherwise
INCLUDED = InclusionLevel.INCLUDED
NOT_IN_NAV = InclusionLevel.NOT_IN_NAV
#: Documents of a template that get a page (no '..', no odd characters: paths are untrusted)
DOC_PAGE = re.compile(r'docs/(?:[A-Za-z0-9][A-Za-z0-9._+-]*/)*[A-Za-z0-9][A-Za-z0-9._+-]*\.md')
LICENSE_TEXT = re.compile(r'docs/licenses/(?P<id>[A-Za-z0-9][A-Za-z0-9.+-]*)\.txt')
ATLAS_PAGE = re.compile(r'docs/atlases/(?P<label>[A-Za-z0-9][A-Za-z0-9+-]*)\.md')
#: The python clients the profiles give snippets for (``client_release``: is 26.0 out?)
CLIENTS = {
    'prerelease': (
        ('26', '26.0 (pre-release)', 'pip install --pre templateflow'),
        ('25', '25.x', 'pip install "templateflow<26"'),
    ),
    'final': (
        ('26', '26.0', 'pip install templateflow'),
        ('25', '25.x (earlier)', 'pip install "templateflow<26"'),
    ),
}


class GalleryConfig(base.Config):
    data_dir = c.Type(str)
    """Folder with ``templates.json``, ``luts/`` and ``thumbs/`` (relative to mkdocs.yml)."""
    route = c.Type(str, default='templates')
    title = c.Type(str, default='Templates')
    intro = c.Optional(c.Type(str))
    banner = c.Optional(c.Type(str))
    """Notice shown on every gallery page (e.g. for templates under review)."""
    niivue_url = c.Type(str, default=NIIVUE_URL)
    datalad_url = c.Type(str, default='https://github.com/templateflow/templateflow.git')
    size_guard_mb = c.Type(int, default=100)
    # Ask before loading images that take more memory once decompressed (e.g. 4D atlases)
    memory_guard_mb = c.Type(int, default=1000)
    figure = c.Optional(c.Type(str))
    """Site path of the composite figure without extension (download links in the mosaic)."""
    atlas_route = c.Type(str, default='atlases')
    """Where the shared atlas pages of the Archive (``docs/atlases/<label>.md``) go."""
    license_route = c.Type(str, default='licenses')
    """Where the license texts of the Archive (``docs/licenses/<id>.txt``) go."""
    client_release = c.Choice(('prerelease', 'final'), default='prerelease')
    """Whether the python client 26.0 is a pre-release (labels and install lines)."""
    archive_url = c.Optional(c.Type(str))
    """A site that serves the Archive's pages (e.g. https://www.templateflow.org), for links
    to the shared atlas pages and license texts of an index without them (previews)."""


def _environment() -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.PackageLoader('tfgallery', 'templates'),
        autoescape=jinja2.select_autoescape(default=True, default_for_string=True),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=jinja2.ChainableUndefined,
    )
    env.filters['filesize'] = filesize
    # Copyable commands: quote values for the shell and for Python
    env.filters['shquote'] = lambda v: shlex.quote(str(v))
    env.filters['pyrepr'] = lambda v: repr(str(v))
    env.filters['tojson_attr'] = lambda v: json.dumps(v, separators=(',', ':'))
    return env


def filesize(value: Any) -> str:
    if value is None:
        return ''
    size = float(value)
    for unit in ('B', 'kB', 'MB', 'GB'):
        if size < 1000 or unit == 'GB':
            return f'{size:.0f} {unit}' if unit == 'B' else f'{size:.1f} {unit}'
        size /= 1000
    return ''


class GalleryPlugin(BasePlugin[GalleryConfig]):
    def __init__(self) -> None:
        self.index: dict[str, Any] = {}
        self.data_dir = Path()
        self.pages: dict[str, dict[str, Any]] = {}
        #: Where each file of the Archive is shown: a site path, or the URL of the file
        self.targets: dict[str, str] = {}
        self.env = _environment()

    # -- Configuration ------------------------------------------------------------------

    def on_config(self, config: MkDocsConfig) -> MkDocsConfig:
        if not self.config.data_dir:
            raise PluginError('tfgallery: set "data_dir" to the folder holding templates.json')
        root = Path(config.config_file_path or '.').parent
        self.data_dir = (root / self.config.data_dir).resolve()
        index_path = self.data_dir / 'templates.json'
        if not index_path.exists():
            raise PluginError(f'tfgallery: {index_path} not found (run "tfgallery index")')
        self.index = json.loads(index_path.read_text())
        self.route = self.config.route.strip('/')
        self.atlas_route = self.config.atlas_route.strip('/')
        self.license_route = self.config.license_route.strip('/')
        self.archive_url = (self.config.archive_url or '').rstrip('/')
        config.extra_css.append(f'{STATIC_PREFIX}/tfgallery.css')
        return config

    # -- Files --------------------------------------------------------------------------

    def on_files(self, files: Files, config: MkDocsConfig) -> Files:
        static_root = resources.files('tfgallery').joinpath('static')
        with resources.as_file(static_root) as static_dir:
            for path in sorted(Path(static_dir).rglob('*')):
                if path.is_file():
                    rel = path.relative_to(static_dir).as_posix()
                    self._add(
                        files,
                        File.generated(config, rel, abs_src_path=str(path), inclusion=INCLUDED),
                    )

        data_prefix = f'{self.route}/_data'
        for sub in ('luts', 'thumbs'):
            folder = self.data_dir / sub
            if folder.is_dir():
                for path in sorted(folder.rglob('*')):
                    if path.is_file() and path.suffix in ('.json', '.webp', '.png'):
                        rel = f'{data_prefix}/{sub}/{path.relative_to(folder).as_posix()}'
                        self._add(
                            files,
                            File.generated(
                                config, rel, abs_src_path=str(path), inclusion=INCLUDED
                            ),
                        )

        self.pages = {f'{self.route}/index.md': {'kind': 'gallery'}}
        self.targets = {}
        gallery_front = _front_matter(self.config.title, hide=('toc',))
        self._add(
            files,
            File.generated(
                config, f'{self.route}/index.md', content=gallery_front, inclusion=INCLUDED
            ),
        )
        for record in self.index['templates']:
            self._page(
                files,
                config,
                f'{self.route}/{record["id"]}/',
                {'kind': 'profile', 'record': record},
                record['id'],
                record['name'],
            )
            self._template_pages(files, config, record)
            payload = self._payload(record)
            self._add(
                files,
                File.generated(
                    config,
                    f'{data_prefix}/{record["id"]}.json',
                    content=json.dumps(payload, separators=(',', ':')),
                    inclusion=INCLUDED,
                ),
            )
        self._archive_pages(files, config)
        return files

    def _page(
        self,
        files: Files,
        config: MkDocsConfig,
        url: str,
        context: dict[str, Any],
        title: str,
        description: str | None = None,
    ) -> None:
        """A generated page at the site path ``url`` (ending in a slash)."""
        uri = f'{url}index.md'
        self.pages[uri] = context
        front = _front_matter(title, hide=('navigation', 'toc'), description=description)
        self._add(files, File.generated(config, uri, content=front, inclusion=NOT_IN_NAV))

    def _template_pages(self, files: Files, config: MkDocsConfig, record: dict[str, Any]) -> None:
        """The pages of a template's atlases, documents and license texts; where its files
        are shown (``targets``)."""
        tid = record['id']
        base = f'{self.route}/{tid}/'
        prefix = f'tpl-{tid}/'
        docs = record.get('docs') or {}
        url = record.get('data_base_url') or ''
        # Files: their URL (sidecars are attached to the file they describe)
        for row in record['files']:
            for path in (row['path'], row.get('tsv'), row.get('json')):
                if path and url:
                    self.targets[prefix + path] = url + quote(path)
        self.targets[prefix + 'README.md'] = base + ('#about' if record.get('readme') else '')
        self.targets[prefix + 'LICENSE'] = base + '#license'
        self.targets[prefix + 'template_description.json'] = base + '#overview'
        atlas_docs = set()
        for atlas in record['atlases']:
            family = atlas['family']
            page = f'{base}atlases/{family}/'
            name = (atlas.get('meta') or {}).get('Name')
            self._page(
                files,
                config,
                page,
                {'kind': 'atlas', 'record': record, 'atlas': atlas},
                f'{family} ({tid})',
                name if isinstance(name, str) else None,
            )
            for doc in {atlas.get('readme'), f'docs/atlases/{family}.md'}:
                if doc and doc in docs:
                    self.targets[prefix + doc] = page
                    atlas_docs.add(doc)
        for path, text in docs.items():
            found = LICENSE_TEXT.fullmatch(path)
            if found:
                page = f'{base}licenses/{found["id"]}/'
                self._page(
                    files,
                    config,
                    page,
                    {'kind': 'license', 'id': found['id'], 'text': text, 'record': record},
                    f'{found["id"]} ({tid})',
                )
                self.targets[prefix + path] = page
            elif DOC_PAGE.fullmatch(path) and path not in atlas_docs:
                page = f'{base}{path.removesuffix(".md")}/'
                self._page(
                    files,
                    config,
                    page,
                    {'kind': 'document', 'record': record, 'path': path, 'text': text},
                    f'{path.rsplit("/", 1)[-1].removesuffix(".md")} ({tid})',
                )
                self.targets[prefix + path] = page

    def _archive_pages(self, files: Files, config: MkDocsConfig) -> None:
        """The shared atlas pages and license texts at the root of the Archive."""
        archive = self.index.get('archive') or {}
        for path, text in sorted((archive.get('docs') or {}).items()):
            atlas = ATLAS_PAGE.fullmatch(path)
            text_of = LICENSE_TEXT.fullmatch(path)
            if atlas:
                page = f'{self.atlas_route}/{atlas["label"]}/'
                context = {'kind': 'shared_atlas', 'label': atlas['label'], 'text': text}
                self._page(files, config, page, context, atlas['label'])
            elif text_of:
                page = f'{self.license_route}/{text_of["id"]}/'
                context = {'kind': 'license', 'id': text_of['id'], 'text': text, 'record': None}
                self._page(files, config, page, context, text_of['id'])
            else:
                continue
            self.targets[path] = page

    @staticmethod
    def _add(files: Files, file: File) -> None:
        existing = files.get_file_from_path(file.src_uri)
        if existing is not None:
            LOGGER.warning('tfgallery: replacing %s', file.src_uri)
            files.remove(existing)
        files.append(file)

    def _payload(self, record: dict[str, Any]) -> dict[str, Any]:
        """Data the profile page's JavaScript fetches."""
        keep = (
            'path',
            'name',
            'kind',
            'section',
            'size',
            'suffix',
            'ext',
            'entities',
            'family',
            'snippet',
            'snippet_exact',
            'tsv',
            'json',
            'lut',
            'frames',
            'missing',
            'missing_reason',
            'asset_license',
            'formerly',
            'legacy_name',
            'legacy_snippet',
            'legacy_snippet_exact',
            'needs_26',
        )
        lic = record['license']
        return {
            'id': record['id'],
            'base': record['data_base_url'],
            'default': record['default'],
            'sections': SECTION_TITLES,
            # The atlas cards (their publications are on the atlas pages)
            'atlases': [
                {k: v for k, v in a.items() if k != 'references'} for a in record['atlases']
            ],
            # Labels for the cohort and resolution selectors
            'cohorts': [{'id': c['id'], 'label': c['label']} for c in record.get('cohorts', [])],
            'resolutions': [
                {'id': r['id'], 'label': r['label'], 'zooms': r.get('zooms')}
                for r in record.get('resolutions', [])
                if r.get('id') is not None
            ],
            'files': [{k: f[k] for k in keep if f.get(k) is not None} for f in record['files']],
            # How files that are listed but not served are labelled
            'missing_label': 'not in preview'
            if self.index.get('source', {}).get('kind') == 'dataset'
            else 'missing',
            'guard': self.config.size_guard_mb * 1000**2,
            'memory_guard': self.config.memory_guard_mb * 1000**2,
            # The template's license: the page compares it with the licenses of the files shown
            'license': {
                k: lic.get(k)
                for k in (
                    'id',
                    'label',
                    'family',
                    'url',
                    'commercial',
                    'attribution',
                    'share_alike',
                    'derivatives',
                )
            },
        }

    # -- Pages --------------------------------------------------------------------------

    def on_page_content(
        self, html: str, page: Page, config: MkDocsConfig, files: Files
    ) -> str | None:
        context = self.pages.get(page.file.src_uri)
        if context is not None:
            render_page = {
                'gallery': self._render_gallery,
                'profile': self._render_profile,
                'atlas': self._render_atlas,
                'document': self._render_document,
                'license': self._render_license,
                'shared_atlas': self._render_shared_atlas,
            }[context['kind']]
            return render_page(page, context)
        if MOSAIC_MARKER in html:
            return html.replace(MOSAIC_MARKER, self._render_mosaic(page))
        return html

    def _urls(self, page: Page) -> dict[str, Any]:
        def rel(target: str) -> str:
            return get_relative_url(target, page.url)

        return {
            'rel': rel,
            'static': rel(STATIC_PREFIX),
            'data': rel(f'{self.route}/_data'),
            'gallery': rel(f'{self.route}/'),
            'profile': lambda tid: rel(f'{self.route}/{tid}/'),
            'thumb': self._thumb_url(rel),
        }

    def _thumb_url(self, rel):
        thumbs = self.data_dir / 'thumbs'

        def thumb(tid: str) -> str | None:
            for ext in ('webp', 'png'):
                if (thumbs / f'{tid}.{ext}').exists():
                    return rel(f'{self.route}/_data/thumbs/{tid}.{ext}')
            return None

        return thumb

    def _common(self, page: Page) -> dict[str, Any]:
        return {
            'urls': self._urls(page),
            'cfg': self.config,
            'source': self.index.get('source', {}),
            'tf_citation': self.index.get('templateflow_citation'),
        }

    def _render_gallery(self, page: Page, context: dict[str, Any]) -> str:
        templates = self.index['templates']
        facets = {
            'species': sorted({t['species_common'] or 'Unknown' for t in templates}),
            'modality': sorted(
                {m for t in templates for m in (t['modalities'] or [])}
                | ({'Surface'} if any(t['kind'] != 'volume' for t in templates) else set())
            ),
            'license': [
                f
                for f in (
                    'public-domain',
                    'permissive',
                    'attribution',
                    'share-alike',
                    'noncommercial',
                    'restricted',
                    'unreviewed',
                )
                if any(t['license']['family'] == f for t in templates)
            ],
        }
        return self.env.get_template('gallery.html').render(
            templates=templates, facets=facets, **self._common(page)
        )

    def _resolver(self, page: Page) -> Resolver:
        """URLs of the files of the Archive, from ``page``."""

        def resolve(path: str) -> str | None:
            target = self.targets.get(path) or self._archive_link(path)
            if target is None or '://' in target:
                return target
            where, _, fragment = target.partition('#')
            url = get_relative_url(where, page.url)
            return f'{url}#{fragment}' if fragment else url

        return resolve

    def _archive_link(self, path: str) -> str | None:
        """The page of an Archive file on ``archive_url``, when this site has none."""
        if not self.archive_url:
            return None
        if atlas := ATLAS_PAGE.fullmatch(path):
            return f'{self.archive_url}/{self.atlas_route}/{atlas["label"]}/'
        if text := LICENSE_TEXT.fullmatch(path):
            return f'{self.archive_url}/{self.license_route}/{text["id"]}/'
        return None

    def _page_url(self, page: Page, path: str) -> str | None:
        """The URL of a generated page (``path``: its site path), from ``page``."""
        return get_relative_url(path, page.url) if f'{path}index.md' in self.pages else None

    def _license_url(self, page: Page, text: dict[str, str], tid: str) -> str | None:
        """The page of a license text: ``{id, scope, path}`` of ``index.license_texts``."""
        if text['scope'] == 'template':
            return self._page_url(page, f'{self.route}/{tid}/licenses/{text["id"]}/')
        return self._page_url(page, f'{self.license_route}/{text["id"]}/')

    def _render_profile(self, page: Page, context: dict[str, Any]) -> str:
        record = context['record']
        tid = record['id']
        about = None
        if record.get('readme'):
            about = render(
                record['readme'], f'tpl-{tid}/README.md', self._resolver(page), level=3
            ).html
        pages = {
            'atlases': {
                a['family']: self._page_url(page, f'{self.route}/{tid}/atlases/{a["family"]}/')
                for a in record['atlases']
            },
            'licenses': {
                f'{text["scope"]}:{text["id"]}': self._license_url(page, text, tid)
                for a in record['atlases']
                for text in (a.get('license') or {}).get('texts') or []
            },
        }
        return self.env.get_template('profile.html').render(
            t=record,
            about=about,
            pages=pages,
            clients=self._clients(record),
            **self._common(page),
        )

    def _clients(self, record: dict[str, Any]) -> list[dict[str, Any]]:
        """The Python block of "Get it", for each client (only 26.0 without legacy names)."""
        tid = repr(str(record['id']))
        view = record.get('default') or {}
        first = view.get('layers', [None])[0]
        shown = next((f for f in record['files'] if f['path'] == first), None)
        legacy = bool(self.index.get('source', {}).get('legacy_names'))
        out = []
        for key, label, install in CLIENTS[self.config.client_release]:
            if key == '25' and not legacy:
                continue
            lines = ['from templateflow import api as tflow', '']
            lines.append(f'# List the files of {record["id"]}')
            lines.append(f'tflow.ls({tid})')
            get = (shown or {}).get('snippet' if key == '26' else 'legacy_snippet')
            if get:
                lines += ['', '# Download the image shown in the viewer', get]
            elif key == '25' and (shown or {}).get('needs_26'):
                lines += ['', '# The image shown in the viewer is new in TemplateFlow 2.0']
            lines += ['', "# The template's metadata", f'tflow.get_metadata({tid})']
            out.append(
                {
                    'key': key,
                    'label': label,
                    'install': install,
                    'code': '\n'.join(lines),
                    'new': (record.get('legacy') or {}).get('new', 0),
                    'renamed': (record.get('legacy') or {}).get('renamed', 0),
                }
            )
        return out

    def _view_url(self, page: Page, record: dict[str, Any], row: dict[str, Any]) -> str | None:
        """A link that opens ``row`` in the template's viewer (over the image it fits)."""
        if row['kind'] not in ('volume', 'mesh', 'meshdata') or row.get('missing'):
            return None
        entities = row.get('entities') or {}
        layers = [row['path']]
        params = {k: entities[k] for k in ('cohort', 'res', 'den') if entities.get(k)}
        view = record.get('default') or {}
        if row['kind'] == 'volume' and view.get('kind') == 'volume':
            variants = view.get('variants') or [{'path': p} for p in view.get('layers', [])[:1]]

            def fits(v: dict[str, Any], key: str) -> bool:
                return not entities.get(key) or str(v.get(key)) == str(entities.get(key))

            background = next(
                (v for v in variants if fits(v, 'cohort') and fits(v, 'res')),
                next((v for v in variants if fits(v, 'cohort')), None),
            )
            if background and background['path'] != row['path']:
                layers.insert(0, background['path'])
        hash_ = urlencode(params)
        encoded = ','.join(quote(p, safe='').replace('~', '%7E') for p in layers)
        profile = get_relative_url(f'{self.route}/{record["id"]}/', page.url)
        return f'{profile}#{hash_ + "&" if hash_ else ""}layers={encoded}'

    def _render_atlas(self, page: Page, context: dict[str, Any]) -> str:
        record, atlas = context['record'], context['atlas']
        tid = record['id']
        family = atlas['family']
        resolve = self._resolver(page)
        doc = None
        readme = atlas.get('readme') or f'docs/atlases/{family}.md'
        text = (record.get('docs') or {}).get(readme)
        if text:
            doc = render(text, f'tpl-{tid}/{readme}', resolve, level=2)
        lic = atlas.get('license')
        texts = [
            {**text, 'url': self._license_url(page, text, tid)}
            for text in (lic or {}).get('texts') or []
        ]
        rows = [r for r in record['files'] if r.get('family') == family]
        derived = atlas.get('derived_from')
        return self.env.get_template('atlas.html').render(
            t=record,
            atlas=atlas,
            meta=atlas.get('meta') or {},
            lic=lic,
            # Without a license of its own: same as the template's, or not recorded (1.x)
            unrecorded=any(
                (r.get('asset_license') or {}).get('status') == 'unrecorded' for r in rows
            ),
            license_texts=texts,
            doc=doc,
            files=[{**r, 'view': self._view_url(page, record, r)} for r in rows],
            shared=self._page_url(page, f'{self.atlas_route}/{family}/'),
            derived_from={
                'label': derived,
                'url': self._page_url(page, f'{self.route}/{tid}/atlases/{derived}/'),
            }
            if derived
            else None,
            profile=get_relative_url(f'{self.route}/{tid}/', page.url),
            **self._common(page),
        )

    def _render_document(self, page: Page, context: dict[str, Any]) -> str:
        record = context['record']
        doc = render(
            context['text'], f'tpl-{record["id"]}/{context["path"]}', self._resolver(page), level=2
        )
        return self.env.get_template('document.html').render(
            t=record,
            path=context['path'],
            doc=doc,
            profile=get_relative_url(f'{self.route}/{record["id"]}/', page.url),
            **self._common(page),
        )

    def _render_shared_atlas(self, page: Page, context: dict[str, Any]) -> str:
        label = context['label']
        doc = render(context['text'], f'docs/atlases/{label}.md', self._resolver(page), level=2)
        holders = [
            {
                'record': t,
                'atlas': a,
                'url': self._page_url(page, f'{self.route}/{t["id"]}/atlases/{label}/'),
            }
            for t in self.index['templates']
            for a in t['atlases']
            if a['family'] == label
        ]
        return self.env.get_template('shared_atlas.html').render(
            label=label, doc=doc, holders=holders, **self._common(page)
        )

    def _render_license(self, page: Page, context: dict[str, Any]) -> str:
        """A license text: of a template (``record``) or of the Archive (``record`` None)."""
        license_id = context['id']
        record = context['record']
        scope = [record] if record else self.index['templates']
        users = []
        for t in scope:
            lic = t['license']
            if license_id in (lic.get('ids') or [lic.get('id')]):
                users.append(
                    {'name': t['id'], 'url': self._page_url(page, f'{self.route}/{t["id"]}/')}
                )
            for a in t['atlases']:
                texts = (a.get('license') or {}).get('texts') or []
                if any(
                    x['id'] == license_id and (x['scope'] == 'template') == bool(record)
                    for x in texts
                ):
                    users.append(
                        {
                            'name': f'{a["family"]} ({t["id"]})',
                            'url': self._page_url(
                                page, f'{self.route}/{t["id"]}/atlases/{a["family"]}/'
                            ),
                        }
                    )
        return self.env.get_template('license.html').render(
            lic=licenses.definition(license_id),
            text=context['text'],
            t=record,
            users=users,
            profile=get_relative_url(f'{self.route}/{record["id"]}/', page.url)
            if record
            else None,
            **self._common(page),
        )

    def _render_mosaic(self, page: Page) -> str:
        templates = self.index['templates']
        groups = [
            ('mni', 'MNI portfolio', [t for t in templates if t['group'] == 'mni']),
            ('other', 'Other templates', [t for t in templates if t['group'] != 'mni']),
        ]
        figure = self.config.figure
        return self.env.get_template('mosaic.html').render(
            groups=groups,
            figure=get_relative_url(figure, page.url) if figure else None,
            **self._common(page),
        )


def _front_matter(title: str, hide: tuple[str, ...] = (), description: str | None = None) -> str:
    # YAML, not JSON: mkdocs drops front matter holding JSON escapes of non-BMP characters
    meta: dict[str, Any] = {'title': str(title)}
    if description:
        meta['description'] = str(description)
    if hide:
        meta['hide'] = list(hide)
    return f'---\n{yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)}---\n'
