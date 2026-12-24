"""The desktop window (desktop/window.py) with a real WKWebView, on a small
local site that does what the app's pages do. Needs macOS and its packages
(desktop/requirements-macos.txt); skipped elsewhere."""
import http.server
import json
import sys
import threading
import time

import pytest

if sys.platform != 'darwin':
    pytest.skip('macOS only', allow_module_level=True)
AppKit = pytest.importorskip('AppKit')
WebKit = pytest.importorskip('WebKit')
import Foundation  # noqa: E402
import objc  # noqa: E402

from desktop import macos, window  # noqa: E402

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


def wait(condition, what, timeout=10):
    """Run the event loop until `condition()` is true; return its value."""
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        assert time.monotonic() < deadline, f'timed out: {what}'
        Foundation.NSRunLoop.currentRunLoop().runUntilDate_(
            Foundation.NSDate.dateWithTimeIntervalSinceNow_(0.02))


@pytest.fixture(scope='module')
def site():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()


class Picked:
    """A file panel after the user chose `path`. A real panel that was never
    shown answers with ~/Documents/Untitled, so it must not be used here."""

    def __init__(self, path):
        self.path = path

    def URL(self):
        return Foundation.NSURL.fileURLWithPath_(str(self.path))

    def URLs(self):
        return [self.URL()]


class WindowsUnderTest(window.Windows):
    """The macOS file panels are answered by the test, cookies are not kept,
    and the print panel is not shown; everything else is the real thing."""

    @objc.python_method
    def _configuration(self):
        config = window.Windows._configuration(self)
        config.setWebsiteDataStore_(WebKit.WKWebsiteDataStore.nonPersistentDataStore())
        return config

    @objc.python_method
    def _run_panel(self, panel, _view, done):
        self.driver.answer_panel(panel, done)

    @objc.python_method
    def _key_window(self):
        return self.main        # the test program is not the active one

    @objc.python_method
    def _print(self, view):
        self.driver.printed.append(view)


class Driver:
    """The window plus what a user would do."""

    def __init__(self, url, folder, monkeypatch):
        self.url, self.folder = url, folder
        self.outside, self.printed, self.save, self.pick = [], [], True, None
        monkeypatch.setattr(window, 'open_outside', self.outside.append)
        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        self.windows = WindowsUnderTest.alloc().initWithURL_(url + '/')
        self.windows.driver = self
        self.windows.show()
        self.loaded('Home')

    def answer_panel(self, panel, done):
        if isinstance(panel, AppKit.NSOpenPanel):
            done(self.pick and Picked(self.pick))
            return
        self.offered = panel.nameFieldStringValue()
        done(Picked(self.folder / self.offered) if self.save else None)

    @property
    def view(self):
        return self.windows.main.contentView()

    def loaded(self, title):
        wait(lambda: self.view.title() == title and not self.view.isLoading(), f'page {title}')

    def js(self, code, view=None):
        out = []
        (view or self.view).evaluateJavaScript_completionHandler_(
            f'JSON.stringify((function () {{ {code} }})() ?? null)',
            lambda value, error: out.append((value, error)))
        value, error = wait(lambda: out, code)[0]
        assert error is None, error
        return json.loads(value)

    def click(self, element):
        self.js(f'document.getElementById("{element}").click()')

    def sheet(self, answer=None):
        """The question on the main window; `answer` presses that button."""
        sheet = wait(self.windows.main.attachedSheet, 'a question')
        texts, buttons = [], {}
        stack = [sheet.contentView()]
        while stack:
            view = stack.pop()
            stack.extend(view.subviews())
            if isinstance(view, AppKit.NSButton):
                buttons[view.title()] = view
            elif isinstance(view, AppKit.NSTextField):
                texts.append(view.stringValue())
        if answer:
            buttons[answer].performClick_(None)
            wait(lambda: self.windows.main.attachedSheet() is None, 'the question to close')
        return ' '.join(texts)

    def close(self):
        for win in [*self.windows.others, self.windows.main]:
            if win is self.windows.main:
                win.contentView().removeObserver_forKeyPath_(self.windows, 'title')
            win.close()


@pytest.fixture
def driver(site, tmp_path, monkeypatch):
    d = Driver(site, tmp_path, monkeypatch)
    yield d
    d.close()


def test_pages_open_in_the_window_and_back_returns(driver):
    driver.click('next')
    driver.loaded('Next')
    wait(lambda: driver.windows.main.title() == 'Next', 'the window title')
    assert driver.view.canGoBack()
    driver.view.goBack()
    driver.loaded('Home')
    assert not driver.windows.others and not driver.outside


def test_closing_hides_the_window_and_keeps_the_page(driver):
    driver.js('window.typed = "kept"')
    driver.windows.main.performClose_(None)
    assert not driver.windows.main.isVisible()
    driver.windows.show()
    assert driver.windows.main.isVisible()
    assert driver.js('return window.typed') == 'kept'


def test_links_to_other_sites_leave_the_window(driver):
    driver.click('outside')
    driver.click('outside-tab')
    wait(lambda: len(driver.outside) == 2, 'both links')
    assert driver.outside == ['https://example.com/a', 'https://example.com/b']
    driver.js('location.href = "file:///etc/hosts"')
    driver.click('next')
    driver.loaded('Next')
    assert not driver.windows.others and len(driver.outside) == 2


def test_a_download_is_saved(driver):
    (driver.folder / 'report.pdf').write_text('older')      # the user said "Replace"
    driver.click('file')
    wait(lambda: (driver.folder / 'report.pdf').read_bytes() == PDF, 'the saved file')
    wait(lambda: not driver.windows.saving, 'the download to be done')
    assert driver.offered == 'report.pdf'
    assert driver.view.title() == 'Home'


def test_a_cancelled_download_leaves_nothing(driver):
    driver.save = False
    driver.click('file')
    wait(lambda: hasattr(driver, 'offered'), 'the save panel')
    driver.click('next')
    driver.loaded('Next')
    assert list(driver.folder.iterdir()) == []
    assert not driver.windows.saving and driver.windows.main.attachedSheet() is None


def test_a_report_in_a_new_tab_is_saved_without_an_empty_window(driver):
    driver.js('document.getElementById("report").submit()')
    wait(lambda: (driver.folder / 'report.pdf').exists(), 'the saved report')
    wait(lambda: not driver.windows.others, 'the unused window to go')


def test_a_preview_opens_a_second_window_with_save_a_copy(driver):
    driver.click('preview')
    other = wait(lambda: driver.windows.others and driver.windows.others[0].isVisible()
                 and driver.windows.others[0], 'the preview window')
    view = other.contentView()
    wait(lambda: not view.isLoading(), 'the preview')
    assert view.URL().absoluteString() in driver.windows.files
    driver.windows._key_window = lambda: other
    driver.windows.saveCopy_(None)
    wait(lambda: [f.read_bytes() for f in driver.folder.iterdir()] == [PDF], 'the saved copy')
    wait(lambda: not driver.windows.asked_by, 'the download to be done')
    assert driver.windows.others == [other]
    other.performClose_(None)
    assert not driver.windows.others
    assert driver.windows.main.isVisible()


@pytest.mark.parametrize('button, answer', [('OK', True), ('Cancel', False)])
def test_confirm(driver, button, answer):
    driver.js('setTimeout(() => { window.answer = confirm("Delete it?") }, 0)')
    assert 'Delete it?' in driver.sheet(button)
    assert driver.js('return window.answer') is answer


def test_alert(driver):
    driver.js('setTimeout(() => { alert("Passwords do not match!"); window.after = 1 }, 0)')
    assert 'Passwords do not match!' in driver.sheet('OK')
    assert driver.js('return window.after') == 1


def test_leaving_with_unsaved_changes_asks(driver):
    driver.js('window.addEventListener("beforeunload", e => { e.preventDefault(); '
              'e.returnValue = "" })')
    driver.click('next')
    assert 'not saved' in driver.sheet('Stay')
    assert driver.view.title() == 'Home'
    driver.click('next')
    driver.sheet('Leave')
    driver.loaded('Next')


def test_upload(driver):
    receipt = driver.folder / 'recibo ñ.pdf'
    receipt.write_bytes(PDF)
    driver.pick = receipt
    Site.uploaded.clear()
    driver.click('pick')
    wait(lambda: driver.js('return document.getElementById("pick").files.length') == 1,
         'the chosen file')
    driver.js('document.getElementById("upload").submit()')
    driver.loaded('Uploaded')
    assert 'filename="recibo ñ.pdf"'.encode() in Site.uploaded[0] and PDF in Site.uploaded[0]


def test_print_button_asks_the_app_to_print(driver):
    driver.js('window.print()')
    wait(lambda: driver.printed, 'the print request')
    assert driver.printed == [driver.view]


def test_a_printed_page_is_not_empty(driver):
    path = driver.folder / 'page.pdf'
    info = AppKit.NSPrintInfo.sharedPrintInfo().copy()
    info.setJobDisposition_(AppKit.NSPrintSaveJob)
    info.dictionary()[AppKit.NSPrintJobSavingURL] = Foundation.NSURL.fileURLWithPath_(str(path))
    operation = driver.windows._print_operation(driver.view, info)
    assert operation.jobTitle() == 'Home'
    operation.setShowsPrintPanel_(False)
    operation.setShowsProgressPanel_(False)
    operation.runOperationModalForWindow_delegate_didRunSelector_contextInfo_(
        driver.windows.main, None, None, None)
    wait(lambda: path.exists() and path.stat().st_size > 1000, 'the printed PDF')


def test_copy_button_works(driver):
    # The pages use navigator.clipboard, which exists on secure addresses only.
    assert driver.js('return isSecureContext && !!navigator.clipboard')


def test_menus_act_on_the_window(driver):
    delegate = macos.AppDelegate.alloc().initWithURL_folder_openAtStart_onQuit_(
        driver.url, str(driver.folder), False, lambda: None)
    delegate.windows = driver.windows
    menubar = macos._main_menu(delegate)
    items = {}
    for holder in menubar.itemArray():
        for item in holder.submenu().itemArray():
            items[item.title()] = item
    keys = [i.keyEquivalent() for i in items.values() if i.keyEquivalent()]
    assert len(keys) == len(set(keys))
    for title, item in items.items():
        if item.target() is not None:
            assert item.target().respondsToSelector_(item.action()), title
    windows = driver.windows
    assert windows.validateMenuItem_(items['Reload Page'])
    assert not windows.validateMenuItem_(items['Back'])
    assert not windows.validateMenuItem_(items['Save a Copy…'])
    windows.zoomIn_(items['Zoom In'])
    assert driver.view.pageZoom() > 1
    windows.zoomReset_(items['Actual Size'])
    assert driver.view.pageZoom() == 1
