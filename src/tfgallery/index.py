"""Build the gallery index (``templates.json``) from a source of templates."""

from __future__ import annotations

import json
import keyword
import logging
import math
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import citations, labels, licenses
from .entities import (
    ANAT_SUFFIXES,
    CLIENT,
    LEGACY_CLIENT,
    Client,
    FileName,
    density_rank,
    parse,
)
from .sources import ArchiveRoot, Source, TemplateFiles

LOGGER = logging.getLogger('tfgallery')
SCHEMA_VERSION = 2

SPECIES_COMMON = {
    'homo sapiens': 'Human',
    'rattus norvegicus': 'Rat',
    'mus musculus': 'Mouse',
    'macaca mulatta': 'Macaque',
    'macaca fascicularis': 'Macaque',
    'callithrix jacchus': 'Marmoset',
    'saimiri sciureus': 'Squirrel monkey',
    'saimiri boliviensis': 'Squirrel monkey',
}
SEGMENTATION_SUFFIXES = ('mask', 'dseg', 'probseg')
SECTIONS = ('images', 'atlases', 'segmentations', 'surfaces', 'transforms', 'other')
SECTION_TITLES = {
    'images': 'Images',
    'atlases': 'Atlases',
    'segmentations': 'Masks and segmentations',
    'surfaces': 'Surfaces',
    'transforms': 'Transforms',
    'other': 'Other files',
}
#: Entities never constrained to None in snippets (the template is positional)
_NEVER_NONE = {'tpl'}
#: Entities that make a file something other than the plain template image
_QUALIFIERS = ('desc', 'label', 'atlas', 'roi', 'seg', 'hemi', 'space', 'scale', 'stat')
MESH_DEFAULT_SUFFIXES = ('inflated', 'veryinflated', 'midthickness', 'pial', 'white', 'sphere')
MESH_THUMB_SUFFIXES = ('pial', 'midthickness', 'white', 'inflated', 'veryinflated', 'sphere')
SIDECAR_META_KEYS = (
    'Name',
    'Description',
    'Authors',
    'License',
    'ReferencesAndLinks',
    'References',
    'Curators',
    'HowToAcknowledge',
)


# --- Helpers on parsed file names ------------------------------------------------------


def _items(f: FileName) -> set[tuple[str, str]]:
    return {(k, v) for k, v in f.entities.items()}


def _dirname(path: str) -> str:
    return path.rsplit('/', 1)[0] if '/' in path else ''


def find_sidecar(f: FileName, candidates: list[FileName], extension: str) -> FileName | None:
    """The most specific sidecar (BIDS inheritance) of ``f`` with the given extension.

    A sidecar applies when it has the same suffix, lives in the same or a parent
    directory, and its entities are a subset of the file's entities.
    """
    best, best_n = None, -1
    items = _items(f)
    folder = _dirname(f.path)
    for c in candidates:
        if c.extension != extension or c.suffix != f.suffix or c.path == f.path:
            continue
        cdir = _dirname(c.path)
        if cdir and not (folder == cdir or folder.startswith(f'{cdir}/')):
            continue
        citems = _items(c)
        if citems <= items and len(citems) > best_n:
            best, best_n = c, len(citems)
    return best


def _matches(
    other: FileName, query: dict[str, str | None], f: FileName, client: Client = CLIENT
) -> bool:
    if other.suffix != f.suffix or other.extension != f.extension:
        return False
    for key, value in query.items():
        theirs = other.entities.get(key)
        if value is None:
            if theirs is not None:
                return False
        elif theirs is None or client.value(key, theirs) != client.value(key, value):
            return False
    return True


def snippet_query(
    f: FileName, files: list[FileName], client: Client = CLIENT
) -> dict[str, str | None]:
    """Entities to pass to ``templateflow.api.get`` so that it returns exactly ``f``.

    Unspecified entities match anything in the client, so entities that other matching
    files carry (and ``f`` does not) are set to None until the query is unique.
    Entities the client does not know (e.g. ``stat-`` for 25.x) cannot be queried and are
    left out.
    """
    query: dict[str, str | None] = {
        k: v for k, v in f.entities.items() if k in client.entities and k != 'tpl'
    }
    order = list(client.entities)
    while True:
        clashes = [o for o in files if o.path != f.path and _matches(o, query, f, client)]
        if not clashes:
            return query
        extra = {
            k
            for o in clashes
            for k in o.entities
            if k in client.entities and k not in query and k not in _NEVER_NONE
        }
        if not extra:
            return query  # identical names in different folders; cannot disambiguate
        key = min(extra, key=lambda k: order.index(k) if k in order else len(order))
        query[key] = None


def snippet_is_exact(
    f: FileName, files: list[FileName], query: dict[str, str | None], client: Client = CLIENT
) -> bool:
    """Whether the client returns only ``f`` for ``query``.

    False when ``f`` cannot be queried by name, or when another file differs only in
    entities the client does not know (e.g. ``stat-`` variants for 25.x).
    """
    if not queryable(f, client):
        return False
    return not any(o.path != f.path and _matches(o, query, f, client) for o in files)


def queryable(f: FileName, client: Client = CLIENT) -> bool:
    """Whether the python client can select this file by its entities.

    It cannot when the name carries entities missing from the client's configuration
    (e.g. ``inv-`` and ``stat-`` for 25.x) or values it does not read whole (e.g.
    ``res-iso4mm``, or ``label-CSF+GM`` for 25.x).
    """
    return all(client.reads(key, value) for key, value in f.entities.items())


def snippet(
    template_id: str, f: FileName, query: dict[str, str | None], client: Client = CLIENT
) -> str:
    """``tflow.get(...)`` call for a file."""
    if f.path == 'template_description.json':
        return f'tflow.get_metadata({template_id!r})'
    order = list(client.entities)
    args = [repr(template_id)]
    extra: dict[str, Any] = {}
    for key in sorted(query, key=lambda k: order.index(k) if k in order else len(order)):
        name = client.query(key)
        raw = query[key]
        value = None if raw is None else client.value(key, raw)
        if keyword.iskeyword(name) or not name.isidentifier():
            extra[name] = value
        else:
            args.append(f'{name}={value!r}')
    args.append(f'suffix={f.suffix!r}')
    args.append(f'extension={f.extension!r}')
    if extra:
        args.append(f'**{extra!r}')
    return f'tflow.get({", ".join(args)})'


def section(f: FileName) -> str:
    if f.value('atlas') and f.kind in ('volume', 'mesh', 'meshdata', 'table', 'json'):
        return 'atlases'
    if f.kind == 'xfm':
        return 'transforms'
    if f.kind == 'volume':
        return 'segmentations' if f.suffix in SEGMENTATION_SUFFIXES else 'images'
    if f.kind in ('mesh', 'meshdata'):
        return 'surfaces'
    return 'other'


# --- Metadata --------------------------------------------------------------------------


def _numbers(value: Any, length: int | None = None) -> list[float] | None:
    """``value`` as a list of numbers (of the given length), or None if it is not one."""
    if not isinstance(value, list) or not value:
        return None
    if length is not None and len(value) != length:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
        return None
    return list(value)


def _resolutions(md: dict[str, Any], files: list[FileName]) -> list[dict[str, Any]]:
    res = md.get('res')
    out = []
    if isinstance(res, dict) and res:
        for key, spec in res.items():
            if not isinstance(spec, dict):
                continue
            zooms = _numbers(spec.get('zooms'))
            out.append(
                {
                    'id': str(key),
                    'zooms': zooms,
                    'shape': _numbers(spec.get('shape')),
                    'origin': _numbers(spec.get('origin')),
                    'label': _zooms_label(zooms) or f'res-{key}',
                }
            )
    else:
        values = {f.value('res') for f in files if f.value('res')}
        out = [
            {'id': v, 'zooms': None, 'shape': None, 'origin': None, 'label': f'res-{v}'}
            for v in values
        ]
        zooms = _numbers(md.get('zooms'))
        if not out and zooms:
            out = [
                {
                    'id': None,
                    'zooms': zooms,
                    'shape': _numbers(md.get('shape')),
                    'origin': None,
                    'label': _zooms_label(zooms),
                }
            ]
    return sorted(out, key=lambda r: _int_or(r['id']))


def _int_or(value: Any, default: float = math.inf) -> float:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _zooms_label(zooms: Any) -> str | None:
    if not isinstance(zooms, list) or not zooms:
        return None
    try:
        values = [float(z) for z in zooms[:3]]
    except (TypeError, ValueError):
        return None
    if all(abs(v - values[0]) < 1e-6 for v in values):
        return f'{values[0]:g} mm'
    return 'x'.join(f'{v:g}' for v in values) + ' mm'


_NA = ('', 'n/a')
#: Cohort fields of template_description.json read into their own keys
_COHORT_FIELDS = ('age', 'units', 'name', 'age_reference', 'samplesize', 'sex', 'res')


def _number(value: Any) -> float | None:
    """A number from metadata or a TSV cell (None for ``n/a`` and other text)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _count(value: Any) -> int | None:
    """A whole number from metadata or a TSV cell (None for fractions, ``n/a`` and text).

    >>> _count(48), _count(48.0), _count('48'), _count(4.5), _count('n/a')
    (48, 48, 48, None, None)
    """
    number = _number(value)
    return int(number) if number is not None and number == int(number) else None


def _text(value: Any) -> str | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'{value:g}'
    if not isinstance(value, str) or value.strip() in _NA:
        return None
    return value.strip()


def read_tsv(text: str | None) -> list[dict[str, str]]:
    """Rows of a TSV file with a header, as ``{column: value}``.

    >>> read_tsv('a\\tb\\n1\\tn/a\\n\\n')
    [{'a': '1', 'b': 'n/a'}]
    """
    lines = [line for line in (text or '').splitlines() if line.strip()]
    if not lines:
        return []
    header = lines[0].split('\t')
    return [dict(zip(header, line.split('\t'), strict=False)) for line in lines[1:]]


def _cohorts(
    md: dict[str, Any], files: list[FileName] = (), table: str | None = None
) -> list[dict[str, Any]]:
    """The template's cohorts: ``tpl-X_cohorts.tsv``, else the template description, plus
    those that only appear in file names."""
    out = []
    rows = read_tsv(table)
    if rows:
        for row in rows:
            ident = (row.get('cohort_id') or '').removeprefix('cohort-')
            if not ident:
                continue
            lo, hi = _number(row.get('age_min')), _number(row.get('age_max'))
            out.append(
                {
                    'id': ident,
                    'age': [lo, hi] if lo is not None and hi is not None else None,
                    'units': _text(row.get('age_units')),
                    'reference': _text(row.get('age_reference')),
                    'description': _text(row.get('description')),
                    'sample_size': _count(row.get('sample_size')),
                    'sex': _text(row.get('sex')),
                    'extra': {},
                }
            )
    else:
        cohorts = md.get('cohort')
        cohorts = cohorts if isinstance(cohorts, dict) else {}
        for key, spec in cohorts.items():
            spec = spec if isinstance(spec, dict) else {}
            out.append(
                {
                    'id': str(key),
                    'age': _numbers(spec.get('age'), 2),
                    'units': _text(spec.get('units')),
                    'reference': _text(spec.get('age_reference')),
                    'description': _text(spec.get('name')),
                    'sample_size': _count(spec.get('samplesize')),
                    'sex': _text(spec.get('sex')),
                    # Resolutions of a cohort (res) are shown with the template's
                    'extra': {
                        k: v
                        for k, v in spec.items()
                        if k not in _COHORT_FIELDS and isinstance(v, (str, int, float))
                    },
                }
            )
    known = {_int_or(c['id'], c['id']) for c in out}
    for value in sorted({f.value('cohort') for f in files if f.value('cohort')}):
        if _int_or(value, value) not in known:
            known.add(_int_or(value, value))
            out.append(
                {
                    'id': value,
                    'age': None,
                    'units': None,
                    'reference': None,
                    'description': None,
                    'sample_size': None,
                    'sex': None,
                    'extra': {},
                }
            )
    for c in out:
        c['age_text'] = _age_text(c)
        c['label'] = _cohort_label(c)
    return sorted(out, key=lambda c: (_int_or(c['id']), c['id']))


def _age_text(cohort: dict[str, Any]) -> str | None:
    """The ages of a cohort; the age reference is named for ages in weeks.

    >>> _age_text({'age': [36, 36], 'units': 'weeks', 'reference': 'postmenstrual'})
    '36 weeks postmenstrual'
    >>> _age_text({'age': [4.5, 8.5], 'units': 'years', 'reference': 'postnatal'})
    '4.5 to 8.5 years'
    """
    age = cohort.get('age')
    if not age or len(age) != 2:
        return None
    lo, hi = age
    text = f'{lo:g}' if lo == hi else f'{lo:g} to {hi:g}'
    units = cohort.get('units')
    if units:
        text += f' {units}'
        if units == 'weeks' and cohort.get('reference'):
            text += f' {cohort["reference"]}'
    return text


def _restates_age(description: str, cohort: dict[str, Any]) -> bool:
    """Whether a cohort description says no more than its ages (e.g. ``Age 36 weeks``)."""
    numbers = {float(n) for n in re.findall(r'\d+(?:\.\d+)?', description)}
    age = {float(a) for a in cohort.get('age') or []}
    units = (cohort.get('units') or '').lower().rstrip('s')
    return bool(age) and numbers == age and bool(units) and units in description.lower()


def _cohort_label(cohort: dict[str, Any]) -> str:
    """How a cohort is named in the cohort selector.

    >>> _cohort_label({'id': '2', 'age': [2.0, 5.0], 'units': 'months',
    ...                'description': 'Ages 2-5 months'})
    'cohort-2 · 2 to 5 months'
    >>> _cohort_label({'id': '1', 'age': [11.86, 14.43], 'units': 'weeks',
    ...                'reference': 'postnatal', 'description': '3 months'})
    'cohort-1 · 3 months (11.86 to 14.43 weeks postnatal)'
    >>> _cohort_label({'id': '36', 'age': None, 'units': 'months'})
    'cohort-36'
    """
    age_text = _age_text(cohort)
    name = cohort.get('description')
    if name and age_text and _restates_age(name, cohort):
        name = None
    detail = f'{name} ({age_text})' if name and age_text else (name or age_text)
    return f'cohort-{cohort["id"]}' + (f' · {detail}' if detail else '')


def _age_summary(cohorts: list[dict[str, Any]]) -> str | None:
    if not cohorts:
        return None
    ages = [c for c in cohorts if c['age'] and len(c['age']) == 2]
    units = {c['units'] for c in ages}
    label = f'{len(cohorts)} cohort{"s" if len(cohorts) != 1 else ""}'
    if ages and len(units) == 1:
        lo = min(float(c['age'][0]) for c in ages)
        hi = max(float(c['age'][1]) for c in ages)
        label += f', {lo:g} to {hi:g} {units.pop() or ""}'.rstrip()
    return label


def _rrid(md: dict[str, Any]) -> dict[str, str] | None:
    value = md.get('RRID')
    if not value or not isinstance(value, str):
        return None
    rrid = value.strip()
    if not rrid.upper().startswith('RRID:'):
        rrid = f'RRID:{rrid}'
    return {'id': rrid, 'url': f'https://scicrunch.org/resolver/{rrid}'}


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(v) for v in value if v]
    return [str(value)]


def _funding(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [f'{k}: {", ".join(_as_list(v))}' for k, v in value.items()]
    return _as_list(value)


def _species(value: Any) -> tuple[str | None, str | None]:
    """Scientific name(s) and common name."""
    names = [' '.join(n.split()) for n in _as_list(value)]
    names = [n for n in names if n]
    if not names:
        return None, None
    common = {SPECIES_COMMON.get(n.lower(), n) for n in names}
    return ', '.join(names), ', '.join(sorted(common))


def _sidecar_meta(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    meta = {k: data[k] for k in SIDECAR_META_KEYS if k in data}
    return meta or None


# --- Default view ----------------------------------------------------------------------


def _voxel_volume(f: FileName, md: dict[str, Any]) -> float:
    res = md.get('res')
    value = f.value('res')
    if isinstance(res, dict) and value is not None:
        for key, spec in res.items():
            if _int_or(key, -1) == _int_or(value, -2) and isinstance(spec, dict):
                zooms = spec.get('zooms')
                if isinstance(zooms, list) and zooms:
                    try:
                        return math.prod(float(z) for z in zooms[:3])
                    except (TypeError, ValueError):
                        break
    return math.inf


def _cohort_order(value: str) -> tuple[float, str]:
    """Numbered cohorts in numeric order, then named ones (e.g. CDIP's AD, CIE...)."""
    return (_int_or(value), str(value))


def _first_cohort(cands: list[FileName]) -> list[FileName]:
    values = {f.value('cohort') for f in cands if f.value('cohort')}
    if not values:
        return cands
    first = min(values, key=_cohort_order)
    return [f for f in cands if f.value('cohort') == first]


def default_view(
    files: list[FileName], md: dict[str, Any], sizes: dict[str, int]
) -> dict[str, Any] | None:
    """What the viewer opens first: the finest plain anatomical image, else meshes, else
    any other plain image (e.g. a template made of CT, PET or diffusion maps).

    Templates whose images all carry a ``desc`` (e.g. VALiDATe29's ``desc-brain``) fall
    back to those.
    """

    def best_of(cands: list[FileName], plain: list[FileName]) -> dict[str, Any]:
        # In vivo, brain-extracted images first (e.g. VALiDATe29's desc-brain), averages
        # of all subjects before sex-specific ones, then the finest voxels; unknown voxel
        # sizes fall back to the largest file
        best = min(
            cands,
            key=lambda f: (
                f.value('desc') not in (None, 'brain'),
                f.value('sex') is not None,
                _voxel_volume(f, md),
                -sizes.get(f.path, 0),
                f.path,
            ),
        )
        return {'kind': 'volume', 'layers': [best.path], 'variants': _variants(best, plain)}

    def plain_of(volumes: list[FileName], allowed: tuple[str, ...]) -> list[FileName]:
        return [f for f in volumes if not any(f.value(k) for k in _QUALIFIERS if k not in allowed)]

    anat = [f for f in files if f.kind == 'volume' and f.suffix in ANAT_SUFFIXES]
    for allowed in ((), ('desc',)):
        plain = plain_of(anat, allowed)
        for suffix in ANAT_SUFFIXES:
            cands = _first_cohort([f for f in plain if f.suffix == suffix])
            if cands:
                return best_of(cands, plain)

    meshes = [f for f in files if f.kind == 'mesh']
    for suffix in MESH_DEFAULT_SUFFIXES:
        cands = _first_cohort([f for f in meshes if f.suffix == suffix])
        if not cands:
            continue
        plain_cands = [f for f in cands if not f.value('desc')] or cands
        densest = max(density_rank(f.value('den')) for f in plain_cands)
        chosen = [f for f in plain_cands if density_rank(f.value('den')) == densest]
        by_hemi = {}
        for f in sorted(chosen, key=lambda f: f.path):
            by_hemi.setdefault(f.value('hemi') or '', f)
        layers = [by_hemi[h].path for h in sorted(by_hemi)]
        return {'kind': 'mesh', 'layers': layers, 'variants': []}

    images = [f for f in files if f.kind == 'volume' and section(f) == 'images']
    for allowed in ((), ('desc',)):
        plain = plain_of(images, allowed)
        cands = _first_cohort(plain)
        if cands:
            return best_of(cands, plain)
    return None


def _variants(base: FileName, candidates: list[FileName]) -> list[dict[str, Any]]:
    """Files that differ from ``base`` only in resolution or cohort."""
    fixed = {k: v for k, v in base.entities.items() if k not in ('res', 'cohort')}
    out = []
    for f in candidates:
        if f.suffix != base.suffix or f.extension != base.extension:
            continue
        rest = {k: v for k, v in f.entities.items() if k not in ('res', 'cohort')}
        if rest == fixed:
            out.append({'path': f.path, 'res': f.value('res'), 'cohort': f.value('cohort')})
    return sorted(out, key=lambda v: (_int_or(v['cohort'], -1), _int_or(v['res'])))


def _last_cohort(cands: list[FileName]) -> list[FileName]:
    values = {f.value('cohort') for f in cands if f.value('cohort')}
    if not values:
        return cands
    last = max(values, key=_cohort_order)
    return [f for f in cands if f.value('cohort') == last]


def thumbnail_source(
    files: list[FileName], view: dict[str, Any] | None, md: dict[str, Any], sizes: dict[str, int]
) -> str | None:
    """The (small) file a thumbnail is rendered from.

    Thumbnails use the oldest cohort (infant brains read poorly at thumbnail size), and
    a surface when the default volume is itself tied to a surface density (``den``),
    as fsaverage's T1w is.
    """
    by_path = {f.path: f for f in files}
    base = by_path[view['layers'][0]] if view else None
    if view and view['kind'] == 'volume' and not base.value('den'):
        variants = [by_path[v['path']] for v in view['variants']] or [base]
        # Coarsest voxels; unknown sizes fall back to the smallest file
        return max(
            _last_cohort(variants),
            key=lambda f: (
                _voxel_volume(f, md) if _voxel_volume(f, md) != math.inf else 0,
                -sizes.get(f.path, 0),
            ),
        ).path
    # Left hemisphere first; a right one is mirrored by the renderer
    for hemis in (('L', None), ('R',)):
        meshes = [f for f in files if f.kind == 'mesh' and f.value('hemi') in hemis]
        for suffix in MESH_THUMB_SUFFIXES:
            cands = _last_cohort([f for f in meshes if f.suffix == suffix and not f.value('desc')])
            if cands:
                # The smallest density smooth at card size (fsaverage's 3k/10k are faceted)
                return min(
                    cands,
                    key=lambda f: (
                        density_rank(f.value('den')) < 30_000,
                        density_rank(f.value('den')) or math.inf,
                        f.path,
                    ),
                ).path
    return base.path if base else None


# --- Templates -------------------------------------------------------------------------


def _description(tpl: TemplateFiles) -> dict[str, Any]:
    md: Any = {}
    if 'template_description.json' in tpl.texts:
        try:
            md = json.loads(tpl.texts['template_description.json'])
        except ValueError:
            LOGGER.warning('%s: invalid template_description.json', tpl.id)
    return md if isinstance(md, dict) else {}


def _archive_version(md: dict[str, Any]) -> str:
    """``2.0`` for templates of TemplateFlow 2.0 (and later), else ``1.x``.

    >>> _archive_version({'TemplateFlowVersion': '2.0.0'}), _archive_version({})
    ('2.0', '1.x')
    """
    version = md.get('TemplateFlowVersion')
    major = str(version).split('.', 1)[0] if version else ''
    return '2.0' if major.isdigit() and int(major) >= 2 else '1.x'


def _json_list(value: str | None) -> list[str] | str | None:
    """A cell of ``tpl-X_atlases.tsv`` that holds a JSON list (authors, references)."""
    text = _text(value)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return text
    return [str(v) for v in data if v] if isinstance(data, list) else text


def _atlas_table(tpl: TemplateFiles) -> dict[str, dict[str, Any]]:
    """Rows of ``tpl-X_atlases.tsv`` (TemplateFlow 2.0), by atlas label."""
    rows = {}
    for row in read_tsv(tpl.texts.get(f'tpl-{tpl.id}_atlases.tsv')):
        label = (row.get('atlas_id') or '').removeprefix('atlas-')
        if label:
            rows[label] = row
    return rows


def _atlas_record(
    tpl: TemplateFiles,
    label: str,
    table: dict[str, dict[str, Any]],
    root: ArchiveRoot | None,
    sidecar: str | None,
) -> dict[str, Any]:
    """What the profile says about one atlas.

    Templates of TemplateFlow 2.0 describe their atlases in ``atlas-<label>_description.json``
    (generated from a row of ``tpl-X_atlases.tsv``, which also points to the atlas's page);
    those of TemplateFlow 1.x (templates under review) in the JSON sidecar of the atlas's
    files.
    """
    row = table.get(label) or {}
    meta = _sidecar_meta(tpl.texts.get(f'atlas-{label}_description.json'))
    if meta is None and row:
        meta = {
            key: value
            for key, value in (
                ('Name', _text(row.get('name'))),
                ('Description', _text(row.get('description'))),
                ('Authors', _json_list(row.get('authors'))),
                ('Curators', _json_list(row.get('curators'))),
                ('License', _text(row.get('license'))),
                ('ReferencesAndLinks', _json_list(row.get('references_and_links'))),
            )
            if value
        } or None
    if meta is None and sidecar:
        meta = _sidecar_meta(tpl.texts.get(sidecar))
    record = None
    if meta and meta.get('License'):
        found, _ = licenses.from_string(meta['License'])
        if found is not None:
            record = {
                **{k: found.get(k) for k in _LICENSE_KEYS},
                'texts': license_texts(found.get('ids') or [], tpl, root),
            }
    readme = _text(row.get('readme'))
    return {
        'family': label,
        'files': [],
        'meta': meta,
        'license': record,
        'readme': readme if readme and readme in tpl.paths else None,
        'derived_from': _text(row.get('derived_from_atlas')),
    }


_LICENSE_KEYS = ('id', 'ids', 'label', 'family', 'url', 'summary', *licenses.PERMISSIONS)


def license_texts(
    ids: list[str], tpl: TemplateFiles, root: ArchiveRoot | None
) -> list[dict[str, str]]:
    """Where the texts of the licenses ``ids`` are: ``docs/licenses/<id>.txt`` of the
    template, else of the Archive (``scope``: ``template`` or ``archive``)."""
    found = []
    for license_id in ids:
        path = f'docs/licenses/{license_id}.txt'
        if path in tpl.paths:
            found.append({'id': license_id, 'scope': 'template', 'path': path})
        elif root and path in root.docs:
            found.append({'id': license_id, 'scope': 'archive', 'path': path})
    return found


def _participants(tpl: TemplateFiles) -> int | None:
    """How many participants ``tpl-X_participants.tsv`` lists."""
    rows = read_tsv(tpl.texts.get(f'tpl-{tpl.id}_participants.tsv'))
    return len(rows) or None


def _legacy_fields(
    f: FileName,
    tpl: TemplateFiles,
    template_id: str,
    legacy: dict[str, FileName],
    legacy_bids: list[FileName],
) -> dict[str, Any]:
    """How clients 25.x reach a file: its name in the legacy skeleton and a snippet."""
    formerly = tpl.formerly.get(f.path, [])
    name = f.path if f.path in legacy else next((o for o in formerly if o in legacy), None)
    if name is None:
        return {'needs_26': True}
    fields: dict[str, Any] = {}
    if name != f.path:
        fields['legacy_name'] = name
    old = legacy[name]
    if name == 'template_description.json':
        fields['legacy_snippet'] = snippet(template_id, old, {}, LEGACY_CLIENT)
    elif old.is_bids:
        query = snippet_query(old, legacy_bids, LEGACY_CLIENT)
        fields['legacy_snippet'] = snippet(template_id, old, query, LEGACY_CLIENT)
        if not snippet_is_exact(old, legacy_bids, query, LEGACY_CLIENT):
            fields['legacy_snippet_exact'] = False
    return fields


def build_template(
    tpl: TemplateFiles,
    cache: citations.CitationCache,
    out_dir: Path,
    offline: bool = False,
    snippets: bool = True,
    root: ArchiveRoot | None = None,
) -> dict[str, Any]:
    """One template's record. ``snippets``: add ``templateflow.api.get`` calls (only for
    templates in the Archive, which the client can download), for clients 26.0 and, when
    the legacy skeleton is known, 25.x."""
    md = _description(tpl)
    parsed = [parse(p) for p in tpl.paths]
    legacy: dict[str, FileName] = {}
    if snippets and tpl.legacy_paths is not None:
        legacy = {p: parse(p) for p in tpl.legacy_paths}
    legacy_bids = [f for f in legacy.values() if f.is_bids]
    downloadable = [f for f in parsed if tpl.available is None or f.path in tpl.available]
    bids = [f for f in parsed if f.is_bids]
    tables = [f for f in bids if f.extension in ('.tsv', '.json')]

    lut_dir = out_dir / 'luts' / tpl.id
    attached: set[str] = set()
    lut_cache: dict[str, dict[str, str]] = {}
    rows: list[dict[str, Any]] = []
    for f in parsed:
        row: dict[str, Any] = {
            'path': f.path,
            'name': f.basename,
            'kind': f.kind,
            'suffix': f.suffix,
            'ext': f.extension,
            'entities': {k: v for k, v in f.entities.items() if k != 'tpl'},
            'size': tpl.sizes.get(f.path),
            'section': section(f),
            'family': f.value('atlas'),
        }
        if tpl.available is not None and f.path not in tpl.available:
            row['missing'] = True
        if tpl.formerly.get(f.path):
            row['formerly'] = tpl.formerly[f.path]
        if snippets and f.is_bids:
            query = snippet_query(f, bids)
            row['snippet'] = snippet(tpl.id, f, query)
            if not snippet_is_exact(f, bids, query):
                row['snippet_exact'] = False
        elif snippets and f.path == 'template_description.json':
            row['snippet'] = snippet(tpl.id, f, {})
        if legacy:
            row.update(_legacy_fields(f, tpl, tpl.id, legacy, legacy_bids))
        if f.kind in ('volume', 'mesh', 'meshdata', 'xfm'):
            tsv = find_sidecar(f, tables, '.tsv')
            sidecar = find_sidecar(f, tables, '.json')
            if tsv:
                row['tsv'] = tsv.path
                attached.add(tsv.path)
            if sidecar:
                row['json'] = sidecar.path
                attached.add(sidecar.path)
            if tsv and f.kind == 'volume' and f.suffix in ('dseg', 'probseg'):
                row.update(_lookup(tpl, tsv, f.suffix, lut_dir, lut_cache))
            elif not tsv and f.kind == 'volume' and f.suffix == 'probseg' and f.value('atlas'):
                # 4D atlases often ship only the dseg table: frame k is label k + 1
                dseg_tsv = find_sidecar(replace(f, suffix='dseg'), tables, '.tsv')
                if dseg_tsv:
                    row.update(_lookup(tpl, dseg_tsv, 'probseg', lut_dir, lut_cache))
        rows.append(row)

    # What clients 25.x see differently, sidecars included (counted before they are folded)
    legacy_counts = (
        {
            'renamed': sum(1 for r in rows if r.get('legacy_name')),
            'new': sum(1 for r in rows if r.get('needs_26')),
        }
        if legacy
        else None
    )
    # Sidecars are reachable from their data file; list only the unattached ones
    rows = [r for r in rows if r['path'] not in attached]

    families: dict[str, dict[str, Any]] = {}
    table = _atlas_table(tpl)
    for r in rows:
        if r['section'] == 'atlases' and r['family']:
            if r['family'] not in families:
                # 1.x (templates under review): the sidecar of the family's first file
                # that has one
                sidecar = next(
                    (
                        o['json']
                        for o in rows
                        if o['family'] == r['family'] and o.get('json') and o['kind'] != 'json'
                    ),
                    None,
                )
                families[r['family']] = _atlas_record(tpl, r['family'], table, root, sidecar)
            families[r['family']]['files'].append(r['path'])
    for label in table:
        if label not in families:
            LOGGER.warning('%s: atlas-%s is described but has no files', tpl.id, label)
    # The publications of each atlas, for its page
    for family in families.values():
        family['references'] = citations.resolve_references(
            _as_list((family['meta'] or {}).get('ReferencesAndLinks')), cache, offline=offline
        )

    view = default_view(downloadable, md, tpl.sizes)
    cohorts = _cohorts(md, parsed, tpl.texts.get(f'tpl-{tpl.id}_cohorts.tsv'))
    resolutions = _resolutions(md, parsed)
    volumes = [f for f in parsed if f.kind == 'volume']
    modalities = [s for s in ANAT_SUFFIXES if any(f.suffix == s for f in volumes)]
    has_mesh = any(f.kind == 'mesh' for f in parsed)
    kind = 'both' if (modalities and has_mesh) else ('surface' if has_mesh else 'volume')
    species, species_common = _species(md.get('Species'))

    refs = citations.resolve_references(
        _as_list(md.get('ReferencesAndLinks')), cache, offline=offline
    )
    license_record = licenses.resolve(md.get('License'), tpl.texts.get('LICENSE'))
    license_record['text'] = tpl.texts.get('LICENSE')
    for row in rows:
        if row['kind'] not in ('volume', 'mesh', 'meshdata'):
            continue
        sidecar = _sidecar_meta(tpl.texts.get(row['json'])) if row.get('json') else None
        family = families.get(row['family']) if row['section'] == 'atlases' else None
        found = licenses.asset(
            license_record,
            (sidecar or {}).get('License'),
            is_atlas=row['section'] == 'atlases',
            atlas_license=(family or {}).get('license'),
        )
        if found:
            row['asset_license'] = found
    # Summary for the overview: one entry per atlas family (or file)
    asset_licenses: dict[str, dict[str, Any]] = {}
    for row in rows:
        found = row.get('asset_license') or {}
        if found.get('status') == 'different':
            name = row['family'] or row['name']
            asset_licenses.setdefault(name, {'name': name, **found})

    return {
        'id': tpl.id,
        'name': md.get('Name') or tpl.id,
        'description': md.get('Description'),
        'species': species,
        'species_common': species_common,
        'authors': _as_list(md.get('Authors')),
        'curators': _as_list(md.get('Curators')),
        'rrid': _rrid(md),
        'funding': _funding(md.get('Funding')),
        'acknowledgements': md.get('Acknowledgements'),
        'how_to_acknowledge': md.get('HowToAcknowledge'),
        'version': md.get('Version'),
        'bids_version': md.get('BIDSVersion'),
        'templateflow_version': md.get('TemplateFlowVersion'),
        'archive_version': _archive_version(md),
        'license': license_record,
        'asset_licenses': list(asset_licenses.values()),
        'references': refs,
        'cohorts': cohorts,
        'age': _age_summary(cohorts),
        'participants': _participants(tpl),
        'resolutions': resolutions,
        'modalities': modalities,
        'kind': kind,
        'group': 'mni' if tpl.id.startswith('MNI') else 'other',
        'updated': tpl.updated,
        'origin': tpl.origin,
        'changes': tpl.texts.get('CHANGES'),
        'readme': tpl.texts.get('README.md'),
        # Pages of the atlases and texts of the licenses (docs/atlases, docs/licenses)
        'docs': {p: t for p, t in sorted(tpl.texts.items()) if p.startswith('docs/')},
        'data_base_url': tpl.data_base_url,
        'default': view,
        'thumbnail_source': thumbnail_source(downloadable, view, md, tpl.sizes),
        'n_missing': sum(1 for r in rows if r.get('missing')),
        'thumbnail_etag': None,
        'atlases': sorted(families.values(), key=lambda a: a['family'].lower()),
        'n_files': len(tpl.paths),
        # Files clients 25.x reach under another name, and files they cannot reach
        'legacy': legacy_counts,
        'total_size': sum(tpl.sizes.get(p, 0) for p in tpl.paths) or None,
        'files': rows,
    }


def _lookup(
    tpl: TemplateFiles,
    tsv: FileName,
    suffix: str | None,
    lut_dir: Path,
    lut_cache: dict[str, dict[str, str]],
) -> dict[str, str]:
    """Write (once per TSV) the label colormap or frame names; return the row fields."""
    key = f'{tsv.path}:{suffix}'
    if key in lut_cache:
        return lut_cache[key]
    result: dict[str, str] = {}
    entries = labels.parse_table(tpl.texts.get(tsv.path, ''))
    if entries:
        stem = re.sub(r'[^A-Za-z0-9._-]', '_', tsv.path.replace('/', '__').removesuffix('.tsv'))
        # Frame names may come from a dseg table that also yields a colormap
        rel = f'luts/{tpl.id}/{stem}{"" if suffix == "dseg" else ".frames"}.json'
        lut_dir.mkdir(parents=True, exist_ok=True)
        if suffix == 'dseg':
            payload: Any = labels.colormap(entries)
            result = {'lut': rel}
        else:
            foreground = [
                e
                for e in entries
                if e['index'] > 0 and e['name'].lower() not in labels.BACKGROUND_NAMES
            ]
            payload = {'frames': labels.frame_names(foreground or entries)}
            result = {'frames': rel}
        (lut_dir.parent.parent / rel).write_text(json.dumps(payload, separators=(',', ':')))
    lut_cache[key] = result
    return result


_LOGIN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$')
_SHA = re.compile(r'^[0-9a-f]{40}$')
_GITHUB_URL = re.compile(r'^https://github\.com/[A-Za-z0-9._/-]+$')


def review_record(raw: Any) -> dict[str, Any] | None:
    """Keep the well-formed fields of a review entry (they end up in pages and links).

    >>> record = review_record({'pr': 200, 'pr_url': 'javascript:alert(1)', 'commit': 'abc'})
    >>> record['pr'], record['pr_url'], record['commit']
    (200, None, None)
    """
    if not isinstance(raw, dict):
        return None
    pr = raw.get('pr')
    text = lambda value, limit: value[:limit] if isinstance(value, str) else None  # noqa: E731
    url = lambda value: value if isinstance(value, str) and _GITHUB_URL.match(value) else None  # noqa: E731
    author = raw.get('author')
    commit = raw.get('commit')
    problems = raw.get('problems')
    return {
        'validation': _validation_record(raw.get('validation')),
        'pr': pr if isinstance(pr, int) and pr > 0 else None,
        'pr_url': url(raw.get('pr_url')),
        'title': text(raw.get('title'), 300),
        'author': author if isinstance(author, str) and _LOGIN.match(author) else None,
        'repo': url(raw.get('repo')),
        'commit': commit if isinstance(commit, str) and _SHA.match(commit) else None,
        'problems': {
            str(k): text(v, 300)
            for k, v in (problems.items() if isinstance(problems, dict) else [])
            if isinstance(v, str)
        },
    }


#: The only reports a page links to: the summary of a GitHub Actions run of templateflow
REPORT_URL = re.compile(
    r'https://github\.com/templateflow/(?!\.+/)[A-Za-z0-9._-]+/actions/runs/\d+'
)
VALIDATION_STATUS = ('pass', 'fail', 'not-run')


def _tally(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _validation_record(raw: Any) -> dict[str, Any] | None:
    """The result of ``tfmgr validate`` that intake-previews computes for a submission.

    ``status`` (``pass``, ``fail`` or ``not-run``), the counts of ``errors`` and
    ``warnings``, and ``report_url``, the run whose summary holds the full report. A record
    with the counts only (``summary``, from earlier intake-previews) gets its status from
    them.

    >>> _validation_record({'status': 'fail', 'errors': 2, 'warnings': 1,
    ...                     'report_url': 'javascript:alert(1)'})['report_url'] is None
    True
    >>> old = _validation_record({'ruleset': '26.0.0rc15', 'mode': 'strict',
    ...                           'summary': {'error': 2, 'warning': True, 'info': -1}})
    >>> old['summary'], old['status'], old['errors'], old['warnings']
    ({'error': 2}, 'fail', 2, None)
    """
    if not isinstance(raw, dict):
        return None
    summary = raw.get('summary') if isinstance(raw.get('summary'), dict) else {}
    ruleset = raw.get('ruleset')
    counts = {k: _tally(summary.get(k)) for k in ('error', 'warning', 'info')}
    errors = _tally(raw.get('errors'))
    warnings = _tally(raw.get('warnings'))
    errors = counts['error'] if errors is None else errors
    warnings = counts['warning'] if warnings is None else warnings
    status = raw.get('status') if raw.get('status') in VALIDATION_STATUS else None
    if status is None and errors is not None:
        status = 'fail' if errors else 'pass'
    if status == 'pass' and errors:
        status = 'fail'
    report = raw.get('report_url')
    return {
        'ruleset': ruleset[:40] if isinstance(ruleset, str) else None,
        'mode': raw.get('mode') if raw.get('mode') in ('strict', 'legacy', 'auto') else None,
        'summary': {k: n for k, n in counts.items() if n is not None},
        'status': status,
        'errors': errors,
        'warnings': warnings,
        'report_url': (
            report if isinstance(report, str) and REPORT_URL.fullmatch(report) else None
        ),
    }


def build_index(
    source: Source,
    out_dir: Path,
    citation_cache: Path | None = None,
    offline: bool = False,
    review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ``<out_dir>/templates.json`` (and label tables under ``<out_dir>/luts``).

    ``review`` (``{tpl-X: {pr, pr_url, title, author, repo, commit, problems, validation}}``)
    describes templates under review: the pull request proposing each one, why some of its
    files are not served (``problems``: ``{path: reason}``), and the result of their
    validation (``validation``: see ``_validation_record``).
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache = citations.CitationCache(citation_cache)
    templates = source.templates()
    tf_doi = f'https://doi.org/{citations.TEMPLATEFLOW_DOI}'
    if not offline:
        refs = [tf_doi]
        for tpl in templates:
            refs += _as_list(_description(tpl).get('ReferencesAndLinks'))
        citations.prefetch(refs, cache)

    records = []
    for tpl in templates:
        LOGGER.info('Indexing %s (%d files)', tpl.id, len(tpl.paths))
        try:
            record = build_template(
                tpl,
                cache,
                out_dir,
                offline=True,
                snippets=source.kind != 'dataset',
                root=source.archive_root,
            )
        except Exception:  # one broken template must not take the whole site down
            LOGGER.exception('%s: skipped, its metadata could not be indexed', tpl.id)
            continue
        info = review_record((review or {}).get(f'tpl-{tpl.id}'))
        if info:
            record['review'] = info
            for row in record['files']:
                reason = info['problems'].get(row['path'])
                if reason and row.get('missing'):
                    row['missing_reason'] = reason
        if record['thumbnail_source']:
            record['thumbnail_etag'] = tpl.etags.get(record['thumbnail_source'])
        records.append(record)

    # The publications of the atlases (known once their metadata are read)
    atlas_refs = [r['raw'] for rec in records for a in rec['atlases'] for r in a['references']]
    if not offline and atlas_refs:
        citations.prefetch(atlas_refs, cache)
        for rec in records:
            for atlas in rec['atlases']:
                atlas['references'] = citations.resolve_references(
                    [r['raw'] for r in atlas['references']], cache, offline=True
                )
    tf_ref = citations.resolve_references([tf_doi], cache, offline=True)[0]
    cache.save()
    index = {
        'schema': SCHEMA_VERSION,
        'generated': datetime.now(UTC).isoformat(timespec='seconds'),
        'source': source.info(),
        'templateflow_citation': tf_ref,
        # Documents at the root of the Archive (shared atlas pages, license texts)
        'archive': (
            {'docs': source.archive_root.docs, 'description': source.archive_root.description}
            if source.archive_root
            else None
        ),
        'templates': records,
    }
    (out_dir / 'templates.json').write_text(json.dumps(index, indent=1) + '\n')
    return index
