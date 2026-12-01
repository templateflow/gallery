"""Resolve DOIs into formatted citations and BibTeX through doi.org content negotiation.

Same approach as the python client's ``templateflow.client._to_bibtex``. Results are
cached in a JSON file so builds do not hit doi.org for references they already know.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import __version__

LOGGER = logging.getLogger('tfgallery')
USER_AGENT = f'templateflow-gallery/{__version__} (+https://github.com/templateflow/gallery)'
DOI_RE = re.compile(r'\b(10\.\d{4,9}/[^\s"<>]+)', re.IGNORECASE)
#: The TemplateFlow paper, included in every "How to cite" box
TEMPLATEFLOW_DOI = '10.1038/s41592-022-01681-2'


def extract_doi(reference: str) -> str | None:
    """The DOI in a reference, if it is a DOI (``doi:``, ``https://doi.org/`` or bare).

    >>> extract_doi('https://doi.org/10.1016/j.neuroimage.2010.07.033')
    '10.1016/j.neuroimage.2010.07.033'
    >>> extract_doi('doi:10.5281/zenodo.3555555.') is not None
    True
    >>> extract_doi('https://zenodo.org/records/5018356') is None
    True
    """
    text = reference.strip()
    lowered = text.lower()
    if not (lowered.startswith('10.') or 'doi' in lowered):
        return None
    match = DOI_RE.search(text)
    return match.group(1).rstrip('.,;)]') if match else None


class CitationCache:
    """A JSON file mapping DOIs to their CSL-JSON and BibTeX."""

    def __init__(self, path: Path | None):
        self.path = path
        self.data: dict[str, dict[str, Any]] = {}
        if path and path.exists():
            self.data = json.loads(path.read_text())

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, indent=1, sort_keys=True) + '\n')


def _negotiate(doi: str, accept: str, timeout: float, retries: int = 4) -> bytes | None:
    request = urllib.request.Request(
        f'https://doi.org/{doi}', headers={'Accept': accept, 'User-Agent': USER_AGENT}
    )
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 502, 503, 504) and attempt < retries:
                retry_after = exc.headers.get('Retry-After', '')
                delay = float(retry_after) if retry_after.isdigit() else 2.0 * 2**attempt
                time.sleep(min(delay, 60.0))
                continue
            LOGGER.warning('Could not resolve DOI %s (%s): %s', doi, accept, exc)
            return None
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as exc:
            if attempt < retries:
                time.sleep(2.0 * 2**attempt)
                continue
            LOGGER.warning('Could not resolve DOI %s (%s): %s', doi, accept, exc)
            return None
    return None


def fetch(doi: str, timeout: float = 20.0) -> dict[str, Any]:
    """CSL-JSON and BibTeX for a DOI (each None when the lookup fails)."""
    csl = _negotiate(doi, 'application/vnd.citationstyles.csl+json', timeout)
    bibtex = _negotiate(doi, 'application/x-bibtex; charset=utf-8', timeout)
    record: dict[str, Any] = {'csl': None, 'bibtex': None}
    if csl:
        try:
            record['csl'] = json.loads(csl)
        except ValueError:
            LOGGER.warning('Invalid CSL-JSON for DOI %s', doi)
    if bibtex:
        record['bibtex'] = (
            bibtex.decode('utf-8', errors='replace')
            .strip()
            .replace('http://dx.doi.org/', 'https://doi.org/')
        )
    return record


def _first(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _year(csl: dict[str, Any]) -> str | None:
    for key in ('issued', 'published-print', 'published-online', 'created'):
        parts = (csl.get(key) or {}).get('date-parts') or []
        if parts and parts[0] and parts[0][0]:
            return str(parts[0][0])
    return None


def _author(person: dict[str, Any]) -> str:
    if 'family' not in person:
        return person.get('literal') or person.get('name') or ''
    initials = ''.join(part[0] for part in re.split(r'[\s.\-]+', person.get('given', '')) if part)
    return f'{person["family"]} {initials}'.strip()


def format_citation(csl: dict[str, Any], max_authors: int = 6) -> str:
    """A plain-text citation: ``Authors (Year). Title. Journal, vol(issue), pages.``"""
    people = [_author(p) for p in csl.get('author', []) if p]
    people = [p for p in people if p]
    if len(people) > max_authors:
        authors = ', '.join(people[:max_authors]) + ', et al.'
    else:
        authors = ', '.join(people)
    year = _year(csl)
    title = (_first(csl.get('title')) or '').strip().rstrip('.')
    container = _first(csl.get('container-title')) or csl.get('publisher') or ''
    if csl.get('type') == 'dataset' and title:
        title = f'{title} [Data set]'
    details = container
    if csl.get('volume'):
        details += f', {csl["volume"]}'
        if csl.get('issue'):
            details += f'({csl["issue"]})'
    if csl.get('page'):
        details += f', {str(csl["page"]).replace("–", "-")}'
    head = authors or 'Anonymous'
    if year:
        head += f' ({year})'
    return '. '.join(part for part in (head, title, details) if part) + '.'


def prefetch(
    references: Iterable[str], cache: CitationCache, workers: int = 2, timeout: float = 20.0
) -> None:
    """Resolve every DOI not yet in the cache (gently: doi.org rate-limits clients)."""
    dois = {doi for r in references if isinstance(r, str) and (doi := extract_doi(r))}
    # Retry incomplete records too (e.g. an earlier run was rate-limited halfway)
    missing = sorted(
        d for d in dois if not (cache.data.get(d, {}).get('csl') and cache.data[d].get('bibtex'))
    )
    if not missing:
        return
    LOGGER.info('Resolving %d DOIs', len(missing))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        records = pool.map(lambda d: fetch(d, timeout), missing)
        for doi, record in zip(missing, records, strict=True):
            old = cache.data.get(doi, {})
            merged = {k: record.get(k) or old.get(k) for k in ('csl', 'bibtex')}
            if merged['csl'] or merged['bibtex']:
                cache.data[doi] = merged


def resolve_references(
    references: Iterable[str],
    cache: CitationCache,
    offline: bool = False,
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """Resolve ``ReferencesAndLinks`` entries.

    Each entry becomes ``{raw, doi, url, citation, bibtex}``; links that are not DOIs keep
    ``doi``, ``citation`` and ``bibtex`` as None.
    """
    refs = [r for r in references if isinstance(r, str) and r.strip()]
    if not offline:
        prefetch(refs, cache, timeout=timeout)

    resolved = []
    for raw in refs:
        doi = extract_doi(raw)
        entry: dict[str, Any] = {
            'raw': raw.strip(),
            'doi': doi,
            'url': f'https://doi.org/{doi}' if doi else _as_url(raw),
            'citation': None,
            'bibtex': None,
        }
        if doi and doi in cache.data:
            record = cache.data[doi]
            entry['citation'] = format_citation(record['csl']) if record.get('csl') else None
            entry['bibtex'] = record.get('bibtex')
        resolved.append(entry)
    return resolved


def _as_url(raw: str) -> str | None:
    text = raw.strip()
    if text.startswith(('http://', 'https://')):
        return text
    if text.startswith('www.'):
        return f'https://{text}'
    return None
