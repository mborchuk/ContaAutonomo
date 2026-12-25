"""A small local site that does what the app's pages do, for the tests of the
desktop windows (test_desktop_window.py, test_desktop_qt.py)."""
import http.server
import threading

import pytest

PDF = (b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
       b'2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n'
       b'3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n'
       b'trailer<</Root 1 0 R>>\n%%EOF\n')
HOME = b'''<!DOCTYPE html><meta charset="utf-8"><title>Home</title><body>
<a id="next" href="/next">next</a>
<a id="file" href="/file">file</a>
<a id="preview" target="_blank" href="/preview">preview</a>
<a id="outside" href="https://example.com/a">outside</a>
<a id="outside-tab" target="_blank" href="https://example.com/b">outside</a>
<a id="local-file" href="file:///etc/hosts">file</a>
<form id="report" method="post" action="/file" target="_blank"></form>
<form id="upload" method="post" action="/upload" enctype="multipart/form-data">
<input type="file" id="pick" name="f"></form>'''


class Site(http.server.BaseHTTPRequestHandler):
    uploaded = []

    def _send(self, body, kind='text/html', **headers):
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        for name, value in headers.items():
            self.send_header(name.replace('_', '-'), value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        # Like the app: files need the login cookie, also when they are saved.
        if self.path in ('/file', '/preview') and 'session=in' not in self.headers.get('Cookie', ''):
            self._send(b'<!DOCTYPE html><title>Log in</title>')
        elif self.path == '/file':
            self._send(PDF, 'application/pdf',
                       Content_Disposition='attachment; filename="report.pdf"')
        elif self.path == '/preview':
            self._send(PDF, 'application/pdf', Content_Disposition='inline')
        elif self.path == '/next':
            self._send(b'<!DOCTYPE html><title>Next</title>next')
        else:
            self._send(HOME, Set_Cookie='session=in; HttpOnly; Path=/; SameSite=Lax')

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        if self.path == '/upload':
            self.uploaded.append(body)
            self._send(b'<!DOCTYPE html><title>Uploaded</title>')
        else:
            self.do_GET()

    def log_message(self, *_args):
        pass


@pytest.fixture(scope='module')
def site():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()
