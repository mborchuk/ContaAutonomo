"""
The app's own window on macOS: its pages in a WKWebView (the engine of
Safari, part of macOS), so no browser is involved.

A bare web view leaves out what a browser adds around a page. This file adds
what the app's pages use: choosing files to upload, saving downloads,
alert/confirm and "unsaved changes" questions, window.print(), links that open
a new tab (a second window here), and links to other sites (the user's own
browser). desktop/pages.py decides which is which.
"""
import logging
import os
import shutil
import tempfile

import AppKit
import Foundation
import objc
import WebKit

from desktop import pages

logger = logging.getLogger('desktop')

TITLE = 'ContaAutónomo'
SIZE = (1280, 860)
MIN_SIZE = (720, 480)
ZOOM_STEP, ZOOM_MIN, ZOOM_MAX = 1.1, 0.5, 3.0
BACK, FORWARD = 'back', 'forward'          # toolbar items

# WKWebView ignores window.print(); the page asks this app to print instead.
PRINT_SCRIPT = ('window.print = function () '
                '{ window.webkit.messageHandlers.print.postMessage(null); };')
# Not failures: the user or the page cancelled, or the response became a download.
_CANCELLED = {(Foundation.NSURLErrorDomain, Foundation.NSURLErrorCancelled),
              ('WebKitErrorDomain', 102)}

# The "unsaved changes" question has no public delegate method. WebKit calls
# this one when it exists; without it (or if a macOS drops it) the page is
# simply left without asking.
_BEFORE_UNLOAD = b'_webView:runBeforeUnloadConfirmPanelWithMessage:initiatedByFrame:completionHandler:'
objc.registerMetaDataForSelector(b'NSObject', _BEFORE_UNLOAD, {
    'retval': {'type': b'v'},
    'arguments': {
        2: {'type': b'@'}, 3: {'type': b'@'}, 4: {'type': b'@'},
        5: {'type': b'@?', 'callable': {'retval': {'type': b'v'}, 'arguments': {
            0: {'type': b'^v'}, 1: {'type': objc._C_NSBOOL}}}},
    },
})


def open_outside(url):
    AppKit.NSWorkspace.sharedWorkspace().openURL_(Foundation.NSURL.URLWithString_(url))


def _address(request_or_view):
    url = request_or_view.URL()
    return url.absoluteString() if url is not None else ''


class Windows(AppKit.NSObject):
    """The main window and those opened from it (PDF previews, "open in a new
    tab" links), and the delegate of them all.

    WebKit finds the delegate methods by name. The protocols are not declared:
    with them PyObjC 13.1 loses the signature of the completion handlers.
    An exception in a delegate method ends the program, so they stay small."""

    def initWithURL_(self, url):
        self = objc.super(Windows, self).init()
        if self is None:
            return None
        self.url = url
        self.main = None
        self.loaded = False
        self.others = []                # kept here: nothing else holds a window
        self.files = set()              # addresses shown that are not HTML pages
        self.asked_by = {}              # WKDownload -> the web view it came from
        self.saving = {}                # WKDownload -> (temporary file, final path)
        return self

    # --- Windows --- #

    def show(self):
        """The main window, in front; made the first time. Closing it only
        hides it, so the page (and what was typed) is still there."""
        if self.main is None:
            self.main = self._make(self._configuration())
            if not self.main.setFrameUsingName_('main'):
                self.main.center()
            self.main.setFrameAutosaveName_('main')
            self._load(self.main.contentView(), self.url)
        self.main.makeKeyAndOrderFront_(None)
        AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    @objc.python_method
    def _configuration(self):
        config = WebKit.WKWebViewConfiguration.alloc().init()
        script = WebKit.WKUserScript.alloc().initWithSource_injectionTime_forMainFrameOnly_(
            PRINT_SCRIPT, WebKit.WKUserScriptInjectionTimeAtDocumentStart, True)
        config.userContentController().addUserScript_(script)
        config.userContentController().addScriptMessageHandler_name_(self, 'print')
        return config

    @objc.python_method
    def _make(self, config):
        style = (AppKit.NSWindowStyleMaskTitled | AppKit.NSWindowStyleMaskClosable
                 | AppKit.NSWindowStyleMaskMiniaturizable | AppKit.NSWindowStyleMaskResizable)
        window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            ((0, 0), SIZE), style, AppKit.NSBackingStoreBuffered, False)
        window.setReleasedWhenClosed_(False)
        window.setTitle_(TITLE)
        window.setContentMinSize_(MIN_SIZE)
        window.setTabbingMode_(AppKit.NSWindowTabbingModeDisallowed)
        view = WebKit.WKWebView.alloc().initWithFrame_configuration_(((0, 0), SIZE), config)
        view.setAllowsBackForwardNavigationGestures_(True)
        view.setNavigationDelegate_(self)
        view.setUIDelegate_(self)
        view.addObserver_forKeyPath_options_context_(self, 'title', 0, None)
        window.setContentView_(view)
        window.setInitialFirstResponder_(view)
        window.setDelegate_(self)
        toolbar = AppKit.NSToolbar.alloc().initWithIdentifier_('pages')
        toolbar.setDelegate_(self)
        toolbar.setDisplayMode_(AppKit.NSToolbarDisplayModeIconOnly)
        toolbar.setAllowsUserCustomization_(False)
        window.setToolbar_(toolbar)
        window.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnifiedCompact)
        return window

    @objc.python_method
    def _load(self, view, url):
        view.loadRequest_(Foundation.NSURLRequest.requestWithURL_(
            Foundation.NSURL.URLWithString_(url)))

    @objc.python_method
    def _view(self, item=None):
        """The web view a menu or toolbar item acts on."""
        ours = [w for w in (self.main, *self.others) if w is not None]
        if isinstance(item, AppKit.NSToolbarItem):
            window = next((w for w in ours if w.toolbar() == item.toolbar()), None)
        else:
            window = self._key_window()
        return window.contentView() if window in ours else None

    @objc.python_method
    def _key_window(self):
        return AppKit.NSApplication.sharedApplication().keyWindow()

    @objc.python_method
    def _asking(self, view):
        """The window a question about `view` is attached to: its own, or the
        main one while its own is not shown yet (a link that turned out to be
        a download)."""
        window = view.window() if view is not None else None
        if window is None or not (window.isVisible() or window.isMiniaturized()):
            self.show()
            window = self.main
        return window

    @objc.python_method
    def _drop(self, window):
        if window in self.others:
            window.close()

    def windowShouldClose_(self, window):
        if window == self.main:
            window.orderOut_(None)
            return False
        return True

    def windowWillClose_(self, notification):
        window = notification.object()
        if window in self.others:
            window.contentView().removeObserver_forKeyPath_(self, 'title')
            self.others.remove(window)

    # --- Toolbar and menu actions --- #

    def toolbarDefaultItemIdentifiers_(self, _toolbar):
        return [BACK, FORWARD]

    def toolbarAllowedItemIdentifiers_(self, _toolbar):
        return [BACK, FORWARD]

    def toolbar_itemForItemIdentifier_willBeInsertedIntoToolbar_(self, _toolbar, name, _insert):
        label, symbol, action = {
            BACK: ('Back', 'chevron.left', 'goBack:'),
            FORWARD: ('Forward', 'chevron.right', 'goForward:')}[name]
        item = AppKit.NSToolbarItem.alloc().initWithItemIdentifier_(name)
        item.setLabel_(label)
        item.setToolTip_(label)
        item.setImage_(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(
            symbol, label))
        item.setBordered_(True)
        item.setNavigational_(True)
        item.setTarget_(self)
        item.setAction_(action)
        return item

    @objc.python_method
    def _enabled(self, item):
        view = self._view(item)
        if view is None:
            return False
        action = item.action()
        if action == 'goBack:':
            return view.canGoBack()
        if action == 'goForward:':
            return view.canGoForward()
        if action == 'saveCopy:':
            return _address(view) in self.files
        return True

    def validateToolbarItem_(self, item):
        return self._enabled(item)

    def validateMenuItem_(self, item):
        return self._enabled(item)

    def goBack_(self, sender):
        self._view(sender).goBack()

    def goForward_(self, sender):
        self._view(sender).goForward()

    def reloadPage_(self, sender):
        self._view(sender).reload()

    def zoomIn_(self, sender):
        view = self._view(sender)
        view.setPageZoom_(min(view.pageZoom() * ZOOM_STEP, ZOOM_MAX))

    def zoomOut_(self, sender):
        view = self._view(sender)
        view.setPageZoom_(max(view.pageZoom() / ZOOM_STEP, ZOOM_MIN))

    def zoomReset_(self, sender):
        self._view(sender).setPageZoom_(1.0)

    def printPage_(self, sender):
        self._print(self._view(sender))

    def saveCopy_(self, sender):
        """Save the PDF or image the window shows."""
        view = self._view(sender)
        view.startDownloadUsingRequest_completionHandler_(
            Foundation.NSURLRequest.requestWithURL_(view.URL()),
            lambda download: self._follow(download, view))

    # --- Printing --- #

    def userContentController_didReceiveScriptMessage_(self, _controller, message):
        if message.name() == 'print':
            self._print(message.webView())

    @objc.python_method
    def _print_operation(self, view, info):
        operation = view.printOperationWithPrintInfo_(info)
        # Without a size the printed pages are empty.
        operation.view().setFrame_(view.bounds())
        operation.setJobTitle_(view.title() or TITLE)      # the name of a saved PDF
        return operation

    @objc.python_method
    def _print(self, view):
        info = AppKit.NSPrintInfo.sharedPrintInfo().copy()
        self._print_operation(view, info) \
            .runOperationModalForWindow_delegate_didRunSelector_contextInfo_(
                self._asking(view), None, None, None)

    # --- Where a link goes --- #

    def webView_decidePolicyForNavigationAction_decisionHandler_(self, _view, action, decide):
        url = _address(action.request())
        if action.shouldPerformDownload():
            decide(WebKit.WKNavigationActionPolicyDownload)
            return
        target = action.targetFrame()
        if target is None or not target.isMainFrame():
            # A new window is decided below; frames show what the page put there.
            decide(WebKit.WKNavigationActionPolicyAllow)
            return
        place = pages.where(url, self.url)
        if place == 'outside':
            open_outside(url)
        elif place == 'block':
            logger.warning('A link to a %s: address was not followed', url.split(':', 1)[0])
        decide(WebKit.WKNavigationActionPolicyAllow if place == 'app'
               else WebKit.WKNavigationActionPolicyCancel)

    def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(
            self, view, config, action, _features):
        """target="_blank" and window.open()."""
        url = _address(action.request())
        place = pages.where(url or 'about:blank', self.url)
        if place == 'outside':
            open_outside(url)
        if place != 'app':
            return None
        window = self._make(config)
        opener = view.window()
        if opener is not None:
            window.setFrame_display_(opener.frame(), False)
            window.cascadeTopLeftFromPoint_(window.cascadeTopLeftFromPoint_((0, 0)))
        self.others.append(window)
        return window.contentView()      # shown when its page arrives (didCommit)

    def webViewDidClose_(self, view):
        if view.window() != self.main:
            self._drop(view.window())

    def webView_decidePolicyForNavigationResponse_decisionHandler_(self, _view, answer, decide):
        response = answer.response()
        disposition = (response.valueForHTTPHeaderField_('Content-Disposition')
                       if isinstance(response, Foundation.NSHTTPURLResponse) else None)
        if pages.is_attachment(disposition) or not answer.canShowMIMEType():
            decide(WebKit.WKNavigationResponsePolicyDownload)
            return
        if answer.isForMainFrame():
            address = response.URL().absoluteString()
            if response.MIMEType() in ('text/html', 'application/xhtml+xml'):
                self.files.discard(address)
            else:
                self.files.add(address)
        decide(WebKit.WKNavigationResponsePolicyAllow)

    # --- Loading --- #

    def webView_didCommitNavigation_(self, view, _navigation):
        window = view.window()
        if window in self.others and not window.isVisible():
            window.makeKeyAndOrderFront_(None)

    def observeValueForKeyPath_ofObject_change_context_(self, _key, view, _change, _context):
        if view.window() is not None:
            view.window().setTitle_(view.title() or TITLE)

    def webView_didFinishNavigation_(self, _view, _navigation):
        if not self.loaded:
            self.loaded = True
            logger.info('The window shows the app')      # the build's check looks for this

    def webView_didFailProvisionalNavigation_withError_(self, view, _navigation, error):
        if (error.domain(), error.code()) in _CANCELLED:
            return
        logger.error('A page did not load: %s', error.localizedDescription())
        self._tell(view, 'The page did not load', error.localizedDescription())

    def webViewWebContentProcessDidTerminate_(self, view):
        logger.warning('The web view stopped; loading the page again')
        view.reload()

    # --- Questions from the page --- #

    @objc.python_method
    def _alert(self, title, text='', buttons=('OK',)):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_(title)
        alert.setInformativeText_(text)
        for button in buttons:
            alert.addButtonWithTitle_(button)
        return alert

    @objc.python_method
    def _tell(self, view, title, text='', done=lambda: None):
        self._alert(title, text).beginSheetModalForWindow_completionHandler_(
            self._asking(view), lambda _answer: done())

    @objc.python_method
    def _ask(self, view, title, text, buttons, done):
        self._alert(title, text, buttons).beginSheetModalForWindow_completionHandler_(
            self._asking(view),
            lambda answer: done(answer == AppKit.NSAlertFirstButtonReturn))

    def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_completionHandler_(
            self, view, message, _frame, done):
        self._tell(view, TITLE, message, done)

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_completionHandler_(
            self, view, message, _frame, done):
        self._ask(view, TITLE, message, ('OK', 'Cancel'), done)

    def _webView_runBeforeUnloadConfirmPanelWithMessage_initiatedByFrame_completionHandler_(
            self, view, _message, _frame, done):
        self._ask(view, 'Leave this page?', 'Changes you made are not saved.',
                  ('Leave', 'Stay'), done)

    # --- Uploads --- #

    def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(
            self, view, parameters, _frame, done):
        panel = AppKit.NSOpenPanel.openPanel()
        panel.setAllowsMultipleSelection_(parameters.allowsMultipleSelection())
        panel.setCanChooseDirectories_(parameters.allowsDirectories())
        self._run_panel(panel, view, lambda chosen: done(chosen.URLs() if chosen else None))

    @objc.python_method
    def _run_panel(self, panel, view, done):
        """Ask with a file panel; `done` gets the panel, or None on Cancel."""
        panel.beginSheetModalForWindow_completionHandler_(
            self._asking(view),
            lambda answer: done(panel if answer == AppKit.NSModalResponseOK else None))

    # --- Downloads --- #

    @objc.python_method
    def _follow(self, download, view):
        self.asked_by[download] = view
        download.setDelegate_(self)

    def webView_navigationAction_didBecomeDownload_(self, view, _action, download):
        self._follow(download, view)

    def webView_navigationResponse_didBecomeDownload_(self, view, _answer, download):
        self._follow(download, view)

    def download_decideDestinationUsingResponse_suggestedFilename_completionHandler_(
            self, download, _response, suggested, done):
        panel = AppKit.NSSavePanel.savePanel()
        panel.setNameFieldStringValue_(pages.file_name(suggested))
        panel.setCanCreateDirectories_(True)

        def answered(chosen):
            if chosen is None:
                self._forget(download)
                done(None)
                return
            # Written aside and moved when complete: WebKit refuses a name that
            # exists, and a failed download must not destroy the older file.
            part = os.path.join(tempfile.mkdtemp(prefix='contaautonomo-'), 'download')
            self.saving[download] = (part, chosen.URL().path())
            done(Foundation.NSURL.fileURLWithPath_(part))

        self._run_panel(panel, self.asked_by[download], answered)

    def downloadDidFinish_(self, download):
        part, path = self.saving[download]
        try:
            shutil.move(part, path)
        except OSError as error:
            logger.exception('Saving a download failed')
            self._tell(self.asked_by[download], 'The file was not saved', str(error))
        self._forget(download)

    def download_didFailWithError_resumeData_(self, download, error, _resume):
        started = download in self.saving
        self._forget(download)
        if started and (error.domain(), error.code()) not in _CANCELLED:
            logger.error('A download failed: %s', error.localizedDescription())
            self._tell(None, 'The file was not downloaded', error.localizedDescription())

    @objc.python_method
    def _forget(self, download):
        """Remove what the download left: its temporary folder, and the window
        that was opened only for it and never shown."""
        part, _path = self.saving.pop(download, (None, None))
        if part:
            shutil.rmtree(os.path.dirname(part), ignore_errors=True)
        view = self.asked_by.pop(download, None)
        window = view.window() if view is not None else None
        if window in self.others and not window.isVisible() and not window.isMiniaturized():
            self._drop(window)
