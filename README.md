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
  names on hover (on a click for surfaces);
- Python (`templateflow.api.get`) and DataLad snippets for every file, for the python
  client 26.0 (TemplateFlow 2.0 names) and, with their earlier names, for clients 25.x
  (tabs in "Get it" choose the client of every snippet);
- the template's README.md ("About this template"), a page for each atlas (its metadata,
  publications, `docs/atlases/<label>.md` page and files), pages for the other Markdown
  documents and the license texts of `docs/`, and the Archive's shared atlas pages and
  license texts. Links between them follow relative links and TemplateFlow URIs
  (`tf::docs/atlases/<label>.md`, `tf:<template>:<path>`).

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
4. The `tfgallery` mkdocs plugin generates the gallery page, one profile page per
   template and the pages of atlases, documents and license texts from `templates.json`.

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
      # Optional (defaults shown)
      route: templates            # gallery, profiles, /templates/<id>/atlases/<label>/
      atlas_route: atlases        # shared atlas pages of the Archive
      license_route: licenses     # license texts of the Archive
      client_release: prerelease  # 'final' once the python client 26.0 is released
      # archive_url: https://www.templateflow.org  # (previews) where tf:: links to the
      #   Archive's shared atlas pages and license texts go, when this site has none
```

Markdown documents are untrusted on the intake site: raw HTML in them is escaped, links keep
only the http, https and mailto schemes (or resolve to a page or file of the Archive), and
images are dropped.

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
  gives the result of `tfmgr validate`:
  `{status, errors, warnings, report_url, ruleset, mode}`, where `status` is `pass`, `fail`
  or `not-run`, and `report_url` is the GitHub Actions run whose summary holds the full
  report (only `https://github.com/templateflow/<repo>/actions/runs/<id>` is kept). The
  profile page shows a green tick ("Validation passed") or a red cross with the counts,
  linking to that report, or "not checked". A record with the counts only
  (`{ruleset, mode, summary}`) gets its status from them.

Submissions are untrusted: symlinks are never followed (an annexed file is recognized by
its link text or pointer file and sized from its annex key), and files of templates not in
the Archive get no `templateflow.api.get` snippets.

## Licenses

Licenses come from the metadata first: the SPDX expression in `License` (template
description, atlas descriptions, sidecars) or on the first line of LICENSE
(`SPDX-License-Identifier:`). `src/tfgallery/data/licenses.yml` describes each license id
(label, family, what it permits) and maps known spellings of license names to SPDX ids (for
the TemplateFlow 1.x metadata of templates under review).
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
