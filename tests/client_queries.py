"""Run gallery snippets with one release of the python client (used by ``test_slow.py``).

Usage: ``python -I client_queries.py HOME < snippets.json > results.json``

``snippets.json`` lists ``{"template", "snippet"}``; each ``tflow.get(...)`` snippet is run as
``TemplateFlowClient(root=HOME).ls(...)``, which lists files without downloading them.
Prints the client's version, the entities of its configuration and, for each snippet, the
paths found (relative to the template folder) or the error.
"""

import json
import os
import sys


def main() -> None:
    home = sys.argv[1]
    import templateflow
    from templateflow.client import TemplateFlowClient

    client = TemplateFlowClient(root=home)

    class Tflow:
        @staticmethod
        def get(template, **kwargs):
            return client.ls(template, **kwargs)

    config = json.loads(
        __import__('importlib.resources')
        .resources.files('templateflow')
        .joinpath('conf/config.json')
        .read_text()
    )
    results = []
    for item in json.load(sys.stdin):
        try:
            # The snippets are the gallery's own output, built from the skeleton's names
            found = eval(item['snippet'], {'__builtins__': {}}, {'tflow': Tflow})  # noqa: S307
        except Exception as exc:  # noqa: BLE001 (report every failing snippet)
            results.append({'error': repr(exc)[:200]})
            continue
        folder = os.path.join(home, f'tpl-{item["template"]}')
        results.append({'found': sorted(os.path.relpath(str(p), folder) for p in found)})
    json.dump(
        {
            'version': templateflow.__version__,
            'entities': [[e['name'], e.get('dtype')] for e in config['entities']],
            'results': results,
        },
        sys.stdout,
    )


if __name__ == '__main__':
    main()
