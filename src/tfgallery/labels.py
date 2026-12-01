"""Turn TemplateFlow segmentation lookup tables (TSV) into niivue label colormaps.

TemplateFlow's ``*_dseg.tsv`` files do not share a single layout (``index, name, color``
is the most common), so columns are detected rather than assumed. ``*_probseg.tsv`` files
name the frames of 4D probabilistic atlases.
"""

from __future__ import annotations

import colorsys
import re
from typing import Any

INDEX_COLUMNS = ('index', 'label', 'component', 'id', 'value')
NAME_COLUMNS = (
    'name',
    'full_name',
    'difumo_names',
    'structure',
    'label_name',
    'abbreviation',
    'abbr',
)
BACKGROUND_NAMES = {'background', 'unknown', 'unlabeled', 'unlabelled', '???', 'bg'}
_HEX = re.compile(r'^#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$')


def _rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        cells = line.split('\t') if '\t' in line else line.split()
        rows.append([c.strip().strip('"').strip() for c in cells])
    return rows


def _int(value: str) -> int | None:
    try:
        number = float(value)
    except ValueError:
        return None
    return int(number) if number.is_integer() else None


def _find(header: list[str], candidates: tuple[str, ...]) -> int | None:
    lowered = [h.lower() for h in header]
    for name in candidates:
        if name in lowered:
            return lowered.index(name)
    return None


def _color(row: list[str], header: list[str]) -> tuple[int, int, int] | None:
    lowered = [h.lower() for h in header]
    for name in ('color', 'colour'):
        if name in lowered:
            idx = lowered.index(name)
            match = _HEX.match(row[idx]) if idx < len(row) else None
            if match:
                hexa = match.group(1)
                return int(hexa[0:2], 16), int(hexa[2:4], 16), int(hexa[4:6], 16)
    if all(c in lowered for c in ('red', 'green', 'blue')):
        try:
            return tuple(int(float(row[lowered.index(c)])) for c in ('red', 'green', 'blue'))
        except (ValueError, IndexError):
            return None
    return None


def _palette(n: int) -> list[tuple[int, int, int]]:
    """Distinct, deterministic colours (golden-angle hues)."""
    colours = []
    for i in range(n):
        h = (i * 0.618033988749895) % 1.0
        r, g, b = colorsys.hsv_to_rgb(h, 0.65, 0.95)
        colours.append((int(r * 255), int(g * 255), int(b * 255)))
    return colours


def parse_table(text: str) -> list[dict[str, Any]] | None:
    """Parse a lookup table into ``[{index, name, color}]`` entries, or None.

    >>> parse_table('index\\tname\\tcolor\\n1\\tV1\\t#ff0000\\n')
    [{'index': 1, 'name': 'V1', 'color': (255, 0, 0)}]
    """
    rows = _rows(text)
    if not rows:
        return None

    header = rows[0]
    if _int(header[0]) is not None:
        # No header row: positional ``index name`` (e.g. NMT31Sym's D99 table)
        header, body = ['index', 'name'], rows
    else:
        body = rows[1:]

    lowered = [h.lower() for h in header]
    index_cols = [i for i, h in enumerate(lowered) if 'label value' in h]
    if not index_cols:
        idx = _find(header, INDEX_COLUMNS)
        if idx is None:
            # First column holding integers on every row
            for col in range(len(header)):
                if body and all(col < len(r) and _int(r[col]) is not None for r in body):
                    idx = col
                    break
        if idx is None:
            return None
        index_cols = [idx]

    name_col = _find(header, NAME_COLUMNS)
    if name_col is None:
        name_col = next(
            (
                c
                for c in range(len(header))
                if c not in index_cols
                and body
                and _int(body[0][c] if c < len(body[0]) else '') is None
            ),
            None,
        )
    hemi_col = _find(header, ('hemi', 'hemisphere'))

    entries: dict[int, dict[str, Any]] = {}
    for row in body:
        name = row[name_col] if name_col is not None and name_col < len(row) else ''
        hemi = row[hemi_col] if hemi_col is not None and hemi_col < len(row) else ''
        if hemi in ('L', 'R') and not re.search(
            r'(^|[^a-z])(l|r|lh|rh|left|right)([^a-z]|$)', name.lower()
        ):
            name = f'{name} ({hemi})' if name else hemi
        values = [_int(row[c]) if c < len(row) else None for c in index_cols]
        if len(index_cols) == 2 and None not in values and values[0] != values[1]:
            sides = (f'Left {name}', f'Right {name}')
        else:
            sides = (name,) * len(values)
        for value, label in zip(values, sides, strict=True):
            if value is None or value in entries:
                continue
            entries[value] = {'index': value, 'name': label, 'color': _color(row, header)}

    if not entries:
        return None
    return sorted(entries.values(), key=lambda e: e['index'])


def colormap(entries: list[dict[str, Any]]) -> dict[str, list]:
    """A niivue ``ColorMap`` (``R, G, B, A, I, labels``) for ``NVImage.setColormapLabel``.

    Index 0 and background-like labels are transparent. Index 0 is always present:
    niivue clamps values below the table's first index to its first colour, which would
    paint the whole background.
    """
    if not any(e['index'] == 0 for e in entries):
        entries = [{'index': 0, 'name': '', 'color': (0, 0, 0)}, *entries]
    fallback = _palette(len(entries))
    cmap: dict[str, list] = {'R': [], 'G': [], 'B': [], 'A': [], 'I': [], 'labels': []}
    for entry, spare in zip(entries, fallback, strict=True):
        r, g, b = entry['color'] or spare
        transparent = entry['index'] == 0 or entry['name'].lower() in BACKGROUND_NAMES
        cmap['R'].append(r)
        cmap['G'].append(g)
        cmap['B'].append(b)
        cmap['A'].append(0 if transparent else 255)
        cmap['I'].append(entry['index'])
        cmap['labels'].append(entry['name'])
    return cmap


def frame_names(entries: list[dict[str, Any]]) -> list[str]:
    """Names of the frames of a 4D probseg, in frame order."""
    return [e['name'] for e in sorted(entries, key=lambda e: e['index'])]
