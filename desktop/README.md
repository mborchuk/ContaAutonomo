# ContaAutónomo as a desktop program (macOS, Windows, Linux)

The same app as the Docker image, packaged as a program you double-click:
no Python, Docker or terminal needed. It runs on this computer only and shows
its pages in its own window, so no browser is needed. On macOS the window uses
the web engine of the system (the one Safari uses); on Windows and Linux it
brings its own (Qt WebEngine, the engine of Chrome).

| System | Download | Needs |
|---|---|---|
| macOS | `ContaAutonomo-macos-arm64.dmg` | Apple Silicon, macOS 12 |
| Windows | `ContaAutonomo-windows-x64-setup.exe` | 64-bit Windows 10 (1809) or 11 |
| Ubuntu, Debian, Mint | `ContaAutonomo-linux-x64.deb` | x86-64; Ubuntu 22.04, Debian 12 or newer |
| Other Linux | `ContaAutonomo-linux-x64.tar.gz` | x86-64, glibc 2.35 or newer |

**Status:** trial builds, no automatic updates. The macOS build is signed with
the project's Apple Developer ID and notarized by Apple once the signing
secrets are set (see *Signed releases*); until then macOS asks to confirm it.
The Windows build is not signed, so Windows asks to confirm it too.

## Using it on Windows

1. Download `ContaAutonomo-windows-x64-setup.exe` from the project's
   [Releases](https://github.com/mborchuk/ContaAutonomo/releases) page and
   open it. Windows may say *"Windows protected your PC"*, because the
   installer is not signed: **More info**, then **Run anyway**. The browser
   may ask to keep the file first.
2. It installs for your user only, without an administrator, and adds
   **ContaAutónomo** to the Start menu.
3. The first time, the app asks you to create a password.

Your data is in `%APPDATA%\ContaAutonomo`. To update, run the new installer.
Uninstalling (Settings → Apps) does not delete your data.

## Using it on Linux

On Ubuntu, Debian or Mint, open the `.deb` with the software centre, or:

```bash
sudo apt install ./ContaAutonomo-linux-x64.deb
```

ContaAutónomo is then in the applications menu (`contaautonomo` in a
terminal). On other distributions, unpack the `.tar.gz` and run
`ContaAutonomo/ContaAutonomo`.

Your data is in `~/.local/share/contaautonomo` (or `$XDG_DATA_HOME`).
Removing the package does not delete it.

The window isolates web content from the rest of the system, and some systems
do not allow that to a program that was only unpacked (Ubuntu 23.10 and newer
with the `.tar.gz`; the `.deb` brings the permission). The app then opens in
your browser, and a small window stops it.

## The window on Windows and Linux

- **Closing the last window** stops the app. A page with unsaved changes asks
  first. Opening the app again while it runs shows its window.
- **Downloads** (PDFs, reports, backups) ask where to save the file.
- **PDF previews** open in a second window, with buttons to save and print.
- **Links to other sites** open in your browser.
- **File** has Print (Ctrl+P), Open in Browser (Ctrl+O), which shows the same
  pages in your browser (it logs in separately), and Show Data Folder.
  **View** has Back and Forward (Alt+Left, Alt+Right), Reload (F5) and zoom
  (Ctrl+plus, Ctrl+minus, Ctrl+0).

## Using it on macOS

1. Download `ContaAutonomo-macos-arm64.dmg` from the project's
   [Releases](https://github.com/mborchuk/ContaAutonomo/releases) page.
2. Open it and drag **ContaAutonomo** onto **Applications**.
3. Open ContaAutonomo from Applications. A release build opens like any app
   from the internet (macOS asks once whether to open it).
   A trial build (from a workflow run, not a release) is not notarized: macOS
   says it "could not verify" the app and Chrome may block the download. To
   open it anyway: **System Settings → Privacy & Security**, *"ContaAutonomo"
   was blocked*, **Open Anyway**.
4. The app opens its window. The first time it asks you to create a password,
   as the Docker version does.

In the window:

- **Closing it** (⌘W) leaves the app running, with the page as you left it. The
  Dock icon, or **Open ContaAutónomo** in the € icon, shows it again.
  **Quit** (⌘Q) stops the app.
- **Downloads** (PDFs, reports, backups) ask where to save the file.
- **PDF previews** open in a second window. **File → Save a Copy…** (⌘S) saves
  the PDF, **File → Print…** (⌘P) prints it.
- **Links to other sites** open in your browser.
- **Back** and **Forward** are in the title bar (⌘[ and ⌘]); **View** has
  Reload (⌘R) and zoom (⌘+, ⌘−, ⌘0).

While it runs, a **€ icon in the menu bar** (top right of the screen) shows
the address and has **Open ContaAutónomo**, **Open in Browser**, **Show Data
Folder** and **Quit**. *Open in Browser* (⌘O) shows the same pages in your
browser; the browser and the window log in separately. Opening the app a
second time does not start a second copy; it shows the running one.

## Only on this computer

The app listens on 127.0.0.1 only: other computers on your network cannot
reach it. It answers only to the names `127.0.0.1` and `localhost`, so a
website cannot reach it through your browser under a name of its own. When
port 47115 is taken, it uses another free port.

## Your data

Everything the app keeps is in one folder (on macOS; the place on Windows and
Linux is given above):

```
~/Library/Application Support/ContaAutonomo/
  instance/     the database and the keys (secret.key, backup.key,
                credentials.key, verifactu.key)
  backups/      backups made in Settings → Backup
  logs/         desktop.log (what the program did) and the app's logs
  invoices_pdf/, expenses_files/, documents_files/, …   your files
  webview/      Windows and Linux: the window's login and size
```

Back up **the whole folder**, not only `backups/`: backups are encrypted with
`instance/backup.key`, and a backup cannot be restored without it. Time
Machine includes this folder. Deleting the app does not delete the folder.

`CONTAAUTONOMO_DATA_DIR` sets another folder (a second profile, tests):

```bash
CONTAAUTONOMO_DATA_DIR=~/ContaTest /Applications/ContaAutonomo.app/Contents/MacOS/ContaAutonomo
```

## Settings (the desktop's `.env`)

What a Docker installation sets in `.env` goes in `contaautonomo.env` in the
data folder, one `KEY=VALUE` per line (made with commented examples on first
start; open it with a text editor such as TextEdit or Notepad). It is read when the app starts: quit and reopen the app after
a change. A variable already set in the environment wins, and the file cannot
move the data folder.

For example, to let the AI Agent and the AI Parser use Claude Code or Kiro CLI
installed on this computer, remove the `#` in front of

```
AI_PARSER_ALLOW_CLI=1
```

The app looks for the programs on `PATH` and, on macOS and Linux, also in
`~/.local/bin`, `/opt/homebrew/bin` and `/usr/local/bin`; for a program elsewhere, set
`AI_PARSER_CLAUDE_BIN` or `AI_PARSER_KIRO_BIN` to its full path.

## Building it

### macOS

On a Mac with Python 3.14, from the repository root:

```bash
python3.14 -m venv .venv-desktop
source .venv-desktop/bin/activate
pip install --require-hashes -r requirements.txt -r desktop/requirements-macos.txt
desktop/build_macos.sh
```

The result, for the Mac's own architecture, is `dist/desktop/ContaAutonomo.app`,
`ContaAutonomo-macos-<arch>.dmg` (what users download) and
`ContaAutonomo-macos-<arch>.zip`. Set `CODESIGN_IDENTITY` (and the
`NOTARY_*` variables, see the script's header) to sign and notarize; without
them the build is signed ad hoc. The workflow *Desktop (macOS)* builds the
same files on GitHub and keeps them as run artifacts.

### Windows and Linux

Each is built on its own system with Python 3.14, in a virtualenv with
`requirements.txt` and `desktop/requirements-windows.txt` or
`desktop/requirements-linux.txt` installed as above. Then
`desktop/build_windows.ps1` (PowerShell 7, needs
[Inno Setup 6](https://jrsoftware.org/isinfo.php)) or
`desktop/build_linux.sh`. The results are in `dist/desktop/`. A Linux build
runs on systems with the same or a newer glibc.

The workflow *Desktop (Windows, Linux)* builds both, installs them (the
`.deb` on Ubuntu 22.04, 24.04 and 26.04), checks that the window shows the
app, and keeps the files and a picture of the window as run artifacts. When a
release is published it attaches the files to it.

## Signed releases (macOS)

A build users can open without warnings is signed with a **Developer ID**
and **notarized** (checked by Apple). The workflow does both when its
secrets are set, and when a release is published on GitHub it attaches the
notarized DMG and zip to it. Without the secrets nothing is attached to a
release. One-time set-up by the project owner:

1. Join the [Apple Developer Program](https://developer.apple.com/programs/)
   (99 USD a year).
2. Create a **Developer ID Application** certificate (Xcode → Settings →
   Accounts → Manage Certificates → + → Developer ID Application). In
   Keychain Access, export it with its private key as a `.p12` file with a
   password. `security find-identity -v -p codesigning` shows its name,
   `Developer ID Application: Name (TEAMID)`.
3. In App Store Connect → Users and Access → Integrations → App Store
   Connect API, create a team key with the *Developer* role and download the
   `.p8` file (possible only once). Note its key id and the issuer id.
4. Add the repository secrets (Settings → Secrets and variables → Actions),
   for example with the GitHub CLI:

   ```bash
   base64 -i DeveloperID.p12 | gh secret set MACOS_CERTIFICATE_P12_BASE64
   gh secret set MACOS_CERTIFICATE_PASSWORD
   gh secret set MACOS_SIGNING_IDENTITY
   base64 -i AuthKey_XXXXXXXXXX.p8 | gh secret set NOTARY_KEY_P8_BASE64
   gh secret set NOTARY_KEY_ID
   gh secret set NOTARY_ISSUER_ID
   ```

5. Run the workflow by hand (Actions → Desktop (macOS) → Run workflow) and
   check that it passes: the app is signed with the hardened runtime,
   notarized, stapled, and then started. From then on, publishing a release
   adds the DMG to it.

The app needs no entitlements: it passes its checks under the hardened
runtime without any (tested with an ad-hoc hardened-runtime signature).

`desktop/requirements-desktop.in` lists the build tools (PyInstaller,
waitress, PyObjC, Qt); after a change, recompile the three locks with the
command in each one's header.

A quick check without the Dock icon:

```bash
CONTAAUTONOMO_DATA_DIR=$(mktemp -d) dist/desktop/ContaAutonomo.app/Contents/MacOS/ContaAutonomo --headless
```

It prints the address and serves until Ctrl+C.

## How it works

| File | Role |
|---|---|
| `main.py` | The program's entry point. |
| `launcher.py` | Picks the data folder, reads `contaautonomo.env`, adds the user's program folders to `PATH`, makes `instance/secret.key` on first run, allows one copy per data folder (`instance/desktop.lock`, address in `instance/desktop.url`), serves the app with waitress on 127.0.0.1 and stops it (scheduler first). Plain Python, tested on every OS in `tests/test_desktop_launcher.py`. |
| `qt.py` | The window on Windows and Linux (PySide6, Qt WebEngine): links that open a window, downloads, printing, the menu, and the small window used when the pages are in the browser. On Linux another process first tries whether the window can work (`--check-window`). A second launch asks the running one for its window with `instance/desktop.show`. Tested with the real engine in `tests/test_desktop_qt.py`. |
| `macos.py` | The Dock icon, the app menu and the menu-bar icon (PyObjC); Quit, Ctrl+C and `kill` all stop the server cleanly. |
| `window.py` | The window on macOS: the pages in a `WKWebView`, and what a bare web view leaves out (file choosers, downloads, alert/confirm and "unsaved changes" questions, printing, second windows). Downloads are `WKDownload`s, which carry the login cookie. The window keeps its cookies in `~/Library/WebKit/io.github.mborchuk.contaautonomo`, outside the data folder. Tested with a real web view in `tests/test_desktop_window.py` (macOS only). |
| `pages.py` | Which addresses stay in the window, open in the browser or are not followed; when a response is saved. Plain Python, `tests/test_desktop_pages.py`. |
| `ContaAutonomo.spec` | The PyInstaller build. `contaautonomo/` and `modules/` ship as files, because modules and invoice templates are loaded from their files at run time. |
| `build_macos.sh` | Makes the icon, runs PyInstaller, makes the DMG and the zip; signs, notarizes and staples when the Apple credentials are set. |
| `build_windows.ps1`, `ContaAutonomo.iss` | The Windows program and its installer (Inno Setup). |
| `build_linux.sh`, `linux/` | The `.deb` (menu entry, AppArmor profile, dependencies) and the `.tar.gz`. |
| `licenses/` | The license texts that come with the Windows and Linux programs (Qt is LGPL v3). |
| `check_windows.ps1`, `check_linux.sh`, `linux/check-libraries.sh` | What the workflow does with the finished packages. |

## Limits

- **Signed only on macOS, with the Apple secrets.** Until they are set (see
  *Signed releases*), every build is a trial build with the warnings above. A
  signed Windows build needs a code-signing certificate.
- **One processor type per system:** arm64 on macOS, x86-64 on Windows and
  Linux.
- **The web engine on Windows and Linux ages with the program.** macOS updates
  its own; Qt's is updated by a new version of `PySide6-WebEngine` in the
  locks and a new build. It shows only the app's pages and your PDFs.
- **No automatic updates.** A new version is a new download; the data folder
  stays.
- **Size:** about 250 MB installed and 100 MB to download on macOS (Python
  and every library the modules use). Windows and Linux also bring the web
  engine of the window: about 600 MB installed and 200 MB to download.
- **Moving from Docker** is not covered yet. The data folder has the same
  layout as a Docker installation, but the keys there come from `.env`;
  a tested procedure comes with a release build.
