"""Normalize template licenses against the curated map in ``data/licenses.yml``."""

from __future__ import annotations

import re
from functools import cache
from importlib import resources
from typing import Any

import yaml

FAMILIES = ('public-domain', 'permissive', 'attribution', 'share-alike', 'noncommercial')


@cache
def _load() -> dict[str, Any]:
    text = resources.files('tfgallery').joinpath('data/licenses.yml').read_text()
    return yaml.safe_load(text)


def normalize_string(raw: str) -> str:
    """Lowercase and collapse punctuation, so that spelling variants compare equal.

    >>> normalize_string('CC-by-nc-sa-4.0 International')
    'cc by nc sa 4 0 international'
    """
    return re.sub(r'[^a-z0-9]+', ' ', raw.lower()).strip()


def _definition(spdx: str) -> dict[str, Any]:
    data = _load()['definitions'][spdx]
    return {'id': spdx, **data}


def _raw_text(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        return '; '.join(str(r) for r in raw)
    return str(raw)


def resolve(template_id: str, raw: Any) -> dict[str, Any]:
    """The license record shown for a template.

    The curated per-template entry wins; otherwise the ``License`` string is matched
    against the aliases. Anything else is reported as unreviewed.
    """
    data = _load()
    raw_text = _raw_text(raw)
    entry = data['templates'].get(template_id)
    record: dict[str, Any]
    if entry is not None:
        spdx = entry.get('license')
        record = _definition(spdx) if spdx else _unreviewed()
        record['curated'] = True
        if entry.get('note'):
            record['note'] = entry['note'].strip()
        record['also'] = [
            {
                **_definition(extra['license']),
                'scope': extra.get('scope'),
                'match': extra.get('match'),
            }
            for extra in entry.get('also', [])
        ]
    else:
        spdx = data['aliases'].get(normalize_string(raw_text)) if raw_text else None
        record = _definition(spdx) if spdx else _unreviewed()
        record['curated'] = False
        record['also'] = []
    record['raw'] = raw_text
    return record


PERMISSIONS = ('commercial', 'attribution', 'share_alike', 'derivatives')


def asset(
    template: dict[str, Any],
    entities: dict[str, str],
    sidecar_license: Any = None,
    is_atlas: bool = False,
) -> dict[str, Any] | None:
    """The license of one file, when it may differ from the template's.

    Sources, in order: the file's JSON sidecar (``License``), a curated ``also`` entry
    whose ``match`` selects the file. Atlases without either are ``unrecorded``; other
    files are covered by the template's license (None).
    """
    raw = _raw_text(sidecar_license)
    record: dict[str, Any] | None = None
    source = None
    if raw:
        source = 'metadata'
        if 'see license' in raw.lower():
            return None  # explicitly the template's
        spdx = _load()['aliases'].get(normalize_string(raw))
        record = _definition(spdx) if spdx else {**_unreviewed(), 'label': 'Own terms'}
    else:
        for extra in template.get('also', []):
            match = extra.get('match') or {}
            if match and all(entities.get(k) == v for k, v in match.items()):
                record = {k: v for k, v in extra.items() if k != 'match'}
                source = 'curated'
                break
    if record is None:
        return {'status': 'unrecorded'} if is_atlas else None
    same = record.get('id') is not None and record.get('id') == template.get('id')
    keep = ('id', 'label', 'family', 'url', 'scope', *PERMISSIONS)
    return {
        'status': 'same' if same else 'different',
        'source': source,
        'raw': raw,
        **{k: record.get(k) for k in keep},
    }


def _unreviewed() -> dict[str, Any]:
    return {
        'id': None,
        'label': 'License unclear',
        'family': 'unreviewed',
        'url': None,
        'commercial': None,
        'attribution': None,
        'share_alike': None,
        'derivatives': None,
    }
