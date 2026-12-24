# PyInstaller spec of the desktop build (desktop/README.md). Built by
# desktop/build_macos.sh: `pyinstaller desktop/ContaAutonomo.spec`.
#
# Modules are found at run time by listing modules/ and loading each
# index.py from its file (ModuleManager.discover_modules), the invoice PDF
# templates are run from their files, and the core reads templates, static
# files and parameters from disk, so contaautonomo/ and modules/ ship as files. Every .py of both is also named as a hidden import,
# so PyInstaller follows their imports and bundles the libraries modules use
# (boto3, reportlab, pyhanko, …) without importing the app at build time.
import os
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

a = Analysis(
    [os.path.join(ROOT, 'desktop', 'main.py')],
    pathex=[ROOT],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=['tkinter', 'pytest', 'hypothesis', 'gunicorn', 'IPython', 'matplotlib'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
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
