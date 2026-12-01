"""Thumbnail rendering and caching (synthetic data, no network)."""

import json
import shutil

import pytest

np = pytest.importorskip('numpy')
nb = pytest.importorskip('nibabel')
pytest.importorskip('matplotlib')
Image = pytest.importorskip('PIL.Image')

from tfgallery import thumbs  # noqa: E402

BASE = 'https://example.org/'


def _volume(path, shape=(24, 28, 20), background=0.0, dtype='float32'):
    grid = np.indices(shape).astype('float32')
    centre = (np.array(shape) - 1)[:, None, None, None] / 2
    radius = ((grid - centre) ** 2 / (np.array(shape)[:, None, None, None] / 2.5) ** 2).sum(0)
    data = np.where(radius < 1, 100.0 * (1.2 - radius), background).astype(dtype)
    img = nb.Nifti1Image(data, np.diag([2.0, 2.0, 2.0, 1.0]))
    img.set_data_dtype(dtype)
    nb.save(img, path)
    return path


def _mesh(path):
    """An octahedron, subdivided once (a coarse sphere)."""
    verts = np.array(
        [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], dtype='float32'
    )
    faces = np.array(
        [[0, 2, 4], [2, 1, 4], [1, 3, 4], [3, 0, 4], [2, 0, 5], [1, 2, 5], [3, 1, 5], [0, 3, 5]],
        dtype='int32',
    )
    gii = nb.gifti.GiftiImage(
        darrays=[
            nb.gifti.GiftiDataArray(verts * 50, intent='NIFTI_INTENT_POINTSET'),
            nb.gifti.GiftiDataArray(faces, intent='NIFTI_INTENT_TRIANGLE'),
        ]
    )
    nb.save(gii, path)
    return path


@pytest.fixture
def archive(tmp_path, monkeypatch):
    """A fake index with a volume, a mesh, a template without source and a broken file."""
    src = tmp_path / 'src'
    src.mkdir()
    files = {
        f'{BASE}tpl-Vol/tpl-Vol_res-01_T1w.nii.gz': _volume(src / 'vol.nii.gz'),
        f'{BASE}tpl-Surf/tpl-Surf_hemi-L_pial.surf.gii': _mesh(src / 'mesh.surf.gii'),
        f'{BASE}tpl-Bad/tpl-Bad_T1w.nii.gz': src / 'bad.nii.gz',
    }
    (src / 'bad.nii.gz').write_bytes(b'not a nifti')
    downloads = []

    def fake_download(url, dest, **kwargs):
        downloads.append(url)
        shutil.copy(files[url], dest)
        return dest

    monkeypatch.setattr(thumbs, '_download', fake_download)
    records = [
        {'id': 'Vol', 'source': 'tpl-Vol_res-01_T1w.nii.gz'},
        {'id': 'Surf', 'source': 'tpl-Surf_hemi-L_pial.surf.gii'},
        {'id': 'Bad', 'source': 'tpl-Bad_T1w.nii.gz'},
        {'id': 'Empty', 'source': None},
    ]
    index = {
        'templates': [
            {
                'id': r['id'],
                'group': 'other',
                'data_base_url': f'{BASE}tpl-{r["id"]}/',
                'thumbnail_source': r['source'],
                'thumbnail_etag': f'etag-{r["id"]}' if r['source'] else None,
            }
            for r in records
        ]
    }
    index_path = tmp_path / 'templates.json'
    index_path.write_text(json.dumps(index))
    return index_path, downloads


def test_render_and_cache(archive, tmp_path):
    index_path, downloads = archive
    out = tmp_path / 'thumbs'

    counts = thumbs.render_thumbnails(index_path, out)
    assert counts == {'rendered': 2, 'cached': 0, 'failed': 1}
    for tid in ('Vol', 'Surf'):
        for ext in ('png', 'webp'):
            with Image.open(out / f'{tid}.{ext}') as image:
                assert image.size == (thumbs.SIZE, thumbs.SIZE)
    with Image.open(out / 'Vol.png') as image:
        pixels = np.asarray(image.convert('L'))
    assert pixels[0, 0] == 0  # black background
    assert pixels.max() > 100  # something was drawn
    manifest = json.loads((out / 'manifest.json').read_text())
    assert manifest == {
        'Surf': {'etag': 'etag-Surf', 'source': 'tpl-Surf_hemi-L_pial.surf.gii'},
        'Vol': {'etag': 'etag-Vol', 'source': 'tpl-Vol_res-01_T1w.nii.gz'},
    }

    # Unchanged ETags: nothing is downloaded again (the broken one is retried)
    downloads.clear()
    counts = thumbs.render_thumbnails(index_path, out)
    assert counts == {'rendered': 0, 'cached': 2, 'failed': 1}
    assert downloads == [f'{BASE}tpl-Bad/tpl-Bad_T1w.nii.gz']

    # A new ETag re-renders that template only; --only restricts the run
    index = json.loads(index_path.read_text())
    index['templates'][0]['thumbnail_etag'] = 'etag-Vol-2'
    index_path.write_text(json.dumps(index))
    counts = thumbs.render_thumbnails(index_path, out, only=['Vol', 'Surf'])
    assert counts == {'rendered': 1, 'cached': 1, 'failed': 0}

    counts = thumbs.render_thumbnails(index_path, out, force=True, only=['Surf'])
    assert counts == {'rendered': 1, 'cached': 0, 'failed': 0}


def test_prune_stale(archive, tmp_path):
    index_path, _ = archive
    out = tmp_path / 'thumbs'
    thumbs.render_thumbnails(index_path, out)
    index = json.loads(index_path.read_text())
    index['templates'] = [t for t in index['templates'] if t['id'] != 'Surf']
    index_path.write_text(json.dumps(index))

    thumbs.render_thumbnails(index_path, out)
    assert not (out / 'Surf.png').exists()
    assert not (out / 'Surf.webp').exists()
    assert 'Surf' not in json.loads((out / 'manifest.json').read_text())
    assert (out / 'Vol.png').exists()


def test_unwrap_int16():
    data = np.array([100.0, 30000.0, -30000.0, 32000.0], dtype='float32')
    fixed = thumbs._unwrap_int16(data, np.int16)
    assert fixed.tolist() == [100.0, 30000.0, 35536.0, 32000.0]
    # Other types, and int16 data without overflow, are left alone
    assert thumbs._unwrap_int16(data, np.float32) is data
    small = np.array([-10.0, 5.0], dtype='float32')
    assert thumbs._unwrap_int16(small, np.int16) is small


def test_constant_background(tmp_path):
    data = np.full((10, 10, 10), 7.0, dtype='float32')
    data[3:7, 3:7, 3:7] = 50.0
    cleaned = thumbs._drop_constant_background(data)
    assert cleaned[0, 0, 0] == 0
    assert cleaned[5, 5, 5] == 50.0

    path = _volume(tmp_path / 'bg.nii.gz', background=7.0)
    plane, zooms = thumbs.axial_slice(path)
    assert plane[0, 0] == 0
    assert zooms == (2.0, 2.0)


def test_local_root_reads_files_in_place(tmp_path):
    """Templates under review: sources are read from disk, never downloaded or deleted."""
    root = tmp_path / 'reviews'
    (root / 'tpl-New').mkdir(parents=True)
    source = _volume(root / 'tpl-New' / 'tpl-New_res-1_T1w.nii.gz')
    index_path = tmp_path / 'templates.json'
    index_path.write_text(
        json.dumps(
            {
                'templates': [
                    {
                        'id': 'New',
                        'group': 'other',
                        'data_base_url': '../data/tpl-New/',  # relative: not downloadable
                        'thumbnail_source': source.name,
                        'thumbnail_etag': None,
                    }
                ]
            }
        )
    )
    counts = thumbs.render_thumbnails(index_path, tmp_path / 'thumbs', local_root=root)
    assert counts == {'rendered': 1, 'cached': 0, 'failed': 0}
    assert (tmp_path / 'thumbs' / 'New.webp').exists()
    assert source.exists()


def test_urls_are_quoted(archive, tmp_path, monkeypatch):
    index_path, _ = archive
    index = json.loads(index_path.read_text())
    index['templates'] = [dict(index['templates'][0], thumbnail_source='a+b c.nii.gz')]
    index_path.write_text(json.dumps(index))
    seen = []
    monkeypatch.setattr(thumbs, '_download', lambda url, dest, **kw: seen.append(url) or 1 / 0)
    thumbs.render_thumbnails(index_path, tmp_path / 'out')
    assert seen == [f'{BASE}tpl-Vol/a%2Bb%20c.nii.gz']
