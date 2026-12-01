"""Lookup tables come in many layouts across TemplateFlow."""

import pytest

from tfgallery.labels import colormap, frame_names, parse_table


@pytest.mark.parametrize(
    ('text', 'expected'),
    [
        # index, name, color (most templates)
        ('index\tname\tcolor\n0\t"Unknown"\t#000000\n1\tV1\t#ff0000\n', {0: 'Unknown', 1: 'V1'}),
        # hemi column (fsaverage, CerebA)
        ('index\themi\tname\tcolor\n5\tL\tbankssts\t#196428ff\n', {5: 'bankssts (L)'}),
        ('label\tname\themi\n80\tThird Ventricle\tL\n', {80: 'Third Ventricle (L)'}),
        # NMT31Sym SARM levels
        ('Index\tAbbreviation\tFull_Name\n1\ttel\ttelencephalon\n', {1: 'telencephalon'}),
        # NMT31Sym D99: no header, space separated
        (' 3 11l\n 4 11m\n', {3: '11l', 4: '11m'}),
        # dhcpVol: separate RGB columns
        (
            'index\tred\tgreen\tblue\topacity\tthing\tname\n1\t249\t255\t248\t1.0\t1\tCSF\n',
            {1: 'CSF'},
        ),
        # VALiDATe29
        (
            'label\ttissue\tabbreviation\tname\tcomment\n1\tGM\tPFC\tl_prefrontal\tn/a\n',
            {1: 'l_prefrontal'},
        ),
    ],
)
def test_parse_variants(text, expected):
    entries = parse_table(text)
    assert {e['index']: e['name'] for e in entries} == expected


def test_left_right_columns():
    text = (
        'Left Label Value\tRight Label Value\tabbreviation\tstructure\n'
        '2\t2\tcc\tCorpus Callosum\n95\t96\tCx\tCortex\n'
    )
    names = {e['index']: e['name'] for e in parse_table(text)}
    assert names == {2: 'Corpus Callosum', 95: 'Left Cortex', 96: 'Right Cortex'}


def test_colours():
    entries = parse_table('index\tred\tgreen\tblue\tname\n1\t10\t20\t30\tA\n')
    assert entries[0]['color'] == (10, 20, 30)
    entries = parse_table('index\tname\tcolor\n1\tA\t#0a141eff\n')
    assert entries[0]['color'] == (10, 20, 30)


def test_not_a_lookup_table():
    assert parse_table('ID\tAGE\tM/F\nOAS1_0061\t20\tF\n') is None
    assert parse_table('') is None


def test_colormap_background_and_fallback_colours():
    cmap = colormap(parse_table('index\tname\n2\tA\n3\tbackground\n'))
    assert cmap['I'] == [0, 2, 3]
    assert cmap['A'] == [0, 255, 0]  # index 0 and "background" are transparent
    assert len(set(zip(cmap['R'], cmap['G'], cmap['B'], strict=True))) == 3


def test_frame_names():
    entries = parse_table('Component\tDifumo_names\n2\tSecond\n1\tFirst\n')
    assert frame_names(entries) == ['First', 'Second']
