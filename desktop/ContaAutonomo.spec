# PyInstaller spec of the desktop build (desktop/README.md). Built by
# desktop/build_macos.sh, build_windows.ps1 and build_linux.sh.
#
# Modules are found at run time by listing modules/ and loading each
# index.py from its file (ModuleManager.discover_modules), the invoice PDF
# templates are run from their files, and the core reads templates, static
# files and parameters from disk, so contaautonomo/ and modules/ ship as files. Every .py of both is also named as a hidden import,
# so PyInstaller follows their imports and bundles the libraries modules use
# (boto3, reportlab, pyhanko, …) without importing the app at build time.
import os
import re
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))
APP_NAME = 'ContaAutonomo'
BUNDLE_ID = 'io.github.mborchuk.contaautonomo'
VERSION = os.environ.get('CONTAAUTONOMO_VERSION', '2.0.0')


def tree(top, keep_py):
    """(source, destination folder) for every file under `top`. `keep_py`:
    True, or a tuple of subfolders whose .py files are loaded from disk."""
    out = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, top)):
        dirnames[:] = [d for d in dirnames if d != '__pycache__']
        rel = os.path.relpath(dirpath, ROOT)
        py_here = keep_py is True or (keep_py and rel.split(os.sep)[:2] in
                                      [[top, sub] for sub in keep_py])
        for name in filenames:
            if name.endswith(('.pyc', '.pyo')) or (name.endswith('.py') and not py_here):
                continue
            out.append((os.path.join(dirpath, name), os.path.relpath(dirpath, ROOT)))
    return out


def python_modules(top):
    names = []
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, top)):
        dirnames[:] = [d for d in dirnames if d != '__pycache__']
        for name in filenames:
            if not name.endswith('.py'):
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), ROOT)[:-3]
            parts = rel.split(os.sep)
            if parts[-1] == '__init__':
                parts = parts[:-1]
            names.append('.'.join(parts))
    return names


# The invoice PDF templates are listed and run from their files
# (ModuleManager.get_invoice_templates, core/invoice_pdf.py).
datas = (tree('contaautonomo', keep_py=('invoice_templates',))
         + tree('modules', keep_py=True))
# Data files of libraries that read them at run time.
for package in ('reportlab', 'pyhanko', 'pyhanko_certvalidator', 'signxml', 'certifi',
                'googleapiclient', 'flask_limiter'):
    datas += collect_data_files(package)

hiddenimports = python_modules('contaautonomo') + python_modules('modules')
# Imported by name at run time (storage backends, dialects, plug-in entry points).
for package in ('limits', 'sqlalchemy.dialects.sqlite', 'waitress'):
    hiddenimports += collect_submodules(package)
if sys.platform == 'darwin':
    hiddenimports += ['desktop.macos', 'desktop.window', 'desktop.pages', 'AppKit', 'Foundation',
                     'WebKit', 'objc', 'PyObjCTools.AppHelper', 'PyObjCTools.MachSignals']
else:
    # Qt's license asks for its text to come with the program.
    datas += [(os.path.join(ROOT, 'desktop', 'licenses', '*.txt'), 'licenses'),
              (os.path.join(ROOT, 'LICENSE'), 'licenses')]

# The Windows program's icon, made by its build script.
ico = os.path.join(ROOT, 'build', 'desktop', 'ContaAutonomo.ico')
excludes = ['tkinter', 'pytest', 'hypothesis', 'gunicorn', 'IPython', 'matplotlib']
if sys.platform == 'darwin':
    excludes.append('PySide6')      # Qt is the window of the other systems

a = Analysis(
    [os.path.join(ROOT, 'desktop', 'main.py')],
    pathex=[ROOT],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
    noarchive=False,
)
def needed(path):
    """False for what the libraries bring and the program never opens."""
    path = path.replace('\\', '/')
    name = os.path.basename(path)
    if '/discovery_cache/documents/' in path:
        return name == 'drive.v3.json'      # the only Google API a module calls this way
    if 'PySide6/' in path:
        if '/translations/' in path:        # Qt's own texts, e.g. in the PDF viewer
            return re.search(r'(^|_)(en|es)([-_.]|$)', name) is not None
        return not ('/qml/' in path or 'devtools_resources' in name
                    or re.search('Quick3D|QuickControls2|QuickDialogs2|VirtualKeyboard'
                                 '|virtualkeyboard', name))
    return True


# Linux: the system's own libraries stay out. Older copies of them stop the
# graphics drivers of a newer system. Kept: what Python needs and what is not
# on every system under the same name.
SYSTEM_LIBRARIES = ('/lib/', '/lib64/', '/usr/lib/', '/usr/lib64/')
KEPT = re.compile(r'lib(ssl|crypto|ffi|bz2|sqlite3|uuid|readline|ncursesw'
                  r'|xcb-(cursor|icccm|image|keysyms|render-util|util))\.so')


def bundled(name, source):
    return needed(name) and not (sys.platform == 'linux' and source.startswith(SYSTEM_LIBRARIES)
                                 and not KEPT.match(os.path.basename(name)))


a.datas = [d for d in a.datas if needed(d[0])]
a.binaries = [b for b in a.binaries if bundled(b[0], b[1])]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    # Files without a stated encoding are UTF-8, as on macOS and Linux.
    [('X utf8_mode=1', None, 'OPTION')],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    icon=ico if sys.platform == 'win32' else None,
    argv_emulation=False,
    target_arch=None,
    # A Developer ID ("Developer ID Application: Name (TEAMID)") signs every
    # file with the hardened runtime and a timestamp, as notarization needs;
    # the .app inherits it. Unset: ad-hoc signature (local and trial builds).
    # No entitlements: the app passes its checks under the hardened runtime
    # without any (desktop/README.md).
    codesign_identity=os.environ.get('CODESIGN_IDENTITY') or None,
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME)

if sys.platform == 'darwin':
    icon = os.path.join(ROOT, 'build', 'desktop', 'ContaAutonomo.icns')
    app = BUNDLE(
        coll,
        name=f'{APP_NAME}.app',
        icon=icon if os.path.exists(icon) else None,
        bundle_identifier=BUNDLE_ID,
        version=VERSION,
        info_plist={
            'CFBundleName': 'ContaAutónomo',
            'CFBundleDisplayName': 'ContaAutónomo',
            'CFBundleShortVersionString': VERSION,
            'CFBundleVersion': VERSION,
            'LSMinimumSystemVersion': '12.0',
            'NSHighResolutionCapable': True,
            # The window loads http://127.0.0.1; other plain-http addresses stay refused.
            'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
            'LSApplicationCategoryType': 'public.app-category.finance',
            'NSHumanReadableCopyright': 'ContaAutónomo — open source',
        },
    )
