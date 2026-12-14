"""Template and file licenses: the data first, the curated map in ``data/licenses.yml`` after.

Templates of TemplateFlow 2.0 give an SPDX license expression in ``License`` (template
description, atlas descriptions, sidecars) and on the first line of their LICENSE file
(``SPDX-License-Identifier: <expression>``). ``data/licenses.yml`` describes each license id
(label, family, what it allows) and holds the curated licenses of the templates whose
metadata do not say (TemplateFlow 1.x).
"""

from __future__ import annotations

import re
from functools import cache
from importlib import resources
from typing import Any

import yaml

#: From the least to the most restrictive
FAMILIES = (
    'public-domain',
    'permissive',
    'attribution',
    'share-alike',
    'noncommercial',
    'restricted',
)
PERMISSIONS = ('commercial', 'attribution', 'share_alike', 'derivatives')
_SPDX_HEADER = re.compile(r'^\s*SPDX-License-Identifier:\s*(.+?)\s*$')
_TOKEN = re.compile(r'\s*(\(|\)|[A-Za-z0-9.+:-]+)')
_ID = re.compile(
    r'^(?:DocumentRef-[A-Za-z0-9.-]+:)?(?:LicenseRef-[A-Za-z0-9.-]+|[A-Za-z0-9.-]+\+?)$'
)
_OPERATORS = {'AND', 'OR', 'WITH'}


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


def parse_expression(raw: str) -> tuple[list[str], str] | None:
    """The license ids of an SPDX license expression and how they combine.

    Returns ``(ids, operator)``: ``operator`` is ``AND``, ``OR`` (only ``OR`` between the
    ids) or ``''`` (a single id). Exceptions (``WITH``) are left out of the ids. None when
    ``raw`` is not an expression.

    >>> parse_expression('CC-BY-4.0')
    (['CC-BY-4.0'], '')
    >>> parse_expression('(MIT OR GPL-2.0-or-later) AND LicenseRef-D99')
    (['MIT', 'GPL-2.0-or-later', 'LicenseRef-D99'], 'AND')
    >>> parse_expression('GPL-2.0-or-later WITH Classpath-exception-2.0')
    (['GPL-2.0-or-later'], '')
    >>> parse_expression('See LICENSE file') is None
    True
    """
    if not isinstance(raw, str) or not raw.strip():
        return None
    pieces = []
    pos = 0
    text = raw.strip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match:
            return None
        pieces.append(match.group(1))
        pos = match.end()
    ids: list[str] = []
    operators: set[str] = set()
    depth = 0
    expect_id = True
    after_with = False
    for part in pieces:
        upper = part.upper()
        if part == '(':
            if not expect_id:
                return None
            depth += 1
        elif part == ')':
            if expect_id or depth == 0:
                return None
            depth -= 1
        elif upper in _OPERATORS:
            if expect_id:
                return None
            if upper == 'WITH':
                after_with = True
            else:
                operators.add(upper)
            expect_id = True
        else:
            if not expect_id or not _ID.match(part):
                return None
            if not after_with:
                ids.append(part)
            after_with = False
            expect_id = False
    if expect_id or depth:
        return None
    operator = '' if len(ids) == 1 else ('OR' if operators == {'OR'} else 'AND')
    return ids, operator


def spdx_header(text: str | None) -> str | None:
    """The expression on the first line of a LICENSE file (``SPDX-License-Identifier:``).

    >>> spdx_header('SPDX-License-Identifier: CC0-1.0\\n\\nCreative Commons ...')
    'CC0-1.0'
    """
    if not text:
        return None
    first = text.lstrip('﻿').split('\n', 1)[0]
    match = _SPDX_HEADER.match(first)
    return match.group(1) if match else None


def definition(license_id: str) -> dict[str, Any]:
    """What the gallery says about one license id; unknown ids are shown as given."""
    data = _load()['definitions'].get(license_id)
    if data is None:
        return {**_unreviewed(), 'id': license_id, 'label': license_id, 'known': False}
    return {'id': license_id, 'known': True, **data}


def _raw_text(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        return '; '.join(str(r) for r in raw)
    return str(raw)


def from_expression(expression: str) -> dict[str, Any] | None:
    """The license record of an SPDX expression (None if ``expression`` is not one).

    An expression whose ids are all unknown, and not ``LicenseRef-*``, is not trusted as
    one (e.g. ``CC-BY-4``): None, so that the caller tries the aliases.

    >>> from_expression('CC-BY-4.0')['label']
    'CC BY 4.0'
    >>> record = from_expression('CC-BY-4.0 AND LicenseRef-FMRIB-FSL')
    >>> record['family'], record['commercial'], record['ids']
    ('noncommercial', False, ['CC-BY-4.0', 'LicenseRef-FMRIB-FSL'])
    >>> from_expression('CC-BY-4') is None
    True
    """
    parsed = parse_expression(expression)
    if parsed is None:
        return None
    ids, operator = parsed
    parts = [definition(i) for i in ids]
    if not any(p['known'] or p['id'].split(':')[-1].startswith('LicenseRef-') for p in parts):
        return None
    if len(parts) == 1:
        record = dict(parts[0])
    else:
        record = _combine(parts, operator)
        record['id'] = expression.strip()
    record['ids'] = ids
    record['operator'] = operator
    return record


def _combine(parts: list[dict[str, Any]], operator: str) -> dict[str, Any]:
    """One record for several licenses: all apply (AND), or the user picks one (OR)."""
    order = (*FAMILIES, 'unreviewed')
    ranks = [order.index(p['family']) if p['family'] in order else len(order) for p in parts]
    pick = max if operator == 'AND' else min
    family = order[min(pick(ranks), len(order) - 1)]

    def every(values: list[Any]) -> bool | None:
        if any(v is False for v in values):
            return False
        return None if any(v is None for v in values) else True

    def some(values: list[Any]) -> bool | None:
        if any(v is True for v in values):
            return True
        return None if any(v is None for v in values) else False

    allows, requires = (every, some) if operator == 'AND' else (some, every)
    return {
        'label': f' {operator} '.join(p['label'] for p in parts),
        'family': family,
        'url': None,
        'commercial': allows([p['commercial'] for p in parts]),
        'attribution': requires([p['attribution'] for p in parts]),
        'share_alike': requires([p['share_alike'] for p in parts]),
        'derivatives': allows([p['derivatives'] for p in parts]),
        'known': all(p['known'] for p in parts),
    }


def from_string(raw: Any) -> tuple[dict[str, Any] | None, str]:
    """A license record from metadata (an SPDX expression or a known spelling of one).

    Returns ``(record, how)``: ``how`` is ``spdx``, ``alias`` or ``''`` (not understood).
    """
    text = _raw_text(raw)
    if not text:
        return None, ''
    record = from_expression(text)
    if record is not None:
        return record, 'spdx'
    spdx = _load()['aliases'].get(normalize_string(text))
    if spdx:
        return {**definition(spdx), 'ids': [spdx], 'operator': ''}, 'alias'
    return None, ''


def resolve(template_id: str, raw: Any, license_text: str | None = None) -> dict[str, Any]:
    """The license record shown for a template.

    In order: the ``License`` field, when it is an SPDX expression; the first line of the
    LICENSE file (``SPDX-License-Identifier:``); the curated entry of the template; a known
    spelling of a license in ``License``. Anything else is reported as unreviewed.
    """
    raw_text = _raw_text(raw)
    record, how = from_string(raw_text)
    if how != 'spdx':
        header = spdx_header(license_text)
        from_header = from_expression(header) if header else None
        if from_header is not None:
            record, how = from_header, 'spdx'
    entry = _load()['templates'].get(template_id)
    if how != 'spdx' and entry is not None:
        spdx = entry.get('license')
        record = {**definition(spdx), 'ids': [spdx], 'operator': ''} if spdx else _unreviewed()
        record['curated'] = True
        if entry.get('note'):
            record['note'] = entry['note'].strip()
        record['also'] = [
            {
                **definition(extra['license']),
                'scope': extra.get('scope'),
                'match': extra.get('match'),
            }
            for extra in entry.get('also', [])
        ]
    else:
        record = record or _unreviewed()
        record['curated'] = False
        record['also'] = []
    record['raw'] = raw_text
    return record


def asset(
    template: dict[str, Any],
    entities: dict[str, str],
    sidecar_license: Any = None,
    is_atlas: bool = False,
    atlas_license: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The license of one file, when it may differ from the template's.

    Sources, in order: the file's JSON sidecar (``License``), the license of its atlas
    (``atlas-<label>_description.json`` or ``tpl-X_atlases.tsv``), a curated ``also``
    entry whose ``match`` selects the file. Atlases without any are ``unrecorded``; other
    files are covered by the template's license (None).
    """
    raw = _raw_text(sidecar_license)
    record: dict[str, Any] | None = None
    source = None
    if raw:
        source = 'metadata'
        if 'see license' in raw.lower():
            return None  # explicitly the template's
        record, _ = from_string(raw)
        if record is None:
            record = {**_unreviewed(), 'label': 'Own terms'}
    elif atlas_license and atlas_license.get('id'):
        record = atlas_license
        source = 'atlas'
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
        'known': False,
    }
