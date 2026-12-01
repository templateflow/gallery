"""Where template files, their text contents and their sizes come from.

``SkeletonSource`` reads the TemplateFlow Archive: the skeleton zip (every path, plus the
contents of git-tracked text files), the public S3 listing (sizes and ETags) and the
``archive-state.json`` pushed by the superdataset (commits and dates).
``DatasetSource`` reads local template datasets (e.g. templates under review).
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import subprocess
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from . import S3_BASE_URL
from .citations import USER_AGENT

LOGGER = logging.getLogger('tfgallery')
#: Text files larger than this are not kept in memory
MAX_TEXT_BYTES = 2 * 1024**2
_ANNEX_SIZE = re.compile(r'-s(\d+)--')
#: Template identifiers, as in the python client's ``tpl-([a-zA-Z0-9]+)``
_TEMPLATE_ID = re.compile(r'^[A-Za-z0-9]+$')
#: One path segment of a template file (BIDS-like names; ``+`` appears in from-/to- entities)
_SEGMENT = re.compile(r'^[A-Za-z0-9_+][A-Za-z0-9._+-]*$')


def valid_template(name: str) -> bool:
    """Whether a ``tpl-*`` folder name carries a valid identifier."""
    ok = name.startswith('tpl-') and bool(_TEMPLATE_ID.match(name[4:]))
    if not ok:
        LOGGER.warning('Skipping %r: not a valid template identifier', name)
    return ok


def valid_path(template: str, rel: str) -> bool:
    """Whether a file path is safe to use in URLs, file names and copyable commands."""
    ok = all(_SEGMENT.match(part) for part in rel.split('/'))
    if not ok:
        LOGGER.warning('%s: skipping %r (unexpected characters in the path)', template, rel)
    return ok


_S3_NS = '{http://s3.amazonaws.com/doc/2006-03-01/}'


@dataclass
class TemplateFiles:
    """Everything a source knows about one template."""

    id: str
    paths: list[str]
    """Paths relative to the template directory, POSIX separators."""
    texts: dict[str, str] = field(default_factory=dict)
    """Contents of small text files (description, LICENSE, TSV, JSON...)."""
    sizes: dict[str, int] = field(default_factory=dict)
    etags: dict[str, str] = field(default_factory=dict)
    updated: dict[str, str] | None = None
    """``{commit, date}`` of the template's last change, when known."""
    data_base_url: str = ''
    """URL prefix of the template's files (ends with a slash)."""
    available: set[str] | None = None
    """Paths that can be downloaded from ``data_base_url`` (None: unknown, assume all)."""
    origin: str | None = None
    """Where the dataset can be cloned from (templates under review)."""


class Source:
    """Base class: iterate over templates."""

    kind = 'archive'

    def templates(self) -> list[TemplateFiles]:
        raise NotImplementedError

    def info(self) -> dict[str, Any]:
        return {'kind': self.kind}


def _decode(data: bytes) -> str | None:
    if len(data) > MAX_TEXT_BYTES:
        return None
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        return None


class SkeletonSource(Source):
    """The TemplateFlow Archive, as described by the skeleton zip and S3."""

    kind = 'archive'

    def __init__(
        self,
        skeleton: Path,
        data_base_url: str = S3_BASE_URL,
        archive_state: Path | None = None,
        list_s3: bool = True,
    ):
        self.skeleton = Path(skeleton)
        self.data_base_url = data_base_url.rstrip('/')
        self.state = json.loads(Path(archive_state).read_text()) if archive_state else {}
        self.list_s3 = list_s3

    def info(self) -> dict[str, Any]:
        return {
            'kind': self.kind,
            'data_base_url': self.data_base_url,
            'superdataset': self.state.get('superdataset'),
        }

    def templates(self) -> list[TemplateFiles]:
        by_template: dict[str, TemplateFiles] = {}
        skipped: set[str] = set()
        with zipfile.ZipFile(self.skeleton) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                top, _, rel = info.filename.partition('/')
                if not top.startswith('tpl-') or not rel:
                    continue
                if top not in by_template and top not in skipped and not valid_template(top):
                    skipped.add(top)
                if top in skipped or not valid_path(top, rel):
                    continue
                tpl = by_template.setdefault(
                    top,
                    TemplateFiles(
                        id=top[4:], paths=[], data_base_url=f'{self.data_base_url}/{top}/'
                    ),
                )
                tpl.paths.append(rel)
                if info.file_size:
                    text = _decode(archive.read(info))
                    if text is not None:
                        tpl.texts[rel] = text

        state = self.state.get('templates', {})
        for name, tpl in by_template.items():
            tpl.paths.sort()
            tpl.updated = state.get(name)

        if self.list_s3:
            names = sorted(by_template)
            with ThreadPoolExecutor(max_workers=8) as pool:
                listings = pool.map(self._list_prefix, names)
                for name, listing in zip(names, listings, strict=True):
                    tpl = by_template[name]
                    if listing is None:  # unknown: sizes missing, availability not judged
                        continue
                    for rel, (size, etag) in listing.items():
                        tpl.sizes[rel] = size
                        tpl.etags[rel] = etag
                    if listing:  # an empty listing most likely means it failed
                        tpl.available = set(listing)
                        missing = [p for p in tpl.paths if p not in tpl.available]
                        if missing:
                            LOGGER.warning(
                                '%s: %d files of the skeleton are not on S3 (e.g. %s)',
                                name,
                                len(missing),
                                ', '.join(missing[:3]),
                            )
        return [by_template[k] for k in sorted(by_template, key=str.lower)]

    def _list_prefix(self, prefix: str) -> dict[str, tuple[int, str]] | None:
        """``{relative path: (size, etag)}`` from the bucket's public ListObjectsV2.

        None when any page of the listing fails: a partial listing would mark the files
        of the missing pages as absent from S3.
        """
        found: dict[str, tuple[int, str]] = {}
        token = None
        while True:
            query = {'list-type': '2', 'prefix': f'{prefix}/'}
            if token:
                query['continuation-token'] = token
            url = f'{self.data_base_url}/?{urllib.parse.urlencode(query)}'
            request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})  # noqa: S310
            try:
                with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
                    # The bucket listing is trusted (our own S3 bucket)
                    root = ElementTree.fromstring(response.read())  # noqa: S314
            except (OSError, http.client.HTTPException, ElementTree.ParseError) as exc:
                LOGGER.warning('Could not list %s on S3: %s', prefix, exc)
                return None
            for item in root.iter(f'{_S3_NS}Contents'):
                key = item.findtext(f'{_S3_NS}Key', '')
                rel = key[len(prefix) + 1 :]
                size = int(item.findtext(f'{_S3_NS}Size', '0'))
                etag = item.findtext(f'{_S3_NS}ETag', '').strip('"')
                found[rel] = (size, etag)
            if root.findtext(f'{_S3_NS}IsTruncated') != 'true':
                return found
            token = root.findtext(f'{_S3_NS}NextContinuationToken')


class DatasetSource(Source):
    """Template datasets on the local disk (``<root>/tpl-*``), e.g. templates under review.

    Files whose content is absent (annexed, not retrieved) are still listed; their size
    comes from the annex key.
    """

    kind = 'dataset'

    def __init__(self, root: Path, data_base_url: str, updated: dict[str, Any] | None = None):
        self.root = Path(root)
        self.data_base_url = data_base_url.rstrip('/')
        self.updated = updated or {}

    def info(self) -> dict[str, Any]:
        return {'kind': self.kind, 'data_base_url': self.data_base_url}

    def templates(self) -> list[TemplateFiles]:
        found = []
        for tpl_dir in sorted(self.root.glob('tpl-*'), key=lambda p: p.name.lower()):
            if tpl_dir.is_dir() and valid_template(tpl_dir.name):
                found.append(self._template(tpl_dir))
        return found

    def _template(self, tpl_dir: Path) -> TemplateFiles:
        tpl = TemplateFiles(
            id=tpl_dir.name[4:],
            paths=[],
            data_base_url=f'{self.data_base_url}/{tpl_dir.name}/',
            updated=self.updated.get(tpl_dir.name) or _git_updated(tpl_dir),
            available=set(),
            origin=_git_origin(tpl_dir),
        )
        for dirpath, dirnames, filenames in os.walk(tpl_dir):
            dirnames[:] = [d for d in dirnames if not d.startswith('.')]
            for name in filenames:
                if name.startswith('.'):
                    continue
                path = Path(dirpath) / name
                rel = path.relative_to(tpl_dir).as_posix()
                if not valid_path(tpl_dir.name, rel):
                    continue
                tpl.paths.append(rel)
                if path.exists():  # False for annexed files without content
                    size = path.stat().st_size
                    tpl.sizes[rel] = size
                    tpl.available.add(rel)
                    if size and size <= MAX_TEXT_BYTES and path.suffix in _TEXT_SUFFIXES:
                        text = _decode(path.read_bytes())
                        if text is not None:
                            tpl.texts[rel] = text
                elif path.is_symlink():
                    match = _ANNEX_SIZE.search(os.readlink(path))
                    if match:
                        tpl.sizes[rel] = int(match.group(1))
        tpl.paths.sort()
        return tpl


_TEXT_SUFFIXES = {'.json', '.tsv', '.txt', '.md', '', '.py', '.sh', '.rst'}


_ORIGIN = re.compile(r'^(https://[A-Za-z0-9.-]+/|git@[A-Za-z0-9.-]+:)[A-Za-z0-9._~/+-]+$')


def _git_origin(path: Path) -> str | None:
    """The dataset's ``origin`` remote, if it is a plain https/ssh URL."""
    try:
        url = subprocess.run(  # noqa: S603
            ['git', '-C', str(path), 'remote', 'get-url', 'origin'],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return url if _ORIGIN.match(url) else None


def _git_updated(path: Path) -> dict[str, str] | None:
    try:
        out = subprocess.run(  # noqa: S603
            ['git', '-C', str(path), 'log', '-1', '--format=%H %cI'],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    except (OSError, subprocess.CalledProcessError):
        return None
    return {'commit': out[0], 'date': out[1]} if len(out) == 2 else None
