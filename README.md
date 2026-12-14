# TemplateFlow gallery

Template gallery and profile pages for the [TemplateFlow Archive](https://www.templateflow.org).

This package builds a static, browsable profile for each template:

- fundamental metadata (license, species, cohorts, resolutions, authors, RRID);
- the original publications, resolved from their DOIs, with BibTeX;
- an interactive [niivue](https://github.com/niivue/niivue) viewer loading the template's
  data from S3, where files can be dragged in as layers;
- a cohort selector (next to the template name) and resolution and density selectors
  (above the viewer) that switch what is shown and which files are listed;
- an Atlases tab with one card per atlas family: pick a variant and load it, with region
  names on hover;
- Python (`templateflow.api.get`) and DataLad snippets for every file, for the python
  client 26.0 (TemplateFlow 2.0 names) and, with their earlier names, for clients 25.x.

It powers <https://www.templateflow.org/templates/> and the previews of templates under
review at <https://www.templateflow.org/intake-previews/>.

## How it works

1. `tfgallery index` reads the skeleton of TemplateFlow 2.0 (every file name, the contents
   of text files, the size of every file and the Archive's `renames.tsv`), the legacy
   skeleton (the names clients 25.x see), the documents at the root of the Archive (a
   checkout of the superdataset: shared atlas pages, license texts) and the S3 listing
   (which files are served), and writes `templates.json` with one record per template,
   plus the atlas lookup tables.
2. `tfgallery thumbs` renders one thumbnail per template (an axial slice, or a shaded
   surface), skipping templates whose source file did not change.
3. `tfgallery figure` composes the thumbnails into the TemplateFlow templates figure.
4. The `tfgallery` mkdocs plugin generates the gallery page and one profile page per
   template from `templates.json`.

```bash
tfgallery index --skeleton templateflow-skel-v2.zip --legacy-skeleton templateflow-skel.zip \
    --archive-root templateflow/ --archive-state archive-state.json \
    --citations cache/citations.json --out gallery-data
tfgallery thumbs --index gallery-data/templates.json --out gallery-data/thumbs
tfgallery figure --index gallery-data/templates.json --thumbs gallery-data/thumbs \
    --out docs/assets
```

```yaml
# mkdocs.yml
plugins:
  - search
  - tfgallery:
      data_dir: gallery-data
```

Templates under review are indexed from local datasets instead (git clones of the
submissions, without their annexed content), and their thumbnails rendered from local
copies:

```bash
tfgallery index --dataset reviews/ --data-base-url https://previews.example.org \
    --available available.json --review review.json --out gallery-data
tfgallery thumbs --index gallery-data/templates.json --out gallery-data/thumbs \
    --local-root thumb-sources/
```

- `available.json` (`{tpl-X: [paths]}`) lists the files served at `--data-base-url`; the
  others are listed as "not in preview".
- `review.json` (`{tpl-X: {pr, pr_url, title, author, repo, commit, problems, validation}}`)
  links each template to its pull request, says why files are not in the preview, and
  summarizes what `tfmgr validate` found (`{ruleset, mode, summary}`).

Submissions are untrusted: symlinks are never followed (an annexed file is recognized by
its link text or pointer file and sized from its annex key), and files of templates not in
the Archive get no `templateflow.api.get` snippets.

## Licenses

Licenses come from the metadata first: the SPDX expression in `License` (template
description, atlas descriptions, sidecars) or on the first line of LICENSE
(`SPDX-License-Identifier:`). `src/tfgallery/data/licenses.yml` describes each license id
(label, family, what it permits), holds the curated license of templates whose metadata do
not give one (TemplateFlow 1.x), and maps known spellings of license names to SPDX ids.
Ids it does not describe are shown as given. The summaries are not legal advice; the
profile page always links the full license text.

## Development

```bash
uv sync --group dev
uv run pytest                 # fast tests
uv run pytest -m slow         # needs network access and uv: runs every snippet with the
                              # python clients 26.0 and 25.x, each in its own environment
uv run ruff check && uv run ruff format --check
```
