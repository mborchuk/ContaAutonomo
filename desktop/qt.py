"""
The app's own window on Windows and Linux: its pages in Qt WebEngine (the
engine of Chrome, shipped with the program), so no browser is involved.

Qt already does most of what a browser adds around a page: choosing files to
upload, showing PDFs, "unsaved changes" questions. This file adds the rest:
windows for links that open a new tab, saving downloads, printing, a menu,
and links to other sites (the user's own browser). desktop/pages.py decides
which is which.

Closing the last window quits: unlike macOS, there is no Dock to bring it back.
"""
import logging
import os
import signal
import sys

from PySide6.QtCore import QEvent, QSettings, QSize, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWebEngineCore import (QWebEngineDownloadRequest, QWebEnginePage,
                                     QWebEngineProfile, QWebEngineSettings)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from desktop import pages

logger = logging.getLogger('desktop')

TITLE = 'ContaAutónomo'
SIZE = (1280, 860)
MIN_SIZE = (720, 480)
ZOOM_STEP, ZOOM_MIN, ZOOM_MAX = 1.1, 0.5, 3.0
POLL_MS = 500                 # signals and a second launch are noticed this often
MAX_RELOADS = 3               # after the web engine stopped by itself


def open_outside(url):
    QDesktopServices.openUrl(QUrl(url))


def _address(url):
    return url.toString(QUrl.ComponentFormattingOption.FullyEncoded)


class Page(QWebEnginePage):
    """A page that stays on the app; what it asks is shown under the app's name."""

    def __init__(self, windows, parent):
        super().__init__(windows.profile, parent)
        self.windows = windows

    def acceptNavigationRequest(self, url, _kind, is_main_frame):
        # Frames show what the page put there (also Qt's own PDF viewer).
        return not is_main_frame or self.windows.follow(_address(url))

    def javaScriptAlert(self, _origin, message):
        self.windows.tell(self.parent(), message)

    def javaScriptConfirm(self, _origin, message):
        """confirm(), and the "unsaved changes" question."""
        return self.windows.ask(self.parent(), message)


class Window(QMainWindow):

    def __init__(self, windows):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.windows = windows
        self.may_close = False
        self.reloads = 0
        self.printer = None             # kept while a print job runs
        self.view = QWebEngineView(self)
        self.page = Page(windows, self.view)
        self.view.setPage(self.page)
        self.setCentralWidget(self.view)
        self.setWindowTitle(TITLE)
        self.setMinimumSize(*MIN_SIZE)
        self._menu()
        self.page.titleChanged.connect(lambda title: self.setWindowTitle(title or TITLE))
        self.page.newWindowRequested.connect(windows.open_from_page)
        self.page.printRequested.connect(self.print_page)
        self.page.windowCloseRequested.connect(self._close_now)
        self.page.loadFinished.connect(self._loaded)
        self.page.renderProcessTerminated.connect(self._engine_stopped)

    def _menu(self):
        bar = self.menuBar()
        bar.setNativeMenuBar(False)
        action = QWebEnginePage.WebAction

        def page_action(menu, name, text, *keys):
            """An action of the page itself: Qt greys it out when it cannot act."""
            item = self.page.action(name)
            item.setText(text)
            item.setIcon(QIcon())
            item.setShortcuts([QKeySequence(k) for k in keys])
            menu.addAction(item)

        file = bar.addMenu('&File')
        file.addAction('&Print…', QKeySequence('Ctrl+P'), self.print_page)
        file.addSeparator()
        file.addAction('Open in &Browser', QKeySequence('Ctrl+O'),
                       lambda: open_outside(self.windows.url))
        file.addAction('Show &Data Folder', self.windows.show_data_folder)
        file.addSeparator()
        file.addAction('&Close Window', QKeySequence('Ctrl+W'), self.close)
        file.addAction('&Quit', QKeySequence('Ctrl+Q'), self.windows.close_all)
        view = bar.addMenu('&View')
        page_action(view, action.Back, '&Back', 'Alt+Left')
        page_action(view, action.Forward, '&Forward', 'Alt+Right')
        page_action(view, action.Reload, '&Reload Page', 'F5', 'Ctrl+R')
        view.addSeparator()
        view.addAction('&Actual Size', QKeySequence('Ctrl+0'), lambda: self._zoom(0))
        zoom_in = view.addAction('Zoom &In', lambda: self._zoom(ZOOM_STEP))
        zoom_in.setShortcuts([QKeySequence('Ctrl++'), QKeySequence('Ctrl+=')])
        view.addAction('Zoom &Out', QKeySequence('Ctrl+-'), lambda: self._zoom(1 / ZOOM_STEP))

    def _zoom(self, step):
        factor = self.view.zoomFactor() * step if step else 1.0
        self.view.setZoomFactor(min(max(factor, ZOOM_MIN), ZOOM_MAX))

    def print_page(self):
        if self.printer is not None:
            return                      # one job at a time
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName(self.page.title() or TITLE)
        if not self.windows.choose_printer(self, printer):
            return
        self.printer = printer
        self.view.printFinished.connect(self._printed, Qt.ConnectionType.SingleShotConnection)
        self.view.print(printer)

    def _printed(self, ok):
        self.printer = None
        if not ok:
            logger.error('Printing failed')
            self.windows.tell(self, 'The page was not printed.')

    def _loaded(self, ok):
        if ok:
            self.reloads = 0
            self.windows.page_loaded()

    def _engine_stopped(self, status, code):
        logger.warning('The web engine stopped (%s, %s)', status.name, code)
        if status == QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            return
        if self.reloads < MAX_RELOADS:
            self.reloads += 1
            QTimer.singleShot(0, self.view.reload)
        else:
            self.may_close = True       # it cannot answer "unsaved changes?" either

    def closeEvent(self, event):
        """The page is asked first: it may have unsaved changes."""
        if self.may_close or not self.isVisible():
            self.windows.closed(self)
            event.accept()
        else:
            event.ignore()
            self.page.triggerAction(QWebEnginePage.WebAction.RequestClose)

    def _close_now(self):
        self.may_close = True
        self.close()


class Windows:
    """The program's windows (all alike) and what they share."""

    def __init__(self, url, folder):
        self.url, self.folder = url, folder
        self.open = []                  # kept here: nothing else holds a window
        self.loaded = False
        self.save_in = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DownloadLocation)
        self.profile = self._profile()
        self.profile.downloadRequested.connect(self._download)
        os.makedirs(os.path.join(folder, 'webview'), mode=0o700, exist_ok=True)
        self.settings = QSettings(os.path.join(folder, 'webview', 'window.ini'),
                                  QSettings.Format.IniFormat)

    def _profile(self):
        """The login cookie is kept in the data folder; pages are not."""
        profile = QWebEngineProfile('ContaAutonomo')
        profile.setPersistentStoragePath(os.path.join(self.folder, 'webview'))
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        settings = profile.settings()
        attribute = QWebEngineSettings.WebAttribute
        settings.setAttribute(attribute.PluginsEnabled, True)          # with the next: PDFs
        settings.setAttribute(attribute.PdfViewerEnabled, True)
        settings.setAttribute(attribute.JavascriptCanAccessClipboard, True)   # Copy buttons
        return profile

    # --- Windows --- #

    def show(self):
        """A window in front: one that is open, else a new one."""
        window = next((w for w in self.open if w.isVisible()), None)
        if window is None:
            window = self._make()
            if not window.restoreGeometry(self.settings.value('geometry') or b''):
                window.resize(*SIZE)
            window.view.load(QUrl(self.url))
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()

    def _make(self):
        window = Window(self)
        self.open.append(window)
        return window

    def open_from_page(self, request):
        """target="_blank" and window.open()."""
        address = _address(request.requestedUrl())
        if not self.follow(address or 'about:blank'):
            return
        opener = next((w for w in self.open if w.isActiveWindow()), None)
        window = self._make()
        window.resize(opener.size() if opener else QSize(*SIZE))
        # Shown when its page arrives; a link that turns out to be a download
        # never gets a window.
        window.page.loadFinished.connect(lambda ok: ok and self._reveal(window))
        request.openIn(window.page)

    def _reveal(self, window):
        if window in self.open and not window.isVisible():
            window.show()

    def follow(self, address):
        """True when the window shows this address itself."""
        place = pages.where(address, self.url)
        if place == 'outside':
            open_outside(address)
        elif place == 'block':
            logger.warning('A link to a %s: address was not followed', address.split(':', 1)[0])
        return place == 'app'

    def closed(self, window):
        if window in self.open:
            self.open.remove(window)
            self.settings.setValue('geometry', window.saveGeometry())

    def close_all(self):
        for window in list(self.open):
            window.close()

    def leave(self):
        """Close without asking: the program is being stopped from outside."""
        for window in list(self.open):
            window.may_close = True
            window.close()

    def page_loaded(self):
        if not self.loaded:
            self.loaded = True
            logger.info('The window shows the app')      # the build's check looks for this

    def show_data_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder))

    # --- Questions --- #

    def _box(self, parent, icon, text, buttons):
        return QMessageBox(icon, TITLE, text, buttons, self._asking(parent)).exec()

    def _asking(self, widget):
        """The window a question is attached to; the one in front while its
        own is not shown (a link that turned out to be a download)."""
        window = widget.window() if widget is not None else None
        if window is None or not window.isVisible():
            window = next((w for w in self.open if w.isVisible()), None)
        return window

    def tell(self, parent, text):
        self._box(parent, QMessageBox.Icon.Information, text, QMessageBox.StandardButton.Ok)

    def ask(self, parent, text):
        button = QMessageBox.StandardButton
        return self._box(parent, QMessageBox.Icon.Question, text,
                         button.Ok | button.Cancel) == button.Ok

    def choose_printer(self, parent, printer):
        return QPrintDialog(printer, parent).exec() == QPrintDialog.DialogCode.Accepted

    def choose_path(self, parent, name):
        """Where to save a file; '' when the user cancels."""
        return QFileDialog.getSaveFileName(parent, 'Save', os.path.join(self.save_in, name))[0]

    # --- Downloads --- #

    def _download(self, request):
        page = request.page()
        window = page.parent().window() if page is not None else None
        name = pages.file_name(request.suggestedFileName(), request.mimeType())
        path = self.choose_path(self._asking(window), name)
        if path:
            self.save_in = os.path.dirname(path)
            request.setDownloadDirectory(self.save_in)
            request.setDownloadFileName(os.path.basename(path))
            request.stateChanged.connect(lambda state: self._download_state(request, state))
            request.accept()
        else:
            request.cancel()
        if window is not None and not window.isVisible():
            QTimer.singleShot(0, window.close)       # it was opened only for the download

    def _download_state(self, request, state):
        if state == QWebEngineDownloadRequest.DownloadState.DownloadInterrupted:
            logger.error('A download failed: %s', request.interruptReasonString())
            self.tell(None, f'The file was not saved: {request.interruptReasonString()}')


class BrowserPanel(QWidget):
    """Stands in for the window where the web engine cannot run: the pages
    are in the user's browser, and this small window stops the program."""

    def __init__(self, url):
        super().__init__()
        self.setWindowTitle(TITLE)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f'{TITLE} is running and open in your browser:\n{url}\n\n'
                                'Closing this window stops it.'))
        buttons = QHBoxLayout()
        for text, act in (('Open in Browser', lambda: open_outside(url)), ('Quit', self.close)):
            button = QPushButton(text)
            button.clicked.connect(act)
            buttons.addWidget(button)
        layout.addLayout(buttons)


def _application():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(TITLE)
    app.setDesktopFileName('contaautonomo')       # Linux: the menu entry, for its icon
    import contaautonomo
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(contaautonomo.__file__),
                                         'static', 'icons', 'icon-512.png')))
    return app


def _sandbox_works():
    """Whether this Linux lets the web engine isolate its pages (Chromium's
    sandbox needs a user namespace with rights inside it). Asked in a child
    process, because the answer changes the process that asks."""
    if os.geteuid() == 0:
        return False                              # Chromium refuses to run as root
    pid = os.fork()
    if pid == 0:
        try:
            os.unshare(os.CLONE_NEWUSER)
            os.unshare(os.CLONE_NEWNET)
        except OSError:
            os._exit(1)
        os._exit(0)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0


def check():
    """`--check-window` (Linux): print 'panel' when plain Qt windows work, then
    'window' when the web engine does too. Where they do not, Qt ends the
    process itself, which is why this runs in a process of its own."""
    sandbox = _sandbox_works()              # before Qt starts its threads
    app = _application()
    print('panel', flush=True)
    if not sandbox:
        print('The web engine has no sandbox here', file=sys.stderr)
        return
    view = QWebEngineView()                 # starts the engine and its graphics
    app.processEvents()
    view.deleteLater()
    app.sendPostedEvents(view, QEvent.Type.DeferredDelete)
    print('window', flush=True)


def show_error(message, log_path):
    """A message for a failed start, shown until the user closes it."""
    _application()
    QMessageBox.critical(None, f'{TITLE} could not start', f'{message}\n\nDetails: {log_path}')


def run(url, folder, open_at_start=True, on_quit=lambda: None, show_asked=lambda: False,
        in_browser=False):
    """Run the program until its last window is closed; `on_quit` stops the
    server. `show_asked` tells whether a second launch wants the window."""
    app = _application()
    app.aboutToQuit.connect(on_quit)
    if in_browser:
        panel = BrowserPanel(url)
        show, leave = (lambda: (panel.show(), panel.raise_(), open_outside(url))), panel.close
    else:
        windows = Windows(url, folder)
        show, leave = windows.show, windows.leave

    def stop(*_):
        leave()
        app.quit()

    def poll():
        if show_asked():
            show()

    app.commitDataRequest.connect(leave, Qt.ConnectionType.DirectConnection)   # log out
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: QTimer.singleShot(0, stop))
    # Python runs its signal handlers only between Python code; this is some.
    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(POLL_MS)
    if open_at_start:
        show()
    app.exec()
