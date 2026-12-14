"""The Markdown documents of the Archive (READMEs, atlas pages) as sanitised HTML.

Documents of templates under review are untrusted: raw HTML is escaped (never passed
through), links keep only the http, https and mailto schemes or resolve to a page or file of
the Archive, and images are dropped (their alt text stays).

TemplateFlow URIs name files as BIDS URIs do (``tfmanager.uris``): ``tf::<path>`` a file of
the Archive by its path from the Archive's root, ``tf:<label>:<path>`` a file of
``tpl-<label>``. They become links where they stand: in code spans, in running text and as
link targets. Relative links resolve from the document's own folder.
"""

from __future__ import annotations

import html
import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from xml.etree import ElementTree as etree

import markdown as md_lib
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor
from markdown.treeprocessors import Treeprocessor
from markupsafe import Markup

#: A TemplateFlow URI in running text (as ``tfmanager.uris.URI``): the path ends at white
#: space, a quote, a backtick or a bracket; punctuation that ends a sentence is not part of it
URI = re.compile(r'(?<![0-9A-Za-z])tf:(?P<label>[0-9A-Za-z+]*):(?P<path>[^\s`\'"<>()\[\]]*)')
TRAILING = '.,;:!?'
SCHEMES = ('http', 'https', 'mailto')
HEADINGS = ('h1', 'h2', 'h3', 'h4', 'h5', 'h6')

#: Where a file of the Archive (its path from the Archive's root, without a fragment) is
#: shown: a URL, or None when the site has nothing to show for it
Resolver = Callable[[str], str | None]


@dataclass(frozen=True)
class Rendered:
    title: str | None
    """Text of the leading h1 (dropped from ``html``), if the document opens with one."""
    html: Markup


def uri_path(uri: str) -> str | None:
    """The path from the Archive's root that a TemplateFlow URI names, or None if malformed.

    >>> uri_path('tf::docs/atlases/HOCPAL.md')
    'docs/atlases/HOCPAL.md'
    >>> uri_path('tf:fsLR:README.md')
    'tpl-fsLR/README.md'
    >>> uri_path('tf::/docs/x.md') is None, uri_path('tf::docs/../x.md') is None
    (True, True)
    """
    match = URI.fullmatch(uri)
    if not match:
        return None
    label, path = match.group('label'), match.group('path')
    if (
        not path
        or path.startswith('/')
        or '\\' in path
        or '//' in path
        or path.endswith('/')
        or '..' in path.split('/')
    ):
        return None
    return f'tpl-{label}/{path}' if label else path


def relative_path(base: str, target: str) -> str | None:
    """The Archive path of ``target``, a relative link in the document at ``base``.

    >>> relative_path('tpl-WHS/README.md', 'docs/atlases/Osen2019.md')
    'tpl-WHS/docs/atlases/Osen2019.md'
    >>> relative_path('tpl-NMT31Sym/docs/atlases/D99.md', 'CHARM.md')
    'tpl-NMT31Sym/docs/atlases/CHARM.md'
    >>> relative_path('tpl-WHS/README.md', '../../etc/passwd') is None
    True
    """
    if not target or target.startswith('/') or '\\' in target:
        return None
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(base), target))
    if joined in ('.', '..') or joined.startswith('../'):
        return None
    return joined


class _Links(Treeprocessor):
    """Resolve or drop links, drop images, link TemplateFlow URIs in code spans, and move
    headings under the heading of the section that shows the document."""

    def __init__(
        self, md, base: str, resolve: Resolver, level: int, drop_title: bool, made: set[int]
    ):
        super().__init__(md)
        self.made = made
        self.base = base
        self.resolve = resolve
        self.level = level
        self.drop_title = drop_title
        self.title: str | None = None

    def link(self, href: str) -> str | None:
        href = href.strip()
        if href.startswith('#'):
            return None  # headings carry no ids: an anchor would point nowhere
        scheme = urlsplit(href).scheme.lower()
        if scheme in SCHEMES:
            return href
        if scheme == 'tf':
            path = uri_path(href.split('#', 1)[0])
        elif scheme or href.startswith('//'):
            return None  # javascript:, data:, file:, protocol-relative...
        else:
            path = relative_path(self.base, href.split('#', 1)[0].split('?', 1)[0])
        return self.resolve(path) if path else None

    def run(self, root: etree.Element) -> None:
        children = list(root)
        if self.drop_title and children and children[0].tag == 'h1':
            self.title = ''.join(children[0].itertext()).strip() or None
            root.remove(children[0])
        parents = {child: parent for parent in root.iter() for child in parent}
        levels = [int(e.tag[1]) for e in root.iter() if e.tag in HEADINGS]
        shift = self.level - min(levels) if levels else 0
        for node in list(root.iter()):
            if node.tag in HEADINGS:
                node.tag = f'h{min(6, int(node.tag[1]) + shift)}'
            elif node.tag == 'a' and id(node) not in self.made:
                href = self.link(node.get('href', ''))
                title = node.get('title')
                node.attrib.clear()
                if href is None:
                    node.tag = 'span'
                    continue
                node.set('href', href)
                if title:
                    node.set('title', title)
                if urlsplit(href).scheme in SCHEMES:
                    node.set('rel', 'noopener')
            elif node.tag == 'img':
                alt = node.get('alt') or ''
                node.attrib.clear()
                node.tag = 'span'
                node.text = alt
            elif node.tag == 'code' and parents.get(node) is not None:
                parent = parents[node]
                if parent.tag in ('pre', 'a'):
                    continue
                text = html.unescape(node.text or '')
                path = uri_path(text.strip())
                href = self.resolve(path) if path else None
                if href is None:
                    continue
                link = etree.Element('a', {'href': href})
                index = list(parent).index(node)
                parent.remove(node)
                link.append(node)
                link.tail, node.tail = node.tail, None
                parent.insert(index, link)


class _UriPattern(InlineProcessor):
    """TemplateFlow URIs in running text become links (code spans: see ``_Links``)."""

    def __init__(self, resolve: Resolver, made: set[int]):
        super().__init__(URI.pattern)
        self.resolve = resolve
        self.made = made

    def handleMatch(self, m, data):
        text = m.group(0).rstrip(TRAILING)
        path = uri_path(text)
        href = self.resolve(path) if path else None
        end = m.start(0) + len(text)
        if href is None:
            return None, None, None
        link = etree.Element('a', {'href': href})
        link.text = text
        self.made.add(id(link))  # already resolved: _Links leaves it alone
        return link, m.start(0), end


class _Archive(Extension):
    def __init__(self, base: str, resolve: Resolver, level: int, drop_title: bool):
        super().__init__()
        self.base, self.resolve, self.level, self.drop_title = base, resolve, level, drop_title
        self.links: _Links | None = None

    def extendMarkdown(self, md):
        # Raw HTML is escaped: no HTML blocks, no inline HTML
        md.preprocessors.deregister('html_block')
        md.inlinePatterns.deregister('html')
        # After the autolinks (<https://...>), before emphasis (paths hold underscores)
        made: set[int] = set()
        md.inlinePatterns.register(_UriPattern(self.resolve, made), 'tf_uri', 115)
        self.links = _Links(md, self.base, self.resolve, self.level, self.drop_title, made)
        # After 'inline' (20), which builds the links and code spans
        md.treeprocessors.register(self.links, 'tf_links', 15)


def render(
    text: str,
    base: str,
    resolve: Resolver,
    level: int = 2,
    drop_title: bool = True,
) -> Rendered:
    """Sanitised HTML of the Markdown ``text``, the document at ``base`` (its path from the
    Archive's root). ``resolve`` gives the URL of a file of the Archive. The shallowest
    heading becomes ``h<level>`` after the leading h1 (the document's title) is dropped."""
    archive = _Archive(base, resolve, level, drop_title)
    converter = md_lib.Markdown(
        extensions=['tables', 'fenced_code', 'sane_lists', archive], output_format='html'
    )
    body = converter.convert(text)
    title = archive.links.title if archive.links else None
    # Safe: raw HTML was escaped, and links and images filtered, while parsing
    return Rendered(title=title, html=Markup(body))  # noqa: S704
