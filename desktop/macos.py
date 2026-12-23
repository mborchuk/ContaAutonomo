"""
The macOS side of the desktop build: a Dock app with a menu and an icon in
the menu bar (status item), no window.

The app's pages open in the user's own browser (Safari, Chrome, …), where
downloads, uploads, PDFs and printing work as they do today. The Dock icon,
the app menu and the menu-bar icon give what a double-clicked program needs:
clicking the Dock icon or *Open in Browser* (⌘O) opens the pages again, *Show
Data Folder* opens the folder to back up in Finder, and Quit (⌘Q) stops the
server. The menu-bar icon stays visible while the app runs, also when another
app is in front.
"""
import signal

import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper, MachSignals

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
        return self

    def applicationDidFinishLaunching_(self, _notification):
        # Kept on the delegate: a status item that is not referenced disappears.
        self.status_item = _status_item(self)
        if self.open_at_start:
            self.openBrowser_(None)

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, _visible):
        # A click on the Dock icon: there is no window, so open the pages.
        self.openBrowser_(None)
        return False

    def applicationWillTerminate_(self, _notification):
        self.on_quit()

    def openBrowser_(self, _sender):
        AppKit.NSWorkspace.sharedWorkspace().openURL_(Foundation.NSURL.URLWithString_(self.url))

    def showDataFolder_(self, _sender):
        AppKit.NSWorkspace.sharedWorkspace().openURL_(
            Foundation.NSURL.fileURLWithPath_(self.folder))


def _menu_item(title, action, key, target=None):
    item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, key)
    if target is not None:
        item.setTarget_(target)
    return item


def _main_menu(delegate):
    menubar = AppKit.NSMenu.alloc().init()
    app_item = AppKit.NSMenuItem.alloc().init()
    menubar.addItem_(app_item)
    menu = AppKit.NSMenu.alloc().initWithTitle_(APP_TITLE)
    menu.addItem_(_menu_item(f'About {APP_TITLE}', 'orderFrontStandardAboutPanel:', ''))
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    menu.addItem_(_menu_item('Open in Browser', 'openBrowser:', 'o', delegate))
    menu.addItem_(_menu_item('Show Data Folder', 'showDataFolder:', '', delegate))
    menu.addItem_(AppKit.NSMenuItem.separatorItem())
    menu.addItem_(_menu_item(f'Hide {APP_TITLE}', 'hide:', 'h'))
    menu.addItem_(_menu_item(f'Quit {APP_TITLE}', 'terminate:', 'q'))
    app_item.setSubmenu_(menu)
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
