"""Share actual site markup without loading member controllers or credentials.

Current listing metadata comes from the separate, explicitly public projection.
All record/action controls are preview notices, never member navigation.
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


def _preview_controls(node):
    if node.tag in {'script', 'iframe', 'object', 'embed', 'form'}:
        raise RuntimeError('Unexpected executable content in shared public preview fragment.')
    for key in tuple(node.attrs):
        if key.startswith('on'):
            raise RuntimeError('Inline handlers cannot enter the public preview.')
    if node.tag == 'a':
        for name in ('href', 'target', 'download'):
            node.attrs.pop(name, None)
        node.attrs.update({'href': '#preview-only', 'data-preview-action': ''})
    if node.tag in {'button', 'input', 'select', 'textarea'}:
        node.attrs.pop('disabled', None)
        node.attrs['data-preview-action'] = ''
    if node.tag in {'input', 'textarea'}:
        node.attrs['readonly'] = None
    for child in node.children:
        if isinstance(child, Element):
            _preview_controls(child)


@lru_cache(maxsize=2)
def document(index, template):
    parsed = Document(index).root
    by_id = lambda identifier: parsed.find(lambda n: n.attrs.get('id') == identifier)
    by_class = lambda value: parsed.find(lambda n: value in (n.attrs.get('class') or '').split())
    header, about, footer, definitions, home, schemes, people = (by_class('site-header'), by_id('about-workspace'),
        by_class('site-footer'), by_class('brand-filter-definitions'), by_id('home-workspace'),
        by_id('catalogue-workspace'), by_id('people-workspace'))
    if any(node is None for node in (header, about, footer, definitions, home, schemes, people)):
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
    by_class('brand').attrs['data-preview-route'] = 'home'
    for parent, cls in ((by_class('header-inner'), 'preview-entry-controls'),
                        (by_id('primary-nav-panel'), 'preview-mobile-entry')):
        controls = Element('div', [('class', cls)])
        for title, href in (('Join', '/?entry=join#home'), ('Sign in', '/?entry=signin#home'), ('Leave preview', '/#home')):
            link = Element('a', [('class', 'button button-small ' + ('button-primary' if title == 'Join' else 'button-quiet')),
                                ('href', href), ('data-preview-exit', '')])
            link.children.append(title); controls.children.append(link)
        if cls == 'preview-entry-controls':
            parent.children.insert(parent.children.index(by_class('header-tools')), controls)
        else:
            parent.children.append(controls)
    for node in (about, home, schemes, people):
        node.attrs.pop('hidden', None)
        node.attrs.pop('tabindex', None)
        _preview_controls(node)
    people.remove(lambda n: n.attrs.get('id') == 'more-people')
    by_id('refresh-people').attrs['data-preview-refresh'] = 'people'
    by_id('people-content').attrs['aria-busy'] = 'true'
    home.find(lambda n: n.attrs.get('id') == 'home-bounty-invitation').attrs.pop('hidden', None)
    home.attrs['data-arrival'] = 'settled'
    _preview_controls(footer)
    for marker, node in (('header', header), ('about', about), ('footer', footer), ('brand', definitions),
                         ('home', home), ('schemes', schemes), ('people', people)):
        token = '<!-- shared-' + marker + ' -->'
        if template.count(token) != 1:
            raise RuntimeError('Public preview must have one ' + marker + ' fragment.')
        template = template.replace(token, node.render())
    return template
