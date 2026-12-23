"""
What the desktop window does with an address or a response: show it, hand it
to the user's browser, or save it. Plain Python, so tests/test_desktop_pages.py
runs on any OS; window.py applies the answers.
"""
from urllib.parse import urlsplit

# Schemes macOS may open for a link that leaves the app. Anything else
# (file:, a custom scheme) is not followed.
OUTSIDE_SCHEMES = ('http', 'https', 'mailto', 'tel')
DEFAULT_PORTS = {'http': 80, 'https': 443}


def _origin(url):
    try:
        parts = urlsplit(url or '')
        return parts.scheme, parts.hostname, parts.port or DEFAULT_PORTS.get(parts.scheme)
    except ValueError:                    # e.g. a port that is not a number
        return None


def where(url, app_url):
    """'app' (show it in the window), 'outside' (the user's browser or mail
    program) or 'block'."""
    origin = _origin(url)
    if origin is None:
        return 'block'
    if origin == _origin(app_url) or url == 'about:blank':
        return 'app'
    # A blob: address is made by a page of its own origin.
    if origin[0] == 'blob':
        return 'app' if _origin(url[len('blob:'):]) == _origin(app_url) else 'block'
    return 'outside' if origin[0] in OUTSIDE_SCHEMES else 'block'


def is_attachment(disposition):
    """True when a Content-Disposition header asks to save the response."""
    return (disposition or '').split(';', 1)[0].strip().lower() == 'attachment'


def file_name(suggested):
    """A name for the save panel: never a path, never hidden or empty."""
    name = (suggested or '').replace('\\', '/').rsplit('/', 1)[-1].lstrip('.').strip()
    return name or 'download'
