"""Render template thumbnails in the style of the original TemplateFlow figure.

Volumes become one axial slice in matplotlib's ``bone`` colormap on black; surfaces become
a grey, Lambertian-shaded lateral view of the left hemisphere. Rendering needs the
``render`` extra (matplotlib, nibabel, numpy), imported lazily.
"""

from __future__ import annotations

import http.client
import io
import json
import logging
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .citations import USER_AGENT

LOGGER = logging.getLogger('tfgallery')
#: Side of the square thumbnails, in pixels
SIZE = 400
MANIFEST = 'manifest.json'


def _download(url: str, dest: Path, retries: int = 3, timeout: float = 120.0) -> Path:
    """Download ``url`` into ``dest`` (a file path)."""
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})  # noqa: S310
    for attempt in range(retries + 1):
        try:
            with (
                urllib.request.urlopen(request, timeout=timeout) as response,  # noqa: S310
                dest.open('wb') as fh,
            ):
                shutil.copyfileobj(response, fh)
            return dest
        except urllib.error.HTTPError as exc:
            if (exc.code < 500 and exc.code != 429) or attempt == retries:
                raise
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError):
            if attempt == retries:
                raise
        time.sleep(2.0 * 2**attempt)
    return dest


def _figure(size: int = SIZE):
    """A square, black, axes-filling matplotlib figure (no pyplot state)."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    dpi = 100
    fig = Figure(figsize=(size / dpi, size / dpi), dpi=dpi, facecolor='black')
    FigureCanvasAgg(fig)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_facecolor('black')
    ax.set_axis_off()
    return fig, ax


def _save(fig, out_png: Path, out_webp: Path) -> None:
    from PIL import Image

    buffer = io.BytesIO()
    fig.savefig(buffer, format='png', facecolor='black', dpi=fig.dpi)
    buffer.seek(0)
    with Image.open(buffer) as image:
        image = image.convert('RGB')
        image.save(out_png, format='PNG', optimize=True)
        image.save(out_webp, format='WEBP', quality=85, method=6)


def _square_limits(ax, x0: float, x1: float, y0: float, y1: float, margin: float) -> None:
    side = max(x1 - x0, y1 - y0) * (1 + 2 * margin)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ax.set_xlim(cx - side / 2, cx + side / 2)
    ax.set_ylim(cy - side / 2, cy + side / 2)


def _unwrap_int16(data, dtype):
    """Undo int16 overflow (bright tissue stored as large negative values)."""
    import numpy as np

    if np.dtype(dtype) != np.int16 or data.min() > -16384:
        return data
    positive = data[data > 0]
    if positive.size and np.percentile(positive, 99.5) > 30000:
        return np.where(data < 0, data + 65536.0, data)
    return data


def _drop_constant_background(data):
    """Set a constant, non-zero background (filling most of the volume edges) to zero."""
    import numpy as np

    edges = np.concatenate(
        [data[[0, -1]].ravel(), data[:, [0, -1]].ravel(), data[:, :, [0, -1]].ravel()]
    )
    values, counts = np.unique(edges, return_counts=True)
    top = counts.argmax()
    if values[top] != 0 and counts[top] > 0.5 * edges.size:
        data = np.where(data == values[top], 0.0, data)
    return data


def axial_slice(path: Path) -> tuple[Any, tuple[float, float]]:
    """The axial slice shown in thumbnails, oriented RAS (rows = anterior-posterior).

    Returns the 2D array (``[y, x]``, anterior at the end) and the in-plane voxel size.
    """
    import nibabel as nb
    import numpy as np

    img = nb.as_closest_canonical(nb.load(str(path)))
    data = np.asanyarray(img.dataobj, dtype='float32')
    while data.ndim > 3:
        data = data[..., 0]
    data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
    zooms = [abs(float(z)) or 1.0 for z in img.header.get_zooms()[:3]]
    data = _unwrap_int16(data, img.get_data_dtype())
    data = _drop_constant_background(data)

    positive = np.clip(data, 0, None)
    fg = positive > np.percentile(positive[positive > 0], 20) if positive.any() else positive > 0
    profile = (positive * fg).sum(axis=(0, 1))
    zs = np.nonzero(profile)[0]
    if zs.size:
        com = float((profile * np.arange(profile.size)).sum() / profile.sum())
        # Slightly above the centre of mass: through the ventricles and basal ganglia
        k = round(com + 0.06 * float(zs[-1] - zs[0]))
        k = min(max(k, int(zs[0])), int(zs[-1]))
    else:
        k = data.shape[2] // 2
    return data[:, :, k].T, (zooms[0], zooms[1])


def render_volume(path: Path, out_png: Path, out_webp: Path, size: int = SIZE) -> None:
    import numpy as np

    plane, (zx, zy) = axial_slice(path)
    values = plane[plane > 0]
    if values.size == 0:
        values = plane.ravel()
    vmin = 0.0 if plane.min() >= 0 else float(np.percentile(plane, 1))
    # Noisy (non-black) backgrounds: the median of the slice border becomes black
    border = np.concatenate(
        [plane[:3].ravel(), plane[-3:].ravel(), plane[:, :3].ravel(), plane[:, -3:].ravel()]
    )
    background = float(np.median(border))
    if vmin < background < float(np.median(values)):
        vmin = background
    above = values[values > vmin]
    vmax = float(np.percentile(above if above.size else values, 99.5)) or 1.0
    if vmax <= vmin:
        vmax = vmin + 1.0

    # Crop to rows/columns with a fair amount of foreground (ignores scattered noise)
    height, width = plane.shape
    mask = plane > vmin + 0.1 * (vmax - vmin)
    rows = np.nonzero(mask.sum(axis=1) > max(2, 0.03 * width))[0]
    cols = np.nonzero(mask.sum(axis=0) > max(2, 0.03 * height))[0]
    if rows.size and cols.size:
        y0, y1, x0, x1 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
    else:
        y0, y1, x0, x1 = 0, height, 0, width

    fig, ax = _figure(size)
    ax.imshow(
        plane,
        cmap='bone',
        vmin=vmin,
        vmax=vmax,
        origin='lower',
        interpolation='bilinear',
        extent=(0, width * zx, 0, height * zy),
    )
    _square_limits(ax, x0 * zx, x1 * zx, y0 * zy, y1 * zy, margin=0.04)
    _save(fig, out_png, out_webp)


def _mesh_arrays(path: Path):
    import nibabel as nb
    import numpy as np

    gii = nb.load(str(path))
    coords = faces = None
    for darray in gii.darrays:
        intent = nb.nifti1.intent_codes.niistring[darray.intent]
        if intent == 'NIFTI_INTENT_POINTSET' or (
            coords is None and darray.data.ndim == 2 and darray.data.dtype.kind == 'f'
        ):
            coords = np.asarray(darray.data, dtype='float64')
        elif intent == 'NIFTI_INTENT_TRIANGLE' or (
            faces is None and darray.data.ndim == 2 and darray.data.dtype.kind in 'iu'
        ):
            faces = np.asarray(darray.data, dtype='int64')
    if coords is None or faces is None:
        raise ValueError(f'{path.name}: no pointset/triangle arrays')
    return coords, faces


def render_mesh(path: Path, out_png: Path, out_webp: Path, size: int = SIZE) -> None:
    """Lateral view of a (left) hemisphere, Lambertian grey shading, painter's algorithm."""
    import numpy as np
    from matplotlib.collections import PolyCollection

    coords, faces = _mesh_arrays(path)
    if '_hemi-R_' in path.name:
        # Mirror a right hemisphere so that the same camera shows its lateral side
        coords = coords * np.array([-1.0, 1.0, 1.0])
    tri = coords[faces]  # (n, 3, 3)
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    lengths = np.linalg.norm(normals, axis=1)
    keep = lengths > 0
    tri, normals = tri[keep], normals[keep] / lengths[keep, None]
    # Orient normals outwards (away from the mesh centroid), whatever the winding
    centroids = tri.mean(axis=1)
    if np.sum(np.einsum('ij,ij->i', normals, centroids - coords.mean(axis=0))) < 0:
        normals = -normals

    # Camera on the -x side (lateral view of a left hemisphere), z up, anterior to the left
    to_camera = np.array([-1.0, 0.0, 0.0])
    facing = normals @ to_camera > 0
    tri, normals, centroids = tri[facing], normals[facing], centroids[facing]
    light = np.array([-1.0, 0.35, 0.55])
    light /= np.linalg.norm(light)
    shade = 0.18 + 0.82 * np.clip(normals @ light, 0, 1)
    grey = np.clip(shade * 0.92, 0, 1)
    colors = np.stack([grey, grey, grey, np.ones_like(grey)], axis=1)

    order = np.argsort(-centroids[:, 0])  # far (large x) first
    polys = np.stack([-tri[:, :, 1], tri[:, :, 2]], axis=2)[order]
    colors = colors[order]

    fig, ax = _figure(size)
    ax.add_collection(PolyCollection(polys, facecolors=colors, edgecolors=colors, linewidths=0.25))
    px, py = -coords[:, 1], coords[:, 2]
    _square_limits(ax, px.min(), px.max(), py.min(), py.max(), margin=0.05)
    ax.set_aspect('equal')
    _save(fig, out_png, out_webp)


def render_file(path: Path, out_png: Path, out_webp: Path, size: int = SIZE) -> None:
    """Render a volume (NIfTI) or a surface (GIFTI) thumbnail."""
    if path.name.endswith('.gii'):
        render_mesh(path, out_png, out_webp, size)
    else:
        render_volume(path, out_png, out_webp, size)


def render_thumbnails(
    index_path: Path,
    out_dir: Path,
    force: bool = False,
    only: list[str] | None = None,
    local_root: Path | None = None,
) -> dict[str, int]:
    """Render ``<out_dir>/<id>.{png,webp}`` for every template of ``templates.json``.

    Templates whose source file and ETag match ``<out_dir>/manifest.json`` are skipped.
    With ``local_root``, sources are read from ``<local_root>/tpl-<id>/`` (e.g. templates
    under review) instead of being downloaded.
    """
    index_path, out_dir = Path(index_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    index = json.loads(index_path.read_text())
    manifest_path = out_dir / MANIFEST
    manifest: dict[str, dict[str, Any]] = (
        json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    )
    counts = {'rendered': 0, 'cached': 0, 'failed': 0}
    records = index.get('templates', [])
    wanted = set(only) if only else None

    with tempfile.TemporaryDirectory(prefix='tfgallery-') as tmp:
        for record in records:
            tid, source = record['id'], record.get('thumbnail_source')
            if not source or (wanted is not None and tid not in wanted):
                continue
            etag = record.get('thumbnail_etag')
            out_png, out_webp = out_dir / f'{tid}.png', out_dir / f'{tid}.webp'
            cached = manifest.get(tid, {})
            if (
                not force
                and etag
                and cached.get('source') == source
                and cached.get('etag') == etag
                and out_png.exists()
                and out_webp.exists()
            ):
                counts['cached'] += 1
                continue

            if local_root is not None:
                local, download = Path(local_root) / f'tpl-{tid}' / source, None
            else:
                # Encode each segment ('+' would read as a space on S3)
                quoted = '/'.join(urllib.parse.quote(part) for part in source.split('/'))
                download = record['data_base_url'] + quoted
                local = Path(tmp) / f'{tid}__{source.rsplit("/", 1)[-1]}'
            started = time.monotonic()
            try:
                if download:
                    _download(download, local)
                render_file(local, out_png, out_webp)
            except Exception as exc:  # noqa: BLE001 (one template must not stop the others)
                LOGGER.warning('Thumbnail for %s failed (%s): %s', tid, source, exc)
                counts['failed'] += 1
                continue
            finally:
                if download:
                    local.unlink(missing_ok=True)
            LOGGER.info('Thumbnail for %s in %.1f s', tid, time.monotonic() - started)
            manifest[tid] = {'source': source, 'etag': etag}
            counts['rendered'] += 1

    if wanted is None:
        current = {r['id'] for r in records if r.get('thumbnail_source')}
        for stale in sorted(set(manifest) - current):
            manifest.pop(stale)
            for ext in ('png', 'webp'):
                (out_dir / f'{stale}.{ext}').unlink(missing_ok=True)

    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True) + '\n')
    return counts
