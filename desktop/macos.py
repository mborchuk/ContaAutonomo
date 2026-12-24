"""
The macOS side of the desktop build: a Dock app with its own window
(window.py), a menu and an icon in the menu bar (status item).

Closing the window leaves the app running; clicking the Dock icon or
*Open ContaAutónomo* in the menu-bar icon shows it again. *Open in Browser*
(⌘O) opens the same pages in the user's browser, *Show Data Folder* opens the
folder to back up in Finder, and Quit (⌘Q) stops the server.
"""
import signal

import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper, MachSignals

from desktop.window import Windows, open_outside

APP_TITLE = 'ContaAutónomo'
STATUS_SYMBOL = 'eurosign.circle'      # SF Symbol, drawn as a template image


class AppDelegate(AppKit.NSObject):

    def initWithURL_folder_openAtStart_onQuit_(self, url, folder, open_at_start, on_quit):
        self = objc.super(AppDelegate, self).init()
        if self is None:
            return None
        self.url = url
        self.folder = folder
        self.open_at_start = open_at_start
        self.on_quit = on_quit
        self.status_item = None
        self.windows = Windows.alloc().initWithURL_(url)
        return self

    def applicationDidFinishLaunching_(self, _notification):
        # Kept on the delegate: a status item that is not referenced disappears.
        self.status_item = _status_item(self)
        if self.open_at_start:
            self.windows.show()

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, _visible):
        # A click on the Dock icon, or opening the app again.
        self.windows.show()
        return False

    def applicationWillTerminate_(self, _notification):
        self.on_quit()

    def showWindow_(self, _sender):
        self.windows.show()

    def openBrowser_(self, _sender):
        open_outside(self.url)

    def showDataFolder_(self, _sender):
        AppKit.NSWorkspace.sharedWorkspace().openURL_(
            Foundation.NSURL.fileURLWithPath_(self.folder))


def _menu_item(title, action, key, target=None):
    item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key)
    if target is not None:
        item.setTarget_(target)
    return item


def _submenu(menubar, title, items):
    """Add a menu. An item is None (a separator) or (title, action, key,
    target); a key such as 'Z' (upper case) includes Shift, and no target
    means whatever has the focus (a text field, the window)."""
    holder = AppKit.NSMenuItem.alloc().init()
    menu = AppKit.NSMenu.alloc().initWithTitle_(title)
    for item in items:
        menu.addItem_(AppKit.NSMenuItem.separatorItem() if item is None else _menu_item(*item))
    holder.setSubmenu_(menu)
    menubar.addItem_(holder)
    return menu


def _main_menu(delegate):
    """The menu bar. The Edit menu is also what makes ⌘C, ⌘V and ⌘A work in
    the pages' fields."""
    menubar = AppKit.NSMenu.alloc().init()
    pages = delegate.windows
    _submenu(menubar, APP_TITLE, [
        (f'About {APP_TITLE}', 'orderFrontStandardAboutPanel:', '', None),
        None,
        ('Open in Browser', 'openBrowser:', 'o', delegate),
        ('Show Data Folder', 'showDataFolder:', '', delegate),
        None,
        (f'Hide {APP_TITLE}', 'hide:', 'h', None),
        (f'Quit {APP_TITLE}', 'terminate:', 'q', None)])
    _submenu(menubar, 'File', [
        ('Save a Copy…', 'saveCopy:', 's', pages),
        ('Print…', 'printPage:', 'p', pages),
        None,
        ('Close Window', 'performClose:', 'w', None)])
    _submenu(menubar, 'Edit', [
        ('Undo', 'undo:', 'z', None),
        ('Redo', 'redo:', 'Z', None),
        None,
        ('Cut', 'cut:', 'x', None),
        ('Copy', 'copy:', 'c', None),
        ('Paste', 'paste:', 'v', None),
        ('Select All', 'selectAll:', 'a', None)])
    _submenu(menubar, 'View', [
        ('Back', 'goBack:', '[', pages),
        ('Forward', 'goForward:', ']', pages),
        ('Reload Page', 'reloadPage:', 'r', pages),
        None,
        ('Actual Size', 'zoomReset:', '0', pages),
        ('Zoom In', 'zoomIn:', '+', pages),
        ('Zoom Out', 'zoomOut:', '-', pages)])
    window_menu = _submenu(menubar, 'Window', [
        ('Minimize', 'performMiniaturize:', 'm', None),
        ('Zoom', 'performZoom:', '', None),
        None,
        (f'Open {APP_TITLE}', 'showWindow:', '1', delegate)])
    AppKit.NSApplication.sharedApplication().setWindowsMenu_(window_menu)
    return menubar


def _status_item(delegate):
    """The icon in the menu bar, with the app's menu."""
    bar = AppKit.NSStatusBar.systemStatusBar()
    item = bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
    button = item.button()
    image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(
        STATUS_SYMBOL, APP_TITLE)
    if image is not None:
        image.setTemplate_(True)          # follows light and dark menu bars
        button.setImage_(image)
    else:
        button.setTitle_('CA')
    button.setToolTip_(f'{APP_TITLE} — {delegate.url}')

    menu = AppKit.NSMenu.alloc().initWithTitle_(APP_TITLE)
    running = _menu_item(f'{APP_TITLE} is running at {delegate.url}', None, '')
    running.setEnabled_(False)
    menu.addItem_(running)
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    menu.addItem_(_menu_item(f'Open {APP_TITLE}', 'showWindow:', '', delegate))
    menu.addItem_(_menu_item('Open in Browser', 'openBrowser:', '', delegate))
    menu.addItem_(_menu_item('Show Data Folder', 'showDataFolder:', '', delegate))
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    menu.addItem_(_menu_item(f'Quit {APP_TITLE}', 'terminate:', ''))
    item.setMenu_(menu)
    return item


def show_error(message, log_path):
    """An alert for a failed start, shown until the user closes it."""
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    alert = AppKit.NSAlert.alloc().init()
    alert.setAlertStyle_(AppKit.NSAlertStyleCritical)
    alert.setMessageText_(f'{APP_TITLE} could not start')
    alert.setInformativeText_(f'{message}\n\nDetails: {log_path}')
    # In front, on the Space the user is looking at (also over a full-screen
    # app): an ordinary window could open on another Space, unseen.
    window = alert.window()
    window.setLevel_(AppKit.NSModalPanelWindowLevel)
    window.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                  | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
    alert.layout()
    window.center()
    window.orderFrontRegardless()
    app.activateIgnoringOtherApps_(True)
    alert.runModal()


def run(url, folder, open_at_start=True, on_quit=lambda: None):
    """Run the Dock app until the user quits; `on_quit` stops the server."""
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    delegate = AppDelegate.alloc().initWithURL_folder_openAtStart_onQuit_(
        url, folder, open_at_start, on_quit)
    app.setDelegate_(delegate)
    app.setMainMenu_(_main_menu(delegate))
    # Ctrl+C and `kill` quit like the menu does, so the server stops cleanly.
    # MachSignals delivers them inside the event loop (a plain Python
    # handler would wait for the next Python code to run).
    for sig in (signal.SIGINT, signal.SIGTERM):
        MachSignals.signal(sig, lambda _sig: app.terminate_(None))
    AppHelper.runEventLoop()
