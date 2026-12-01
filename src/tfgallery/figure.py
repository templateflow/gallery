"""Compose template thumbnails into the TemplateFlow templates figure.

Same layout as the original figure: tiles with rounded frames, light blue for the MNI
portfolio and grey for the other templates, the template name rotated along the left side
of each tile, and the two groups side by side (two columns each, column-major).
"""

from __future__ import annotations

import json
import math
from pathlib import Path

MNI_COLOR = '#8fb0e3'
OTHER_COLOR = '#a6a6a6'
LABEL_COLOR = '#111111'
LEGEND_TEXT = '#808080'
#: Tile geometry, in tile units (a tile is 1.25 wide and 1 tall)
STRIP = 0.25
TILE_W = 1.0 + STRIP
TILE_H = 1.0
GAP = 0.12
PAD = 0.05
RADIUS = 0.07


def _label(record: dict) -> str:
    """The tile label; MNI-family templates drop the ``MNI`` prefix, as in the original."""
    tid = record['id']
    # A bare number (MNI305 -> '305') would be cryptic: keep those whole
    if record.get('group') == 'mni' and tid.startswith('MNI') and not tid[3:].isdigit():
        return tid[3:]
    return tid


def _place(n_mni: int, n_other: int) -> tuple[int, list[tuple[int, int]], list[tuple[int, int]]]:
    """Rows, and the (column, row) slots of each group (two columns each, column-major)."""
    rows = max(math.ceil(n_mni / 2), math.ceil(n_other / 2), 1)
    mni = [(i // rows, i % rows) for i in range(n_mni)]
    other = [(2 + i // rows, i % rows) for i in range(n_other)]
    return rows, mni, other


def render_figure(
    index_path: Path,
    thumbs_dir: Path,
    out_dir: Path,
    basename: str = 'templateflow_fig-templates',
) -> list[Path]:
    """Write ``<out_dir>/<basename>.png`` and ``.svg``; templates without a thumbnail are
    left out."""
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyBboxPatch
    from PIL import Image

    index = json.loads(Path(index_path).read_text())
    thumbs_dir, out_dir = Path(thumbs_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    tiles = [
        (r, thumbs_dir / f'{r["id"]}.png')
        for r in index.get('templates', [])
        if (thumbs_dir / f'{r["id"]}.png').exists()
    ]
    mni = [t for t in tiles if t[0].get('group') == 'mni']
    other = [t for t in tiles if t[0].get('group') != 'mni']
    rows, mni_slots, other_slots = _place(len(mni), len(other))

    width = 4 * TILE_W + 3 * GAP + 2 * PAD
    height = rows * TILE_H + (rows - 1) * GAP + 2 * PAD
    scale = 2.4  # inches per tile unit
    with mpl.rc_context({'svg.fonttype': 'none', 'font.family': 'sans-serif'}):
        fig = Figure(figsize=(width * scale, height * scale), facecolor='none')
        FigureCanvasAgg(fig)
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(0, width)
        ax.set_ylim(height, 0)  # rows go down
        ax.set_aspect('equal')
        ax.set_axis_off()
        ax.patch.set_alpha(0)
        renderer = fig.canvas.get_renderer()

        def origin(col: int, row: int) -> tuple[float, float]:
            return PAD + col * (TILE_W + GAP), PAD + row * (TILE_H + GAP)

        groups = ((mni, mni_slots, MNI_COLOR), (other, other_slots, OTHER_COLOR))
        labels = []
        for items, slots, color in groups:
            for (record, png), (col, row) in zip(items, slots, strict=True):
                x, y = origin(col, row)
                ax.add_patch(
                    FancyBboxPatch(
                        (x, y),
                        TILE_W,
                        TILE_H,
                        boxstyle=f'round,pad=0,rounding_size={RADIUS * 1.6}',
                        facecolor=color,
                        edgecolor='none',
                    )
                )
                inner = 0.06
                ix, iy = x + STRIP, y + inner
                side = TILE_H - 2 * inner
                clip = FancyBboxPatch(
                    (ix, iy),
                    side,
                    side,
                    boxstyle=f'round,pad=0,rounding_size={RADIUS}',
                    facecolor='black',
                    edgecolor='none',
                )
                ax.add_patch(clip)
                with Image.open(png) as image:
                    pixels = image.convert('RGB')
                    artist = ax.imshow(
                        pixels,
                        extent=(ix, ix + side, iy + side, iy),
                        interpolation='antialiased',
                        zorder=3,  # above the black backing patch
                    )
                artist.set_clip_path(clip)
                labels.append(
                    ax.text(
                        x + STRIP / 2,
                        y + TILE_H / 2,
                        _label(record),
                        rotation=90,
                        ha='center',
                        va='center',
                        color=LABEL_COLOR,
                        fontsize=30.0,
                    )
                )

        _fit_labels(ax, renderer, labels, max_height=TILE_H * 0.9, max_width=STRIP * 0.8)
        fontsize = labels[0].get_fontsize() if labels else 16.0
        _legend(ax, rows, mni_slots, other_slots, origin, fontsize)

        outputs = []
        for ext in ('png', 'svg'):
            path = out_dir / f'{basename}.{ext}'
            fig.savefig(path, transparent=True, dpi=120 if ext == 'png' else 72)
            outputs.append(path)
    return outputs


def _fit_labels(ax, renderer, labels, max_height, max_width):
    """One font size for all labels: the largest at which every label fits its strip."""
    if not labels:
        return
    to_px = ax.transData
    limit_h = abs(to_px.transform((0, max_height))[1] - to_px.transform((0, 0))[1])
    limit_w = abs(to_px.transform((max_width, 0))[0] - to_px.transform((0, 0))[0])
    size = labels[0].get_fontsize()
    ratio = 1.0
    for label in labels:
        box = label.get_window_extent(renderer=renderer)
        ratio = min(ratio, limit_h / box.height, limit_w / box.width)
    for label in labels:
        label.set_fontsize(size * ratio)


def _legend(ax, rows, mni_slots, other_slots, origin, fontsize):
    """Two small squares (MNI portfolio, other templates) in the first free slot."""
    from matplotlib.patches import FancyBboxPatch

    used = set(mni_slots) | set(other_slots)
    free = [(c, r) for c in range(4) for r in range(rows) if (c, r) not in used]
    if free:
        col, row = free[0]
        x, y = origin(col, row)
        y += 0.15
    else:
        x, y = PAD, PAD + rows * (TILE_H + GAP)
    for i, (color, text) in enumerate(
        ((MNI_COLOR, 'MNI portfolio'), (OTHER_COLOR, 'Other templates'))
    ):
        sy = y + i * 0.32
        ax.add_patch(
            FancyBboxPatch(
                (x, sy),
                0.2,
                0.2,
                boxstyle='round,pad=0,rounding_size=0.05',
                facecolor=color,
                edgecolor='none',
            )
        )
        ax.text(
            x + 0.3, sy + 0.1, text, va='center', ha='left', fontsize=fontsize, color=LEGEND_TEXT
        )
