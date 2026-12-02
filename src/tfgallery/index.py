"""Build the gallery index (``templates.json``) from a source of templates."""

from __future__ import annotations

import json
import keyword
import logging
import math
import re
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import citations, labels, licenses
from .entities import (
    ANAT_SUFFIXES,
    ENTITIES,
    INT_ENTITIES,
    FileName,
    density_rank,
    parse,
    query_value,
)
from .sources import Source, TemplateFiles

LOGGER = logging.getLogger('tfgallery')
SCHEMA_VERSION = 1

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
_QUALIFIERS = ('desc', 'label', 'atlas', 'roi', 'seg', 'hemi', 'space', 'scale')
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


def _norm(key: str, value: str) -> str | int:
    return query_value(key, value)


def _matches(other: FileName, query: dict[str, str | None], f: FileName) -> bool:
    if other.suffix != f.suffix or other.extension != f.extension:
        return False
    for key, value in query.items():
        theirs = other.entities.get(key)
        if value is None:
            if theirs is not None:
                return False
        elif theirs is None or _norm(key, theirs) != _norm(key, value):
            return False
    return True


def snippet_query(f: FileName, files: list[FileName]) -> dict[str, str | None]:
    """Entities to pass to ``templateflow.api.get`` so that it returns exactly ``f``.

    Unspecified entities match anything in the client, so entities that other matching
    files carry (and ``f`` does not) are set to None until the query is unique.
    Entities the client does not know (e.g. ``inv-``) cannot be queried and are left out.
    """
    query: dict[str, str | None] = {
        k: v for k, v in f.entities.items() if k in ENTITIES and k != 'tpl'
    }
    order = list(ENTITIES)
    while True:
        clashes = [o for o in files if o.path != f.path and _matches(o, query, f)]
        if not clashes:
            return query
        extra = {
            k
            for o in clashes
            for k in o.entities
            if k in ENTITIES and k not in query and k not in _NEVER_NONE
        }
        if not extra:
            return query  # identical names in different folders; cannot disambiguate
        key = min(extra, key=lambda k: order.index(k) if k in order else len(order))
        query[key] = None


def snippet_is_exact(f: FileName, files: list[FileName], query: dict[str, str | None]) -> bool:
    """Whether the client returns only ``f`` for ``query``.

    False when ``f`` cannot be queried by name, or when another file differs only in
    entities the client does not know (e.g. SUIT's ``stat-confidence`` variants).
    """
    if not queryable(f):
        return False
    return not any(o.path != f.path and _matches(o, query, f) for o in files)


def queryable(f: FileName) -> bool:
    """Whether the python client can select this file by its entities.

    It cannot when the name carries entities missing from the client's configuration
    (e.g. ``inv-``, ``stat-``) or a non-integer resolution (e.g. ``res-iso4mm``).
    """
    for key, value in f.entities.items():
        if key not in ENTITIES:
            return False
        if key in INT_ENTITIES and not value.isdigit():
            return False
    return True


def snippet(template_id: str, f: FileName, query: dict[str, str | None]) -> str:
    """``tflow.get(...)`` call for a file."""
    if f.path == 'template_description.json':
        return f'tflow.get_metadata({template_id!r})'
    args = [repr(template_id)]
    extra: dict[str, Any] = {}
    for key in sorted(query, key=lambda k: list(ENTITIES).index(k) if k in ENTITIES else 99):
        name = ENTITIES.get(key, key)
        raw = query[key]
        value = None if raw is None else query_value(key, raw)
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


def _cohorts(md: dict[str, Any], files: list[FileName] = ()) -> list[dict[str, Any]]:
    """The template's cohorts: those described in the metadata and those in file names."""
    cohorts = md.get('cohort')
    cohorts = cohorts if isinstance(cohorts, dict) else {}
    out = []
    for key, spec in cohorts.items():
        spec = spec if isinstance(spec, dict) else {}
        units = spec.get('units')
        out.append(
            {
                'id': str(key),
                'age': _numbers(spec.get('age'), 2),
                'units': units if isinstance(units, str) else None,
                'extra': {k: v for k, v in spec.items() if k not in ('age', 'units')},
            }
        )
    known = {_int_or(c['id'], c['id']) for c in out}
    for value in sorted({f.value('cohort') for f in files if f.value('cohort')}):
        if _int_or(value, value) not in known:
            known.add(_int_or(value, value))
            out.append({'id': value, 'age': None, 'units': None, 'extra': {}})
    for c in out:
        c['label'] = _cohort_label(c)
    return sorted(out, key=lambda c: (_int_or(c['id']), c['id']))


def _cohort_label(cohort: dict[str, Any]) -> str:
    """How a cohort is named in the cohort selector.

    >>> _cohort_label({'id': '2', 'age': [2.0, 5.0], 'units': 'months', 'extra': {}})
    'cohort-2 · 2 to 5 months'
    >>> _cohort_label({'id': '1', 'age': [11.86, 14.43], 'units': 'weeks',
    ...                'extra': {'name': '3 months'}})
    'cohort-1 · 3 months (11.86 to 14.43 weeks)'
    >>> _cohort_label({'id': '36', 'age': None, 'units': 'months', 'extra': {}})
    'cohort-36'
    """
    age = cohort.get('age')
    age_text = None
    if age and len(age) == 2:
        age_text = f'{age[0]:g} to {age[1]:g} {cohort.get("units") or ""}'.rstrip()
    name = cohort.get('extra', {}).get('name')
    name = name.strip() if isinstance(name, str) and name.strip() else None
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


def build_template(
    tpl: TemplateFiles,
    cache: citations.CitationCache,
    out_dir: Path,
    offline: bool = False,
    snippets: bool = True,
) -> dict[str, Any]:
    """One template's record. ``snippets``: add ``templateflow.api.get`` calls (only for
    templates in the Archive, which the client can download)."""
    md = _description(tpl)
    parsed = [parse(p) for p in tpl.paths]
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
        if snippets and f.is_bids:
            query = snippet_query(f, bids)
            row['snippet'] = snippet(tpl.id, f, query)
            if not snippet_is_exact(f, bids, query):
                row['snippet_exact'] = False
        elif snippets and f.path == 'template_description.json':
            row['snippet'] = snippet(tpl.id, f, {})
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

    # Sidecars are reachable from their data file; list only the unattached ones
    rows = [r for r in rows if r['path'] not in attached]

    families: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r['section'] == 'atlases' and r['family']:
            fam = families.setdefault(
                r['family'], {'family': r['family'], 'files': [], 'meta': None}
            )
            fam['files'].append(r['path'])
            if fam['meta'] is None and r.get('json'):
                fam['meta'] = _sidecar_meta(tpl.texts.get(r['json']))

    view = default_view(downloadable, md, tpl.sizes)
    cohorts = _cohorts(md, parsed)
    resolutions = _resolutions(md, parsed)
    volumes = [f for f in parsed if f.kind == 'volume']
    modalities = [s for s in ANAT_SUFFIXES if any(f.suffix == s for f in volumes)]
    has_mesh = any(f.kind == 'mesh' for f in parsed)
    kind = 'both' if (modalities and has_mesh) else ('surface' if has_mesh else 'volume')
    species, species_common = _species(md.get('Species'))

    refs = citations.resolve_references(
        _as_list(md.get('ReferencesAndLinks')), cache, offline=offline
    )
    license_record = licenses.resolve(tpl.id, md.get('License'))
    license_record['text'] = tpl.texts.get('LICENSE')
    for row in rows:
        if row['kind'] not in ('volume', 'mesh', 'meshdata'):
            continue
        sidecar = _sidecar_meta(tpl.texts.get(row['json'])) if row.get('json') else None
        found = licenses.asset(
            license_record,
            row['entities'],
            (sidecar or {}).get('License'),
            is_atlas=row['section'] == 'atlases',
        )
        if found:
            row['asset_license'] = found
    # Summary for the overview: one entry per atlas family (or curated scope)
    asset_licenses: dict[str, dict[str, Any]] = {}
    for row in rows:
        found = row.get('asset_license') or {}
        if found.get('status') == 'different':
            name = row['family'] or found.get('scope') or row['name']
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
        'license': license_record,
        'asset_licenses': list(asset_licenses.values()),
        'references': refs,
        'cohorts': cohorts,
        'age': _age_summary(cohorts),
        'resolutions': resolutions,
        'modalities': modalities,
        'kind': kind,
        'group': 'mni' if tpl.id.startswith('MNI') else 'other',
        'updated': tpl.updated,
        'origin': tpl.origin,
        'changes': tpl.texts.get('CHANGES'),
        'data_base_url': tpl.data_base_url,
        'default': view,
        'thumbnail_source': thumbnail_source(downloadable, view, md, tpl.sizes),
        'n_missing': sum(1 for r in rows if r.get('missing')),
        'thumbnail_etag': None,
        'atlases': sorted(families.values(), key=lambda a: a['family'].lower()),
        'n_files': len(tpl.paths),
        'total_size': sum(s for s in tpl.sizes.values()) or None,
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


def build_index(
    source: Source,
    out_dir: Path,
    citation_cache: Path | None = None,
    offline: bool = False,
    review: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build ``<out_dir>/templates.json`` (and label tables under ``<out_dir>/luts``).

    ``review`` (``{tpl-X: {pr, pr_url, title, author, repo, commit, problems}}``) describes
    templates under review: the pull request proposing each one, and why some of its files
    are not served (``problems``: ``{path: reason}``).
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
                tpl, cache, out_dir, offline=True, snippets=source.kind != 'dataset'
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

    tf_ref = citations.resolve_references([tf_doi], cache, offline=True)[0]
    cache.save()
    index = {
        'schema': SCHEMA_VERSION,
        'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'source': source.info(),
        'templateflow_citation': tf_ref,
        'templates': records,
    }
    (out_dir / 'templates.json').write_text(json.dumps(index, indent=1) + '\n')
    return index
