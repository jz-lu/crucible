"""Separate public UI caching from protected bundled-asset compression.

The HTML shell always revalidates. Its content-addressed asset URLs let the
browser reuse identical code across visits without serving old code on deploy.
No notebook data, map, API, or user-owned files enter the public inventory. Two
fixed CSS aliases style the read-only public preview. Its dynamic listing
projection is separate and no-store. A separate
fixed protected inventory compresses bundled map/notebook files only; admission
still runs for every request and responses remain no-store.
"""
from dataclasses import dataclass
from functools import cached_property, lru_cache
import base64
import gzip
import hashlib
import mimetypes
from pathlib import Path
import re

from starlette.requests import Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from . import public_preview


# Keep the minimal canvas independently hash-authorized. The trusted main
# stylesheet receives its own snapshot-bound hash below; user CSS stays blocked.
FIRST_PAINT_STYLE = (
    'html{--paper:#ebede6;--text:#283c30;background:var(--paper);color-scheme:light}'
    'html[data-theme=dark]{--paper:#171a18;--text:#ccd4cc;color-scheme:dark}'
    'body{margin:0;background:var(--paper);color:var(--text);'
    "font:14px/1.6 'IBM Plex Sans',Arial,sans-serif;"
    '-webkit-font-smoothing:antialiased}[hidden]{display:none!important}'
)
_style_hash = base64.b64encode(hashlib.sha256(FIRST_PAINT_STYLE.encode()).digest()).decode()
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'sha256-" + _style_hash
    + "'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
).encode('ascii')


PUBLIC_FILES = (
    '/styles.css', '/app.js', '/bootstrap.js', '/math.js', '/assumptions.js', '/orientation.js', '/registration.js',
    '/preview.js', '/preview.css',
    '/proposal-retractions.js', '/proposal-implementation.js', '/resource-metrics.js', '/graph-points.js', '/assets/crucible-logo.png',
    '/assets/crucible-icon-light.svg', '/assets/crucible-icon-dark.svg', '/assets/crucible-mark.svg',
    '/assets/people/andrew-huang.jpg', '/assets/people/christine-li.jpg',
    '/assets/people/jonathan-lu.jpg', '/assets/people/alex-poremba.jpg',
    '/assets/people/yihui-quek.jpg', '/assets/people/akshar-ramkumar.jpg',
    '/vendor/resi/cardo-normal-400-latin.woff2',
    '/vendor/resi/cardo-normal-700-latin.woff2', '/vendor/resi/plex-sans-normal-100-700-latin.woff2',
)

PREVIEW_STYLES = {'/preview/notebook.css': 'notebook/notebook.css',
                  '/preview/bounties.css': 'notebook/bounties.css'}

# These two faces determine the persistent page heading and navigation geometry.
# Their bytes already belong to the fixed public inventory. Embedding them in
# the trusted stylesheet removes a network race when a pending frame becomes
# its live controller; optional remote fonts can differ across those DOM trees.
CRITICAL_FONTS = frozenset({
    '/vendor/resi/cardo-normal-700-latin.woff2',
    '/vendor/resi/plex-sans-normal-100-700-latin.woff2',
})


def embed_critical_fonts(css, assets):
    embedded = set()

    def face(match):
        value = match.group(0)
        for url in CRITICAL_FONTS:
            source = "url('" + url + "')"
            if source not in value:
                continue
            encoded = base64.b64encode(assets[url].body).decode('ascii')
            value = value.replace(source, "url('data:font/woff2;base64," + encoded + "')")
            # There is no network wait for an embedded face. Let the browser
            # decode it before showing text rather than freezing a fallback.
            value, count = re.subn(r'font-display:\s*[^;]+;', 'font-display: block;', value)
            if not count:
                value = value[:-1] + 'font-display: block;}'
            embedded.add(url)
        return value

    return re.sub(r'@font-face\s*\{[^}]*\}', face, css), embedded

PROTECTED_FILES = {
    '/map/' + name: media for name, media in {
        'index.html': 'text/html', 'notes.html': 'text/html',
        'styles.css': 'text/css', 'notes.css': 'text/css',
        'app.js': 'text/javascript', 'map-views.js': 'text/javascript',
        'notes.js': 'text/javascript', 'note-ui.js': 'text/javascript',
        'catalogue.js': 'text/javascript', 'notes-data.js': 'text/javascript',
        'catalogue.json': 'application/json', 'notes.json': 'application/json',
        'PIPELINE.txt': 'text/plain', 'NOTE-FORMAT.txt': 'text/plain',
    }.items()
} | {
    '/notebook/' + name: media for name, media in {
        'seed.js': 'text/javascript', 'store.js': 'text/javascript',
        'notebook.js': 'text/javascript', 'notebook.css': 'text/css',
        'statement-workflow.js': 'text/javascript',
        'bounties.js': 'text/javascript', 'bounties-api.js': 'text/javascript', 'bounties.css': 'text/css',
        'request-types.json': 'application/json',
    }.items()
}

# Minimal Linux images do not always have a system MIME database. The browser
# must receive the same declared types for our fixed UI inventory on every host.
UI_MEDIA_TYPES = {
    '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml', '.jpg': 'image/jpeg',
    '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf',
}


@lru_cache(maxsize=256)
def _read(path, modified, size, inode):
    # The stat fields invalidate local-development edits; deployed files are
    # immutable. A different source root cannot borrow another root's cache.
    return Path(path).read_bytes()


def read(path):
    stat = path.stat()
    return _read(str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino)


@lru_cache(maxsize=32)
def _gzip(body):
    # Production snapshots retain these bytes; this small cache also avoids
    # recompressing unchanged public files on every development request.
    return gzip.compress(body, compresslevel=4, mtime=0)


def _encoding(header, *, gzip_available):
    """Choose a public representation; identity is the implicit fallback.

    Explicit identity preferences compete with gzip. An explicit exclusion
    overrides '*'; conflicting duplicates and malformed weights fail closed
    for that coding. See RFC 9110 section 12.5.3.
    """
    qualities = {}
    for item in header.split(','):
        parts = [part.strip() for part in item.split(';')]
        coding = parts[0].lower()
        if coding not in {'gzip', 'identity', '*'}:
            continue
        quality = 1.0
        if len(parts) > 1:
            name, _, value = parts[1].partition('=')
            valid = (len(parts) == 2 and name.strip().lower() == 'q'
                     and re.fullmatch(r'(?:0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)', value.strip()))
            quality = float(value.strip()) if valid else 0.0
        qualities[coding] = min(quality, qualities.get(coding, 1.0))
    compressed = qualities.get('gzip', qualities.get('*', 0.0))
    identity = qualities.get('identity', 0.0 if qualities.get('*') == 0 else 1.0)
    if (gzip_available and compressed > 0
            and ('identity' not in qualities or compressed >= identity)):
        return 'gzip'
    return 'identity' if identity > 0 else None


@dataclass(frozen=True)
class Asset:
    body: bytes
    media_type: str
    content_security_policy: bytes = CONTENT_SECURITY_POLICY

    @cached_property
    def version(self):
        return self.etag[1:25]

    @cached_property
    def etag(self):
        return '"' + hashlib.sha256(self.body).hexdigest() + '"'

    @cached_property
    def gzip_body(self):
        if self.media_type in {'text/html', 'text/css', 'text/javascript'}:
            return _gzip(self.body)
        return None

    @cached_property
    def gzip_etag(self):
        return '"' + hashlib.sha256(self.gzip_body).hexdigest() + '-gzip"'


class PublicAssets:
    def __init__(self, web_root, *, frozen=False):
        self.root = Path(web_root).resolve()
        self.frozen = frozen
        self._snapshot = self.snapshot() if frozen else None

    def snapshot(self):
        paths = {url: self.root / url.lstrip('/') for url in PUBLIC_FILES}
        paths.update({url: self.root / source for url, source in PREVIEW_STYLES.items()})
        vendor = self.root / 'vendor' / 'katex'
        for path in vendor.rglob('*'):
            if path.is_file() and path.resolve().is_relative_to(vendor.resolve()):
                paths['/' + path.relative_to(self.root).as_posix()] = path
        assets = {}
        for url, path in paths.items():
            if not path.resolve().is_relative_to(self.root):
                raise RuntimeError('Public UI asset escaped its fixed directory.')
            media = UI_MEDIA_TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0]
            assets[url] = Asset(read(path), media or 'application/octet-stream')
        css_url = '/vendor/katex/katex.min.css'
        if css_url in assets:
            def font_url(match):
                relative = match.group(1)
                font = assets.get('/vendor/katex/' + relative)
                return 'url(' + relative + '?v=' + font.version + ')' if font else match.group(0)
            css = re.sub(r'url\((fonts/[^\s)]+)\)', font_url, assets[css_url].body.decode())
            assets[css_url] = Asset(css.encode(), 'text/css')
        main_css, embedded_fonts = embed_critical_fonts(assets['/styles.css'].body.decode('utf-8'), assets)
        for url, asset in assets.items():
            if url.startswith('/vendor/resi/') and url.endswith('.woff2'):
                main_css = main_css.replace("url('" + url + "')", "url('" + url + '?v=' + asset.version + "')")
        assets['/styles.css'] = Asset(main_css.encode(), 'text/css')
        index = self.root / 'index.html'
        if not index.resolve().is_relative_to(self.root):
            raise RuntimeError('Public HTML shell escaped its fixed directory.')
        index_html = read(index).decode()
        if index_html.count('<link rel="stylesheet" href="/styles.css">') != 1:
            raise RuntimeError('Public HTML must contain one main stylesheet link.')
        if index_html.count('<script src="/bootstrap.js" async></script>') != 1:
            raise RuntimeError('Public HTML must contain one bootstrap script tag.')
        preview_path = self.root / 'preview.html'
        if not preview_path.resolve().is_relative_to(self.root):
            raise RuntimeError('Public preview escaped its fixed directory.')
        preview_html = public_preview.document(index_html, read(preview_path).decode())
        main_link = '<link rel="stylesheet" href="/styles.css">'
        main_css = assets['/styles.css'].body.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        # Match HTML's line-ending normalization before hashing. LF sources
        # stay byte-exact; reject NUL and any enclosing-element terminator.
        if '\0' in main_css or re.search(r'</style', main_css, re.IGNORECASE):
            raise RuntimeError('Main stylesheet cannot be embedded byte-exactly.')
        bootstrap_tag = '<script src="/bootstrap.js" async></script>'
        bootstrap = assets['/bootstrap.js'].body.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        # Script data has additional HTML escape modes. Reject their sentinels
        # rather than rewriting JavaScript or hashing bytes the parser changes.
        if '\0' in bootstrap or re.search(r'</?script|<!--', bootstrap, re.IGNORECASE):
            raise RuntimeError('Bootstrap script cannot be embedded byte-exactly.')
        main_hash = base64.b64encode(hashlib.sha256(main_css.encode()).digest())
        policy = CONTENT_SECURITY_POLICY.replace(b'; img-src', b" 'sha256-" + main_hash + b"'; img-src", 1)
        bootstrap_hash = base64.b64encode(hashlib.sha256(bootstrap.encode()).digest())
        policy = policy.replace(b"script-src 'self';", b"script-src 'self' 'sha256-" + bootstrap_hash + b"';", 1)
        documents = {}
        for route, html in (('/', index_html), ('/preview', preview_html)):
            if html.count(main_link) != 1 or html.count(bootstrap_tag) != 1:
                raise RuntimeError('Public HTML must contain one main stylesheet and bootstrap tag.')
            html = html.replace('<!-- critical-canvas -->', '<style>' + FIRST_PAINT_STYLE + '</style>')
            for url in embedded_fonts:
                html = html.replace('<link rel="preload" href="' + url
                                    + '" as="font" type="font/woff2" crossorigin>', '')
            for url, asset in assets.items():
                html = html.replace('"' + url + '"', '"' + url + '?v=' + asset.version + '"')
            # Embed after rewriting so the CSP hashes cover exactly these bytes.
            versioned_link = main_link.replace('/styles.css', '/styles.css?v=' + assets['/styles.css'].version)
            html = html.replace(versioned_link, '<style data-main-style>' + main_css + '</style>')
            versioned_bootstrap = bootstrap_tag.replace('/bootstrap.js', '/bootstrap.js?v=' + assets['/bootstrap.js'].version)
            html = html.replace(versioned_bootstrap, '<script data-bootstrap>' + bootstrap + '</script>')
            documents[route] = Asset(html.encode(), 'text/html', content_security_policy=policy)
        assets.update(documents)
        for asset in assets.values():
            # Compress after CSS/font URLs and the HTML shell are finalized.
            # Requests only select an existing representation.
            if asset.gzip_body is not None:
                _ = asset.gzip_etag
        return assets

    def response(self, request, path=None):
        request.scope.pop('_crucible_public_asset', None)
        path = path or request.url.path
        asset = (self._snapshot if self.frozen else self.snapshot()).get(path)
        if asset is None:
            return Response(status_code=404, headers={'Cache-Control': 'no-store'})
        # The response boundary uses this exact snapshot, including on HEAD
        # and 304. Recomputing policy later could race a development CSS edit.
        request.scope['_crucible_public_asset'] = asset
        encoding = _encoding(','.join(request.headers.getlist('accept-encoding')),
                             gzip_available=asset.gzip_body is not None)
        if encoding is None:
            return Response(status_code=406, headers={
                'Cache-Control': 'no-store', 'Vary': 'Accept-Encoding',
            })
        body = asset.gzip_body if encoding == 'gzip' else asset.body
        etag = asset.gzip_etag if encoding == 'gzip' else asset.etag
        versioned = path not in {'/', '/preview'} and request.query_params.getlist('v') == [asset.version]
        # Only exact content-versioned entries from the fixed, account-neutral
        # public inventory may be shared. HTML and unmatched versions revalidate;
        # protected assets and API/error responses never use this policy.
        cache_control = 'public, max-age=31536000, immutable' if versioned else 'private, no-cache'
        if path in {'/', '/preview'}:
            # Preserve the snapshot's ETag through HTML-rewriting proxies. A
            # return visit must revalidate, but need not download the shell and
            # embedded fonts again. Private/API responses keep their own policy.
            cache_control += ', no-transform'
        headers = {
            'Cache-Control': cache_control,
            'ETag': etag,
            # The bytes are public, but Authorization requests are rejected by
            # the request boundary. A cached anonymous 200 must not mask that
            # response. Keep the same key dimensions on GET, HEAD and 304.
            'Vary': 'Accept-Encoding, Authorization',
        }
        if encoding == 'gzip':
            headers['Content-Encoding'] = 'gzip'
        validators = [part.strip().removeprefix('W/') for part in request.headers.get('if-none-match', '').split(',')]
        if '*' in validators or etag in validators:
            return Response(status_code=304, headers=headers)
        # Range remains unsupported: these routes return a complete 200, never
        # identity byte offsets against a compressed representation.
        headers['Content-Length'] = str(len(body))
        return Response(body if request.method != 'HEAD' else b'',
                        media_type=asset.media_type, headers=headers)


class PublicMathFiles(StaticFiles):
    """Keep the existing classified mount and fixed inventory containment."""
    def __init__(self, assets):
        super().__init__(directory=assets.root / 'vendor' / 'katex', follow_symlink=False)
        self.assets = assets

    async def get_response(self, path, scope):
        if scope['method'] not in {'GET', 'HEAD'}:
            return Response(status_code=405)
        return self.assets.response(Request(scope), '/vendor/katex/' + path)


class ProtectedAssets:
    """Compress fixed, shared source bytes; never cache rights or account data.

    These routes remain outside is_public_ui and behind the normal member
    admission. No ETag/304 storage is introduced: a new request always checks
    access and receives the selected complete representation with no-store.
    """
    def __init__(self, web_root):
        self.root = Path(web_root).resolve()

    def response(self, request):
        path = request.url.path
        media = PROTECTED_FILES.get(path)
        headers = {'Cache-Control': 'no-store', 'Vary': 'Accept-Encoding'}
        if media is None:
            return Response(status_code=404, headers=headers)
        if request.method not in {'GET', 'HEAD'}:
            return Response(status_code=405, headers=headers)
        source = (self.root / path.lstrip('/')).resolve()
        directory = self.root / path.split('/')[1]
        if not source.is_relative_to(directory):
            return Response(status_code=404, headers=headers)
        try:
            body = read(source)
        except OSError:
            return Response(status_code=404, headers=headers)
        encoding = _encoding(','.join(request.headers.getlist('accept-encoding')),
                             gzip_available=len(body) >= 1024)
        if encoding is None:
            return Response(status_code=406, headers=headers)
        if encoding == 'gzip':
            body = _gzip(body)
            headers['Content-Encoding'] = 'gzip'
        headers['Content-Length'] = str(len(body))
        return Response(body if request.method == 'GET' else b'',
                        media_type=media, headers=headers)


def is_public_ui(path):
    return path in {'/', '/preview'} or path in PUBLIC_FILES or path in PREVIEW_STYLES or path.startswith('/vendor/katex/')
