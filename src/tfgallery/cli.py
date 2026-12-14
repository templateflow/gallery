"""Command line: ``tfgallery index | thumbs | figure``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import S3_BASE_URL, __version__


def _index(opts: argparse.Namespace) -> int:
    from .index import build_index
    from .sources import DatasetSource, SkeletonSource

    if opts.skeleton:
        source = SkeletonSource(
            opts.skeleton,
            data_base_url=opts.data_base_url,
            archive_state=opts.archive_state,
            list_s3=not opts.no_s3,
            legacy_skeleton=opts.legacy_skeleton,
            archive_root=opts.archive_root,
        )
    else:
        updated = json.loads(Path(opts.updated).read_text()) if opts.updated else None
        available = json.loads(Path(opts.available).read_text()) if opts.available else None
        source = DatasetSource(
            opts.dataset, data_base_url=opts.data_base_url, updated=updated, available=available
        )
    review = json.loads(Path(opts.review).read_text()) if opts.review else None
    index = build_index(
        source, opts.out, citation_cache=opts.citations, offline=opts.offline, review=review
    )
    print(f'Indexed {len(index["templates"])} templates into {opts.out}/templates.json')
    return 0


def _thumbs(opts: argparse.Namespace) -> int:
    from .thumbs import render_thumbnails

    done = render_thumbnails(
        opts.index, opts.out, force=opts.force, only=opts.only, local_root=opts.local_root
    )
    print(
        f'Thumbnails: {done["rendered"]} rendered, {done["cached"]} cached, '
        f'{done["failed"]} failed'
    )
    return 1 if done['failed'] and opts.strict else 0


def _figure(opts: argparse.Namespace) -> int:
    from .figure import render_figure

    outputs = render_figure(opts.index, opts.thumbs, opts.out, basename=opts.basename)
    print('Figure: ' + ', '.join(str(p) for p in outputs))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='tfgallery', description=__doc__)
    parser.add_argument('--version', action='version', version=__version__)
    parser.add_argument('-v', '--verbose', action='store_true')
    sub = parser.add_subparsers(dest='command', required=True)

    index = sub.add_parser('index', help='build templates.json and label tables')
    src = index.add_mutually_exclusive_group(required=True)
    src.add_argument('--skeleton', type=Path, help='TemplateFlow skeleton zip (the Archive)')
    src.add_argument('--dataset', type=Path, help='folder holding local tpl-* datasets')
    index.add_argument(
        '--data-base-url',
        default=S3_BASE_URL,
        help='URL prefix where tpl-*/ files are served (default: S3)',
    )
    index.add_argument(
        '--archive-state', type=Path, help="archive-state.json pushed by the superdataset's CI"
    )
    index.add_argument(
        '--legacy-skeleton',
        type=Path,
        help='(--skeleton) the legacy skeleton zip: names and snippets for clients 25.x',
    )
    index.add_argument(
        '--archive-root',
        type=Path,
        help='(--skeleton) a checkout of the superdataset (templateflow/templateflow): '
        'shared atlas pages, license texts and dataset_description.json',
    )
    index.add_argument(
        '--updated',
        type=Path,
        help='(--dataset) JSON {tpl-X: {commit, date}} overriding git dates',
    )
    index.add_argument(
        '--available',
        type=Path,
        help='(--dataset) JSON {tpl-X: [paths]} of the files served at --data-base-url',
    )
    index.add_argument(
        '--review',
        type=Path,
        help='JSON {tpl-X: {pr, pr_url, title, author, repo, commit, problems, validation}} '
        'for templates under review',
    )
    index.add_argument('--no-s3', action='store_true', help='do not list S3 for file sizes')
    index.add_argument('--citations', type=Path, help='DOI cache (read and updated)')
    index.add_argument('--offline', action='store_true', help='do not resolve new DOIs')
    index.add_argument('--out', type=Path, required=True, help='output folder')
    index.set_defaults(func=_index)

    thumbs = sub.add_parser('thumbs', help='render template thumbnails')
    thumbs.add_argument('--index', type=Path, required=True, help='templates.json')
    thumbs.add_argument('--out', type=Path, required=True, help='thumbnail folder')
    thumbs.add_argument('--force', action='store_true', help='ignore the ETag cache')
    thumbs.add_argument('--only', nargs='*', help='template identifiers to render')
    thumbs.add_argument('--strict', action='store_true', help='fail if any thumbnail fails')
    thumbs.add_argument(
        '--local-root',
        type=Path,
        help='read sources from <local-root>/tpl-<id>/ instead of downloading',
    )
    thumbs.set_defaults(func=_thumbs)

    figure = sub.add_parser('figure', help='render the composite templates figure')
    figure.add_argument('--index', type=Path, required=True, help='templates.json')
    figure.add_argument('--thumbs', type=Path, required=True, help='thumbnail folder')
    figure.add_argument('--out', type=Path, required=True, help='output folder')
    figure.add_argument('--basename', default='templateflow_fig-templates')
    figure.set_defaults(func=_figure)

    opts = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if opts.verbose else logging.WARNING,
        format='%(levelname)s: %(message)s',
    )
    return opts.func(opts)


if __name__ == '__main__':
    sys.exit(main())
