"""Checks against the real TemplateFlow skeleton and python client (network access)."""

import os
import urllib.request
import zipfile

import pytest

SKELETON_URL = (
    'https://raw.githubusercontent.com/templateflow/python-client/master/'
    'templateflow/conf/templateflow-skel.zip'
)


@pytest.fixture(scope='module')
def real_skeleton(tmp_path_factory):
    path = tmp_path_factory.mktemp('skel') / 'templateflow-skel.zip'
    urllib.request.urlretrieve(SKELETON_URL, path)
    return path


@pytest.mark.slow
def test_snippets_return_exactly_one_file(real_skeleton, tmp_path, monkeypatch):
    """Every per-file snippet, run through the python client, matches only its file."""
    home = tmp_path / 'home'
    with zipfile.ZipFile(real_skeleton) as archive:
        archive.extractall(home)
    monkeypatch.setenv('TEMPLATEFLOW_HOME', str(home))
    monkeypatch.setenv('TEMPLATEFLOW_USE_DATALAD', 'off')
    monkeypatch.setenv('TEMPLATEFLOW_AUTOUPDATE', 'off')
    client = pytest.importorskip('templateflow.client')

    from tfgallery.entities import ENTITIES, parse, query_value
    from tfgallery.index import snippet_is_exact, snippet_query
    from tfgallery.sources import SkeletonSource

    tf = client.TemplateFlowClient(root=home)
    failures = []
    approximate = []
    for tpl in SkeletonSource(real_skeleton, list_s3=False).templates():
        files = [f for f in (parse(p) for p in tpl.paths) if f.is_bids]
        for f in files:
            query = snippet_query(f, files)
            if not snippet_is_exact(f, files, query):
                approximate.append(f.path)
                continue  # flagged as approximate on the profile page
            kwargs = {
                ENTITIES.get(k, k): (None if v is None else query_value(k, v))
                for k, v in query.items()
            }
            try:
                found = tf.ls(tpl.id, suffix=f.suffix, extension=f.extension, **kwargs)
            except Exception as exc:  # noqa: BLE001 (report every failing file)
                failures.append((tpl.id, f.path, repr(exc)[:120]))
                continue
            got = sorted(os.path.relpath(p, home / f'tpl-{tpl.id}') for p in found)
            if got != [f.path]:
                failures.append((tpl.id, f.path, got[:3]))
    assert not failures, f'{len(failures)} files: {failures[:25]}'
    # Known naming limits (res-iso4mm, inv-, stat-): keep them few and visible
    assert len(approximate) <= 10, approximate
