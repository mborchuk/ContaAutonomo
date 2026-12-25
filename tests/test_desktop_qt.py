"""The Windows and Linux window (desktop/qt.py) with the real web engine, on
a small local site that does what the app's pages do. Needs Qt
(desktop/requirements-windows.txt or -linux.txt); skipped without it. It also
runs on a Mac with PySide6-WebEngine installed."""
import json
import os
import signal
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')     # no screen needed
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')
pytest.importorskip('PySide6.QtWebEngineWidgets', exc_type=ImportError)
from PySide6.QtCore import QEvent, QEventLoop, QUrl  # noqa: E402
from PySide6.QtPrintSupport import QPrinter  # noqa: E402
from PySide6.QtWebEngineCore import QWebEnginePage  # noqa: E402

from desktop import qt  # noqa: E402
from tests.desktop_site import PDF, Site, site  # noqa: E402, F401  (fixture)

BEFORE_UNLOAD = ('window.addEventListener("beforeunload", '
                 'e => { e.preventDefault(); e.returnValue = "" })')


@pytest.fixture(scope='module')
def app():
    app = qt._application()
    app.setQuitOnLastWindowClosed(False)
    return app


def wait(app, condition, what, timeout=20):
    """Run the event loop until `condition()` is true; return its value."""
    deadline = time.monotonic() + timeout
    while True:
        value = condition()
        if value:
            return value
        assert time.monotonic() < deadline, f'timed out: {what}'
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)


class WindowsUnderTest(qt.Windows):
    """The dialogs are answered by the test; everything else is the real thing."""

    def __init__(self, url, folder, driver):
        super().__init__(url, folder)
        self.driver = driver

    def choose_path(self, _parent, name):
        self.driver.offered = name
        return str(self.driver.saved / name) if self.driver.save else ''

    def choose_printer(self, _parent, printer):
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(self.driver.saved / 'page.pdf'))
        return True

    def _box(self, _parent, _icon, text, buttons):
        self.driver.questions.append(text)
        return self.driver.answer & buttons


class Driver:
    """The window plus what a user would do."""

    def __init__(self, app, url, folder, monkeypatch):
        self.app, self.url, self.saved = app, url, folder / 'saved'
        self.saved.mkdir()
        self.outside, self.questions, self.save, self.offered = [], [], True, None
        self.answer = qt.QMessageBox.StandardButton.Ok
        monkeypatch.setattr(qt, 'open_outside', self.outside.append)
        self.windows = WindowsUnderTest(url + '/', str(folder / 'data'), self)
        self.windows.show()
        self.window = self.windows.open[0]
        self.loaded('Home')

    @property
    def page(self):
        return self.window.page

    def wait(self, condition, what):
        return wait(self.app, condition, what)

    def loaded(self, title):
        self.wait(lambda: self.page.title() == title and not self.page.isLoading(),
                  f'page {title}')

    def js(self, code):
        out = []
        self.page.runJavaScript(f'JSON.stringify((function () {{ {code} }})() ?? null)',
                                out.append)
        return json.loads(self.wait(lambda: out, code)[0])

    def user_js(self, code):
        """As if the user clicked: the page may then open windows and ask
        "unsaved changes?"."""
        self.js(code)

    def click(self, element):
        self.user_js(f'document.getElementById("{element}").click()')

    def close(self):
        windows = list(self.windows.open)
        self.windows.leave()
        for window in windows:
            self.app.sendPostedEvents(window, QEvent.Type.DeferredDelete)
        self.windows.profile.deleteLater()


@pytest.fixture
def driver(app, site, tmp_path, monkeypatch):  # noqa: F811  (fixture)
    d = Driver(app, site, tmp_path, monkeypatch)
    yield d
    d.close()


def test_pages_open_in_the_window_and_back_returns(driver):
    _touch(driver)          # Chromium's Back skips pages the user never touched
    driver.click('next')
    driver.loaded('Next')
    assert driver.window.windowTitle() == 'Next'
    driver.page.triggerAction(QWebEnginePage.WebAction.Back)
    driver.loaded('Home')
    assert driver.windows.open == [driver.window] and not driver.outside


def test_links_to_other_sites_leave_the_window(driver):
    driver.click('outside')
    driver.wait(lambda: driver.outside, 'the first link')
    driver.click('outside-tab')
    driver.wait(lambda: len(driver.outside) == 2, 'both links')
    assert driver.outside == ['https://example.com/a', 'https://example.com/b']
    driver.js('location.href = "file:///etc/hosts"')
    driver.click('next')
    driver.loaded('Next')
    assert driver.windows.open == [driver.window] and len(driver.outside) == 2


def test_a_file_dropped_on_the_window_is_not_opened(driver):
    assert not driver.page.acceptNavigationRequest(
        QUrl('file:///etc/hosts'), QWebEnginePage.NavigationType.NavigationTypeOther, True)


def test_a_download_is_saved(driver):
    (driver.saved / 'report.pdf').write_text('older')       # the user said "Replace"
    driver.click('file')
    # Not opened while it is replaced: Windows would refuse the replacement.
    driver.wait(lambda: (driver.saved / 'report.pdf').stat().st_size == len(PDF), 'the saved file')
    assert (driver.saved / 'report.pdf').read_bytes() == PDF
    assert driver.offered == 'report.pdf'
    assert driver.page.title() == 'Home' and not driver.questions


def test_a_cancelled_download_leaves_nothing(driver):
    driver.save = False
    driver.click('file')
    driver.wait(lambda: driver.offered, 'the save dialog')
    driver.click('next')
    driver.loaded('Next')
    assert list(driver.saved.iterdir()) == [] and not driver.questions


def test_a_report_in_a_new_tab_is_saved_without_an_empty_window(driver):
    shown = []
    reveal = driver.windows._reveal
    driver.windows._reveal = lambda w: (shown.append(w), reveal(w))
    driver.user_js('document.getElementById("report").submit()')
    driver.wait(lambda: (driver.saved / 'report.pdf').exists(), 'the saved report')
    driver.wait(lambda: driver.windows.open == [driver.window], 'the unused window to go')
    driver.wait(lambda: (driver.saved / 'report.pdf').read_bytes() == PDF, 'the whole report')
    assert not shown


def test_a_preview_opens_a_second_window(driver):
    driver.click('preview')
    other = driver.wait(lambda: next((w for w in driver.windows.open
                                      if w is not driver.window and w.isVisible()), None),
                        'the preview window')
    assert other.page.url().path() == '/preview'
    found = []
    other.page.runJavaScript('document.querySelector("embed")?.type', found.append)
    assert driver.wait(lambda: found, 'the page')[0] == 'application/pdf'     # Qt's PDF viewer
    # Its Save button: the name gets the ending the address does not have.
    other.page.download(other.page.url())
    driver.wait(lambda: (driver.saved / 'preview.pdf').exists(), 'the saved copy')
    other.close()
    driver.wait(lambda: driver.windows.open == [driver.window], 'the preview to close')
    assert driver.window.isVisible()


@pytest.mark.parametrize('button, answer', [('Ok', True), ('Cancel', False)])
def test_confirm(driver, button, answer):
    driver.answer = getattr(qt.QMessageBox.StandardButton, button)
    assert driver.js('return confirm("Delete it?")') is answer
    assert driver.questions == ['Delete it?']


def test_alert(driver):
    driver.js('alert("Passwords do not match!")')
    assert driver.questions == ['Passwords do not match!']


def _touch(driver):
    """Chromium asks "unsaved changes?" only after the user did something."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    target = driver.window.view.focusProxy() or driver.window.view

    def clicked():               # a click before the first paint goes nowhere
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=QPoint(400, 400))
        return driver.js('return navigator.userActivation.hasBeenActive')
    driver.wait(clicked, 'a click')


def test_leaving_with_unsaved_changes_asks(driver):
    driver.js(BEFORE_UNLOAD)
    _touch(driver)
    driver.answer = qt.QMessageBox.StandardButton.Cancel
    driver.click('next')
    driver.wait(lambda: driver.questions, 'the question')
    assert driver.page.title() == 'Home'
    driver.answer = qt.QMessageBox.StandardButton.Ok
    driver.click('next')
    driver.loaded('Next')


def test_closing_with_unsaved_changes_asks(driver):
    driver.js(BEFORE_UNLOAD)
    _touch(driver)
    driver.answer = qt.QMessageBox.StandardButton.Cancel
    driver.window.close()
    driver.wait(lambda: driver.questions, 'the question')
    driver.js('return 1')            # the page has the answer
    assert driver.window.isVisible() and driver.windows.open == [driver.window]
    driver.answer = qt.QMessageBox.StandardButton.Ok
    driver.window.close()
    driver.wait(lambda: not driver.windows.open, 'the window to close')


def test_a_second_launch_shows_the_open_window(driver):
    driver.window.showMinimized()
    driver.windows.show()
    assert driver.windows.open == [driver.window] and not driver.window.isMinimized()


def test_the_window_size_is_kept(driver):
    driver.window.resize(780, 600)
    driver.window.close()
    driver.wait(lambda: not driver.windows.open, 'the window to close')
    driver.windows.show()
    assert driver.windows.open[0].size().toTuple() == (780, 600)


def test_upload(driver, monkeypatch):
    receipt = driver.saved / 'recibo ñ.pdf'
    receipt.write_bytes(PDF)
    monkeypatch.setattr(qt.Page, 'chooseFiles', lambda *_: [str(receipt)], raising=False)
    Site.uploaded.clear()
    _touch(driver)
    driver.click('pick')
    driver.wait(lambda: driver.js('return document.getElementById("pick").files.length') == 1,
                'the chosen file')
    driver.js('document.getElementById("upload").submit()')
    driver.loaded('Uploaded')
    assert 'filename="recibo ñ.pdf"'.encode() in Site.uploaded[0] and PDF in Site.uploaded[0]


def test_print_button_prints_the_page(driver):
    driver.js('window.print()')
    path = driver.saved / 'page.pdf'
    driver.wait(lambda: path.exists() and driver.window.printer is None, 'the printed page')
    assert path.stat().st_size > 1000 and not driver.questions


def test_copy_button_works(driver):
    _touch(driver)
    driver.js('navigator.clipboard.writeText("130").then(() => { window.copied = true })')
    driver.wait(lambda: driver.js('return !!window.copied'), 'the copy')
    assert driver.app.clipboard().text() == '130'


def test_menu(driver):
    items = {a.text(): a for menu in driver.window.menuBar().actions()
             for a in menu.menu().actions() if a.text()}
    keys = [k.toString() for a in items.values() for k in a.shortcuts()]
    assert len(keys) == len(set(keys))
    assert items['&Reload Page'].isEnabled() and not items['&Back'].isEnabled()
    items['Zoom &In'].trigger()
    assert driver.window.view.zoomFactor() > 1
    items['&Actual Size'].trigger()
    assert driver.window.view.zoomFactor() == 1
    items['Open in &Browser'].trigger()
    assert driver.outside == [driver.windows.url]


def test_the_page_is_loaded_again_when_the_engine_stops(driver):
    driver.js('window.typed = 1')
    os.kill(
        driver.page.renderProcessPid(), signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)
    driver.wait(lambda: driver.window.reloads == 1, 'the engine to be noticed')
    driver.wait(lambda: driver.window.reloads == 0, 'the page again')
    driver.loaded('Home')
    assert driver.js('return window.typed ?? 0') == 0


def test_the_login_is_kept_in_the_data_folder(driver):
    assert driver.windows.profile.persistentStoragePath().startswith(driver.windows.folder)
    assert not driver.windows.profile.isOffTheRecord()


def test_browser_panel_stops_the_program(app, monkeypatch):
    opened = []
    monkeypatch.setattr(qt, 'open_outside', opened.append)
    panel = qt.BrowserPanel('http://127.0.0.1:1')
    panel.show()
    open_button, quit_button = panel.findChildren(qt.QPushButton)
    open_button.click()
    assert opened == ['http://127.0.0.1:1'] and panel.isVisible()
    quit_button.click()
    assert not panel.isVisible()
