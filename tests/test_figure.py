"""Composite templates figure (synthetic thumbnails)."""

import json

import pytest

pytest.importorskip('matplotlib')
Image = pytest.importorskip('PIL.Image')

from tfgallery import figure  # noqa: E402


def test_place():
    rows, mni, other = figure._place(3, 5)
    assert rows == 3
    assert mni == [(0, 0), (0, 1), (0, 2)]
    assert other == [(2, 0), (2, 1), (2, 2), (3, 0), (3, 1)]


def test_label():
    assert figure._label({'id': 'MNI152NLin2009cAsym', 'group': 'mni'}) == '152NLin2009cAsym'
    assert figure._label({'id': 'MNIInfant', 'group': 'mni'}) == 'Infant'
    assert figure._label({'id': 'Fischer344', 'group': 'other'}) == 'Fischer344'


def test_render_figure(tmp_path):
    thumbs = tmp_path / 'thumbs'
    thumbs.mkdir()
    records = [
        ('MNI152NLin2009cAsym', 'mni', (200, 200, 200)),
        ('MNIInfant', 'mni', (150, 150, 150)),
        ('Fischer344', 'other', (90, 90, 90)),
        ('NoThumb', 'other', None),
    ]
    for tid, _, color in records:
        if color:
            Image.new('RGB', (40, 40), color).save(thumbs / f'{tid}.png')
    index = tmp_path / 'templates.json'
    index.write_text(
        json.dumps({'templates': [{'id': tid, 'group': group} for tid, group, _ in records]})
    )

    outputs = figure.render_figure(index, thumbs, tmp_path / 'out', basename='fig')
    assert [p.name for p in outputs] == ['fig.png', 'fig.svg']
    with Image.open(outputs[0]) as image:
        assert image.mode == 'RGBA'
        width, height = image.size
        assert width > 500
        assert height > 200
    svg = outputs[1].read_text()
    assert '>152NLin2009cAsym<' in svg
    assert '>Infant<' in svg
    assert '>Fischer344<' in svg
    assert 'NoThumb' not in svg
    assert svg.count('<image') == 3
