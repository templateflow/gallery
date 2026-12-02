"""Parse TemplateFlow file names into BIDS-like entities.

Entity keys and query names follow the python client's
``templateflow/conf/config.json`` (templateflow/python-client).
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: File-name key -> query argument of ``templateflow.api.get``, in the client's order
ENTITIES = {
    'tpl': 'template',
    'cohort': 'cohort',
    'res': 'resolution',
    'den': 'density',
    'atlas': 'atlas',
    'seg': 'segmentation',
    'scale': 'scale',
    'roi': 'roi',
    'label': 'label',
    'desc': 'desc',
    'space': 'space',
    'from': 'from',
    'to': 'to',
    'mode': 'mode',
    'hemi': 'hemi',
}
#: Entities the client types as integers (``res-01`` is queried as ``resolution=1``)
INT_ENTITIES = {'cohort', 'res'}

#: Anatomical (intensity) suffixes, in order of preference for the default view
ANAT_SUFFIXES = (
    'T1w',
    'T2w',
    'T2star',
    'T2starw',
    'T1map',
    'PD',
    'PDw',
    'T2map',
    'T2starmap',
    'FLAIR',
    'PDT2',
    'T1rho',
    'R1map',
    'R2map',
    'R2starmap',
    'PDmap',
    'MTsat',
    'UNIT1',
    'angio',
)
VOLUME_EXTENSIONS = ('.nii.gz', '.nii')
MESH_EXTENSIONS = ('.surf.gii',)
MESH_DATA_EXTENSIONS = ('.shape.gii', '.func.gii', '.label.gii')


@dataclass(frozen=True)
class FileName:
    """A parsed TemplateFlow file name."""

    path: str
    """Path relative to the template directory (POSIX separators)."""
    entities: dict[str, str] = field(default_factory=dict)
    """File-name entities in order of appearance, keys as in file names (``res``, ``den``...)."""
    suffix: str | None = None
    extension: str = ''

    @property
    def basename(self) -> str:
        return self.path.rsplit('/', 1)[-1]

    @property
    def is_bids(self) -> bool:
        return self.suffix is not None

    @property
    def kind(self) -> str:
        """Coarse file type: volume, mesh, meshdata, xfm, table, json, text or other."""
        if self.suffix == 'xfm':
            return 'xfm'
        if self.extension in VOLUME_EXTENSIONS:
            return 'volume'
        if self.extension in MESH_EXTENSIONS:
            return 'mesh'
        if self.extension in MESH_DATA_EXTENSIONS:
            # Surface data need a suffix (e.g. _dseg.label.gii). NMT31Sym ships region
            # surfaces (pointset + triangles) named *_desc-k3.label.gii, without one.
            return 'meshdata' if self.suffix else 'mesh'
        if self.extension == '.tsv':
            return 'table'
        if self.extension == '.json':
            return 'json'
        if self.basename in ('LICENSE', 'CHANGES', 'README') or self.extension in (
            '.md',
            '.txt',
            '.rst',
            '.py',
            '.sh',
        ):
            return 'text'
        return 'other'

    def value(self, key: str) -> str | None:
        return self.entities.get(key)


def parse(path: str) -> FileName:
    """Parse a path relative to the template directory.

    >>> f = parse('tpl-MNI152NLin2009cAsym_res-01_desc-brain_T1w.nii.gz')
    >>> f.entities, f.suffix, f.extension
    ({'tpl': 'MNI152NLin2009cAsym', 'res': '01', 'desc': 'brain'}, 'T1w', '.nii.gz')
    >>> parse('cohort-1/tpl-MNIInfant_cohort-1_res-1_T1w.nii.gz').entities['cohort']
    '1'
    >>> f = parse('tpl-fsLR_hemi-L_den-32k_midthickness.surf.gii')
    >>> f.suffix, f.extension, f.kind
    ('midthickness', '.surf.gii', 'mesh')
    >>> parse('template_description.json').is_bids
    False
    """
    path = path.replace('\\', '/').removeprefix('./')
    name = path.rsplit('/', 1)[-1]
    stem, dot, rest = name.partition('.')
    extension = f'.{rest}' if dot else ''
    if not stem.startswith('tpl-'):
        return FileName(path=path, extension=extension)

    entities: dict[str, str] = {}
    suffix = None
    for token in stem.split('_'):
        key, dash, value = token.partition('-')
        if dash:
            entities[key] = value
        else:
            suffix = token
    return FileName(path=path, entities=entities, suffix=suffix, extension=extension)


def query_value(key: str, value: str) -> str | int:
    """The value as the python client expects it (``res-01`` -> ``1``)."""
    if key in INT_ENTITIES and value.isdigit():
        return int(value)
    return value


def density_rank(value: str | None) -> float:
    """Sort key for surface densities such as ``32k`` or ``164k``."""
    if not value:
        return 0.0
    number = value.lower().rstrip('k')
    try:
        return float(number) * (1000 if value.lower().endswith('k') else 1)
    except ValueError:
        return 0.0
