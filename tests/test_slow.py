"""Checks against the real TemplateFlow skeletons and python clients (network access).

Each client runs in its own environment (``uv run --isolated``): 26.0 on the skeleton of
TemplateFlow 2.0, 25.x on the legacy skeleton.
"""

import json
import os
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

import pytest

SKELETONS = (
    'https://raw.githubusercontent.com/templateflow/python-client/master/templateflow/conf/'
)
#: Client release checked for each tab of the snippets, and the skeleton it reads
CLIENTS = {
    '26.0': ('26.0.0rc2', 'templateflow-skel-v2.zip'),
    '25.x': ('25.1.2', 'templateflow-skel.zip'),
}
HELPER = Path(__file__).parent / 'client_queries.py'


@pytest.fixture(scope='module')
def skeletons(tmp_path_factory):
    folder = tmp_path_factory.mktemp('skel')
    paths = {}
    for _, name in CLIENTS.values():
        paths[name] = folder / name
        urllib.request.urlretrieve(SKELETONS + name, paths[name])  # noqa: S310
    return paths


@pytest.fixture(scope='module')
def real_index(skeletons, tmp_path_factory):
    from tfgallery.index import build_index
    from tfgallery.sources import SkeletonSource

    source = SkeletonSource(
        skeletons['templateflow-skel-v2.zip'],
        list_s3=False,
        legacy_skeleton=skeletons['templateflow-skel.zip'],
    )
    return build_index(source, tmp_path_factory.mktemp('gallery'), offline=True)


def _run_client(version: str, home: Path, snippets: list[dict]) -> dict:
    if shutil.which('uv') is None:
        pytest.skip('uv is needed to run each client in its own environment')
    # Never inherit the TemplateFlow settings of the machine (e.g. a real TEMPLATEFLOW_HOME)
    env = {k: v for k, v in os.environ.items() if not k.startswith('TEMPLATEFLOW_')}
    env.update(
        TEMPLATEFLOW_HOME=str(home),
        TEMPLATEFLOW_USE_DATALAD='off',
        TEMPLATEFLOW_AUTOUPDATE='off',
    )
    command = [
        'uv', 'run', '--isolated', '--no-project', '--python', '3.13',
        '--with', f'templateflow=={version}', 'python', '-I', str(HELPER), str(home),
    ]  # fmt: skip
    done = subprocess.run(  # noqa: S603
        command,
        input=json.dumps(snippets),
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=1800,
    )
    return json.loads(done.stdout)


@pytest.mark.slow
@pytest.mark.parametrize('client', list(CLIENTS))
def test_snippets_return_exactly_one_file(client, skeletons, real_index, tmp_path):
    """Every snippet of a tab, run with that client, finds only its file."""
    from tfgallery.entities import CLIENT, LEGACY_CLIENT

    version, skeleton = CLIENTS[client]
    home = tmp_path / 'home'
    with zipfile.ZipFile(skeletons[skeleton]) as archive:
        archive.extractall(home)
    legacy = client == '25.x'
    key, exact = (
        ('legacy_snippet', 'legacy_snippet_exact') if legacy else ('snippet', 'snippet_exact')
    )
    checked, approximate = [], []
    for record in real_index['templates']:
        for row in record['files']:
            code = row.get(key)
            if not code or not code.startswith('tflow.get('):
                continue
            expected = row.get('legacy_name', row['path']) if legacy else row['path']
            if row.get(exact) is False:
                approximate.append(expected)
                continue  # flagged as approximate on the profile page
            checked.append(({'template': record['id'], 'snippet': code}, expected))
    assert checked
    out = _run_client(version, home, [snippet for snippet, _ in checked])
    assert out['version'] == version
    failures = [
        (snippet['snippet'], expected, result)
        for (snippet, expected), result in zip(checked, out['results'], strict=True)
        if result.get('found') != [expected]
    ]
    assert not failures, f'{len(failures)} snippets: {failures[:25]}'
    # Known naming limits (res-iso4mm; inv- and stat- for 25.x): keep them few and visible
    assert len(approximate) <= 10, approximate

    # The vendored entity settings follow the client's configuration
    spec = LEGACY_CLIENT if legacy else CLIENT
    entities = dict(out['entities'])
    assert set(spec.entities.values()) <= set(entities), set(spec.entities.values()) - set(
        entities
    )
    integers = {k for k, q in spec.entities.items() if entities.get(q) == 'int'}
    assert integers == set(spec.integers)
