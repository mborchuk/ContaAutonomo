# ContaAutónomo as a desktop program (trial: macOS)

The same app as the Docker image, packaged as a program you double-click:
no Python, Docker or terminal needed. It runs on this computer only and opens
in your own browser (Safari, Chrome, Firefox…), so downloads, uploads and
printing work as they do today.

**Status: trial build.** macOS on Apple Silicon (arm64) only, not signed by
Apple, no automatic updates. Docker stays the recommended way to run the app.

## Using it

1. Unzip `ContaAutonomo-macos-arm64.zip` and move `ContaAutonomo.app` to
   *Applications*.
2. Open it. The first time, macOS refuses it, because the app is not signed
   with an Apple Developer ID: open **System Settings → Privacy & Security**,
   scroll to *"ContaAutonomo" was blocked*, click **Open Anyway** and confirm.
   This is needed once per new version.
3. The app opens `http://127.0.0.1:47115` in your browser. The first time it
   asks you to create a password, as the Docker version does.

While it runs, a **€ icon in the menu bar** (top right of the screen) shows
the address and has **Open in Browser**, **Show Data Folder** and **Quit**,
which stops the app. The Dock icon opens the page again when clicked, and the
app's menu has the same items (⌘O, ⌘Q). Opening it a
second time does not start a second copy; it opens the running one.

The app listens on 127.0.0.1 only: other computers on your network cannot
reach it. When port 47115 is taken, it uses another free port.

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

The result is `dist/desktop/ContaAutonomo.app` and
`dist/desktop/ContaAutonomo-macos-<arch>.zip` (built for the Mac's own
architecture). The workflow *Desktop (macOS)* builds the same zip on GitHub
and keeps it as a run artifact.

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
| `macos.py` | The Dock icon, the app menu and the menu-bar icon (PyObjC); Quit, Ctrl+C and `kill` all stop the server cleanly. The pages open in your browser, not in a window of the app: an embedded macOS web view does not send the login cookie with downloads, so PDFs and backups would fail. |
| `ContaAutonomo.spec` | The PyInstaller build. `contaautonomo/` and `modules/` ship as files, because modules and invoice templates are loaded from their files at run time. |
| `build_macos.sh` | Makes the icon, runs PyInstaller, zips the `.app`. |

## Limits of the trial

- **Not signed or notarized.** Users see the Gatekeeper warning above.
  Signing needs an Apple Developer Program membership (99 USD a year), a
  Developer ID certificate in CI and a notarization step.
- **arm64 only.** Intel Macs need a build on an Intel runner (or a universal2
  Python and libraries).
- **No automatic updates.** A new version is a new download; the data folder
  stays.
- **Size:** about 250 MB installed, about 100 MB zipped (Python and every
  library the modules use).
- **Moving from Docker** is not covered yet. The data folder has the same
  layout as a Docker installation, but the keys there come from `.env`;
  a tested procedure comes with a release build.
- Windows and Linux builds use the same launcher; they are not built yet.
