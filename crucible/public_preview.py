"""A public, synthetic document. Never queries accounts or the private API.

Share the actual site's header, About copy, footer and styles. Only explicitly
authored example templates supply research/activity content; member controllers
and account caches are absent from this document.
"""
from functools import lru_cache
from html import escape
from html.parser import HTMLParser


VOID = frozenset('area base br col embed hr img input link meta param source track wbr'.split())


class Element:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def find(self, predicate):
        if predicate(self):
            return self
        for child in self.children:
            if isinstance(child, Element) and (found := child.find(predicate)) is not None:
                return found
        return None

    def remove(self, predicate):
        self.children = [child for child in self.children if not isinstance(child, Element) or not predicate(child)]
        for child in self.children:
            if isinstance(child, Element):
                child.remove(predicate)

    def render(self):
        attrs = ''.join(' ' + key + ('' if value is None else '="' + escape(value, quote=True) + '"')
                        for key, value in self.attrs.items())
        body = ''.join(child.render() if isinstance(child, Element) else escape(child) for child in self.children)
        return '<' + self.tag + attrs + '>' + ('' if self.tag in VOID else body + '</' + self.tag + '>')


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.root = Element('document')
        self.stack = [self.root]
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        node = Element(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Element(tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _inert(node):
    if node.tag in {'script', 'iframe', 'object', 'embed', 'form'}:
        raise RuntimeError('Unexpected executable content in shared public preview fragment.')
    for key in tuple(node.attrs):
        if key.startswith('on'):
            raise RuntimeError('Inline handlers cannot enter the public preview.')
    if node.tag == 'a':
        for name in ('href', 'target', 'download'):
            node.attrs.pop(name, None)
        node.attrs.update({'aria-disabled': 'true', 'tabindex': '-1'})
    if node.tag in {'button', 'input', 'select', 'textarea'}:
        node.attrs['disabled'] = None
    for child in node.children:
        if isinstance(child, Element):
            _inert(child)


@lru_cache(maxsize=2)
def document(index, template):
    parsed = Document(index).root
    by_id = lambda identifier: parsed.find(lambda n: n.attrs.get('id') == identifier)
    by_class = lambda value: parsed.find(lambda n: value in (n.attrs.get('class') or '').split())
    header, about, footer, definitions = (by_class('site-header'), by_id('about-workspace'),
                                        by_class('site-footer'), by_class('brand-filter-definitions'))
    if any(node is None for node in (header, about, footer, definitions)):
        raise RuntimeError('Public preview cannot locate the shared site shell.')
    header.remove(lambda n: n.attrs.get('id') in {'account-menu', 'auth-button', 'how-it-works', 'nav-research'})
    nav = by_class('primary-nav')
    nav.attrs.pop('hidden', None)
    nav.attrs.pop('inert', None)
    by_id('nav-people').attrs.pop('hidden', None)
    for identifier, route in {'nav-challenge': 'challenge', 'nav-bounties': 'bounties',
                             'nav-notebook': 'notebook', 'nav-about': 'about',
                             'nav-people': 'people', 'nav-menu-people': 'people'}.items():
        by_id(identifier).attrs['data-preview-route'] = route
    about.attrs.pop('hidden', None)
    about.attrs.pop('tabindex', None)
    _inert(about)
    for marker, node in (('header', header), ('about', about), ('footer', footer), ('brand', definitions)):
        token = '<!-- shared-' + marker + ' -->'
        if template.count(token) != 1:
            raise RuntimeError('Public preview must have one ' + marker + ' fragment.')
        template = template.replace(token, node.render())
    return template
