"""The ``tfgallery`` mkdocs plugin: gallery page, one profile page per template, mosaic.

Pages are generated from ``templates.json`` (see ``tfgallery index``). Their HTML is
rendered with the plugin's own Jinja environment (autoescaping on: template metadata is
untrusted on the intake site) and replaces the page content in ``on_page_content``.
"""

from __future__ import annotations

import json
import logging
import shlex
from importlib import resources
from pathlib import Path
from typing import Any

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

from . import NIIVUE_URL
from .index import SECTION_TITLES

LOGGER = logging.getLogger('mkdocs.plugins.tfgallery')
MOSAIC_MARKER = '<!-- tfgallery:mosaic -->'
STATIC_PREFIX = 'tfgallery'
# Explicit: mkdocs excludes /templates/ (the default route) unless told otherwise
INCLUDED = InclusionLevel.INCLUDED
NOT_IN_NAV = InclusionLevel.NOT_IN_NAV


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
        self.pages: dict[str, dict[str, Any] | None] = {}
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

        self.pages = {f'{self.route}/index.md': None}
        gallery_front = _front_matter(self.config.title, hide=('toc',))
        self._add(
            files,
            File.generated(
                config, f'{self.route}/index.md', content=gallery_front, inclusion=INCLUDED
            ),
        )
        for record in self.index['templates']:
            uri = f'{self.route}/{record["id"]}/index.md'
            self.pages[uri] = record
            front = _front_matter(
                record['id'], hide=('navigation', 'toc'), description=record['name']
            )
            self._add(files, File.generated(config, uri, content=front, inclusion=NOT_IN_NAV))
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
        return files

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
            'atlases': record['atlases'],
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
        uri = page.file.src_uri
        if uri in self.pages:
            record = self.pages[uri]
            if record is None:
                return self._render_gallery(page)
            return self._render_profile(page, record)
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

    def _render_gallery(self, page: Page) -> str:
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

    def _render_profile(self, page: Page, record: dict[str, Any]) -> str:
        return self.env.get_template('profile.html').render(t=record, **self._common(page))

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
