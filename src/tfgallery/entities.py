"""Parse TemplateFlow file names into BIDS-like entities.

Each python client reads entities from file names with the regular expressions of its
``templateflow/conf/config.json`` (templateflow/python-client). ``CLIENT`` (26.0) and
``LEGACY_CLIENT`` (25.x) are snapshots of those settings: the entity keys, the arguments of
``templateflow.api.get`` that select them, and the values each client can read. ``CLIENT``
lists entities in the order of TemplateFlow 2.0 file names (tfmanager's ``entities.yaml``),
so that snippets read like the file names. The slow tests compare them with the clients.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Client:
    """What one release of the python client can select by file-name entities."""

    name: str
    """How pages name the release (e.g. ``26.0``)."""
    entities: dict[str, str]
    """File-name key -> argument of ``templateflow.api.get``, in the order of snippets."""
    values: dict[str, str]
    """File-name key -> regular expression of the values the client reads whole."""
    integers: frozenset[str]
    """Entities the client compares as integers (``res-01`` is queried as ``resolution=1``)."""

    def query(self, key: str) -> str:
        """The argument of ``templateflow.api.get`` that selects entity ``key``."""
        return self.entities.get(key, key)

    def reads(self, key: str, value: str) -> bool:
        """Whether the client reads ``key-value`` from a file name, whole."""
        pattern = self.values.get(key)
        return pattern is not None and re.fullmatch(pattern, value) is not None

    def value(self, key: str, value: str) -> str | int:
        """The value as the client expects it in a query (``res-01`` -> ``1``)."""
        if key in self.integers and value.isdigit():
            return int(value)
        return value


_ALNUM = '[a-zA-Z0-9]+'
#: Python client 26.0 (TemplateFlow 2.0)
CLIENT = Client(
    name='26.0',
    entities={
        'tpl': 'template',
        'cohort': 'cohort',
        'inv': 'inversion',
        'hemi': 'hemi',
        'space': 'space',
        'atlas': 'atlas',
        'seg': 'segmentation',
        'scale': 'scale',
        'roi': 'roi',
        'res': 'resolution',
        'den': 'density',
        'label': 'label',
        'from': 'from',
        'to': 'to',
        'mode': 'mode',
        'stat': 'stat',
        'desc': 'desc',
    },
    values={
        'tpl': _ALNUM,
        'cohort': '[0-9]+',
        'inv': '[0-9]+',
        'hemi': 'L|R',
        'space': _ALNUM,
        'atlas': _ALNUM,
        'seg': _ALNUM,
        'scale': _ALNUM,
        'roi': _ALNUM,
        'res': '[0-9]+',
        'den': _ALNUM,
        'label': '[a-zA-Z0-9+]+',
        'from': '[a-zA-Z0-9+]+',
        'to': '[a-zA-Z0-9+]+',
        'mode': _ALNUM,
        'stat': _ALNUM,
        'desc': _ALNUM,
    },
    integers=frozenset({'cohort', 'res', 'inv'}),
)
#: Python client 25.x (file names of TemplateFlow 1.x, served by the legacy skeleton)
LEGACY_CLIENT = Client(
    name='25.x',
    entities={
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
    },
    values={
        'tpl': _ALNUM,
        'cohort': '[0-9]+',
        'res': '[0-9]+',
        'den': _ALNUM,
        'atlas': _ALNUM,
        'seg': _ALNUM,
        'scale': '[0-9]+',
        'roi': _ALNUM,
        'label': _ALNUM,
        'desc': _ALNUM,
        'space': _ALNUM,
        'from': '[a-zA-Z0-9+]+',
        'to': '[a-zA-Z0-9+]+',
        'mode': _ALNUM,
        'hemi': 'L|R',
    },
    integers=frozenset({'cohort', 'res'}),
)
#: File-name key -> query argument of ``templateflow.api.get`` (client 26.0)
ENTITIES = CLIENT.entities
#: Entities the client types as integers
INT_ENTITIES = CLIENT.integers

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
    'MP2RAGE',
    'pet',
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


def query_value(key: str, value: str, client: Client = CLIENT) -> str | int:
    """The value as the python client expects it (``res-01`` -> ``1``)."""
    return client.value(key, value)


def density_rank(value: str | None) -> float:
    """Sort key for surface densities such as ``32k`` or ``164k``."""
    if not value:
        return 0.0
    number = value.lower().rstrip('k')
    try:
        return float(number) * (1000 if value.lower().endswith('k') else 1)
    except ValueError:
        return 0.0
