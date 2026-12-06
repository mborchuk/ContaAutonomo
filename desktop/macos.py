"""
The macOS side of the desktop build: a Dock app with a menu, no window.

The app's pages open in the user's own browser (Safari, Chrome, …), where
downloads, uploads, PDFs and printing work as they do today. The Dock icon
and the menu bar give what a double-clicked program needs: clicking the icon
or *Open in Browser* (⌘O) opens the pages again, *Show Data Folder* opens the
folder to back up in Finder, and Quit (⌘Q) stops the server.
"""
import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper

APP_TITLE = 'ContaAutónomo'


class AppDelegate(AppKit.NSObject):

    def initWithURL_folder_openAtStart_onQuit_(self, url, folder, open_at_start, on_quit):
        self = objc.super(AppDelegate, self).init()
        if self is None:
            return None
        self.url = url
        self.folder = folder
        self.open_at_start = open_at_start
        self.on_quit = on_quit
        return self

    def applicationDidFinishLaunching_(self, _notification):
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


def run(url, folder, open_at_start=True, on_quit=lambda: None):
    """Run the Dock app until the user quits; `on_quit` stops the server."""
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)
    delegate = AppDelegate.alloc().initWithURL_folder_openAtStart_onQuit_(
        url, folder, open_at_start, on_quit)
    app.setDelegate_(delegate)
    app.setMainMenu_(_main_menu(delegate))
    AppHelper.runEventLoop(installInterrupt=True)
