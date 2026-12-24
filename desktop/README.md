# ContaAutónomo as a desktop program (macOS)

The same app as the Docker image, packaged as a program you double-click:
no Python, Docker or terminal needed. It runs on this computer only and shows
its pages in its own window. The window uses the web engine that is part of
macOS (the one Safari uses), so no browser is needed.

**Status:** macOS on Apple Silicon (arm64), no automatic updates. A release
build is signed with the project's Apple Developer ID and notarized by Apple
once the signing secrets are set (see *Signed releases*); until then builds
are trial builds that macOS asks to confirm.

## Using it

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

The app listens on 127.0.0.1 only: other computers on your network cannot
reach it. It answers only to the names `127.0.0.1` and `localhost`, so a website
cannot reach it through your browser under a name of its own. When port 47115 is taken, it uses another free port.

## Your data

Everything the app keeps is in one folder:

```
~/Library/Application Support/ContaAutonomo/
  instance/     the database and the keys (secret.key, backup.key,
                credentials.key, verifactu.key)
  backups/      backups made in Settings → Backup
  logs/         desktop.log (what the program did) and the app's logs
  invoices_pdf/, expenses_files/, documents_files/, …   your files
```

Back up **the whole folder**, not only `backups/`: backups are encrypted with
`instance/backup.key`, and a backup cannot be restored without it. Time
Machine includes this folder. Deleting the app does not delete the folder.

`CONTAAUTONOMO_DATA_DIR` sets another folder (a second profile, tests):

```bash
CONTAAUTONOMO_DATA_DIR=~/ContaTest /Applications/ContaAutonomo.app/Contents/MacOS/ContaAutonomo
```

## Settings (the desktop's `.env`)

What a Docker installation sets in `.env` goes in
`~/Library/Application Support/ContaAutonomo/contaautonomo.env`, one
`KEY=VALUE` per line (made with commented examples on first start; open it
with TextEdit). It is read when the app starts: quit and reopen the app after
a change. A variable already set in the environment wins, and the file cannot
move the data folder.

For example, to let the AI Agent and the AI Parser use Claude Code or Kiro CLI
installed on this Mac, remove the `#` in front of

```
AI_PARSER_ALLOW_CLI=1
```

The app looks for the programs in `~/.local/bin`, `/opt/homebrew/bin` and
`/usr/local/bin` (after the system folders); for a program elsewhere, set
`AI_PARSER_CLAUDE_BIN` or `AI_PARSER_KIRO_BIN` to its full path.

## Building it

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

## Signed releases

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
waitress, PyObjC); recompile `desktop/requirements-macos.txt` with the
command in its header after a change.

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
| `macos.py` | The Dock icon, the app menu and the menu-bar icon (PyObjC); Quit, Ctrl+C and `kill` all stop the server cleanly. |
| `window.py` | The window: the pages in a `WKWebView`, and what a bare web view leaves out (file choosers, downloads, alert/confirm and "unsaved changes" questions, printing, second windows). Downloads are `WKDownload`s, which carry the login cookie. The window keeps its cookies in `~/Library/WebKit/io.github.mborchuk.contaautonomo`, outside the data folder. Tested with a real web view in `tests/test_desktop_window.py` (macOS only). |
| `pages.py` | Which addresses stay in the window, open in the browser or are not followed; when a response is saved. Plain Python, `tests/test_desktop_pages.py`. |
| `ContaAutonomo.spec` | The PyInstaller build. `contaautonomo/` and `modules/` ship as files, because modules and invoice templates are loaded from their files at run time. |
| `build_macos.sh` | Makes the icon, runs PyInstaller, makes the DMG and the zip; signs, notarizes and staples when the Apple credentials are set. |

## Limits

- **Signed only with the Apple secrets.** Until they are set (see *Signed
  releases*), every build is a trial build with the warnings above.
- **arm64 only.** Intel Macs need a build on an Intel runner (or a universal2
  Python and libraries).
- **No automatic updates.** A new version is a new download; the data folder
  stays.
- **Size:** about 250 MB installed, about 100 MB to download (Python and every
  library the modules use).
- **Moving from Docker** is not covered yet. The data folder has the same
  layout as a Docker installation, but the keys there come from `.env`;
  a tested procedure comes with a release build.
- Windows and Linux builds use the same launcher; they are not built yet.
