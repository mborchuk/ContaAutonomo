"""
ContaAutónomo as a program you double-click (desktop build, see desktop/README.md).

The launcher does what a server operator does by hand: it picks the data
folder, creates the secret key on first run, starts the app on this computer
only (127.0.0.1) with waitress, and opens it in the program's own window:
macos.py and window.py on macOS, qt.py on Windows and Linux. A Linux system
that cannot show that window gets the user's browser instead. Quitting the
window stops the server; with --headless it runs until it is stopped (Ctrl+C
or a termination signal).

The web app itself is unchanged: the same pages, downloads and uploads as in a
browser. Everything here that does not need the GUI is plain Python, so
tests/test_desktop_launcher.py runs it on any OS.
"""
import argparse
import contextlib
import logging
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

APP_NAME = 'ContaAutonomo'
HOST = '127.0.0.1'                 # never reachable from other computers
PREFERRED_PORT = 47115             # stable, so a bookmark keeps working
TRUSTED_HOSTS = '127.0.0.1,localhost'   # the only names it answers to (web.py)
SECRET_KEY_FILE = 'secret.key'
LOCK_FILE = 'desktop.lock'
URL_FILE = 'desktop.url'
SHOW_FILE = 'desktop.show'         # a second launch asks for the window with it
SHOW_TIMEOUT = 3                   # seconds for the running copy to answer that
READY_TIMEOUT = 60                 # seconds for the app to answer /health
ENV_FILE = 'contaautonomo.env'     # in the data folder; the desktop's .env

ENV_TEMPLATE = """\
# ContaAutónomo settings, read each time the app starts (desktop/README.md).
# One KEY=VALUE per line, as in the .env of a Docker installation; a line
# starting with # is ignored. Quit and reopen the app after a change.

# AI Agent and AI Parser: allow a coding-agent CLI installed on this computer
# (Claude Code, Kiro CLI). The programs are found on PATH; on macOS and Linux
# also in ~/.local/bin, /opt/homebrew/bin and /usr/local/bin. Give the full
# path otherwise.
# AI_PARSER_ALLOW_CLI=1
# AI_PARSER_CLAUDE_BIN=~/.local/bin/claude
# AI_PARSER_KIRO_BIN=~/.local/bin/kiro-cli
"""
_ENV_KEY = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
# Set by the launcher itself; a line in the file cannot move the data folder.
_ENV_FILE_IGNORED = ('CONTAAUTONOMO_DATA_DIR',)
# Where programs installed by the user live; a double-clicked macOS app
# starts with PATH=/usr/bin:/bin:/usr/sbin:/sbin only, and a Linux desktop
# often without ~/.local/bin. Windows gives every program the user's PATH.
USER_BIN_DIRS = ('~/.local/bin', '/opt/homebrew/bin', '/usr/local/bin')

logger = logging.getLogger('desktop')


# --- Where the data lives ---------------------------------------------------- #

def default_data_dir(platform=None, environ=None, home=None):
    """The usual per-user folder for application data on each OS."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = home or os.path.expanduser('~')
    if platform == 'darwin':
        return os.path.join(home, 'Library', 'Application Support', APP_NAME)
    if platform.startswith('win'):
        return os.path.join(environ.get('APPDATA') or os.path.join(home, 'AppData', 'Roaming'),
                            APP_NAME)
    return os.path.join(environ.get('XDG_DATA_HOME') or os.path.join(home, '.local', 'share'),
                        APP_NAME.lower())


def data_dir(environ=None):
    """CONTAAUTONOMO_DATA_DIR when set (tests, a second profile), else the
    per-user folder."""
    environ = os.environ if environ is None else environ
    return os.path.abspath(environ.get('CONTAAUTONOMO_DATA_DIR') or default_data_dir())


def ensure_secret_key(instance_dir):
    """The Flask session key, made once and kept in instance/secret.key
    (owner-only). The other keys (backup, credentials, Verifactu) already
    fall back to their own files in instance/ when no variable is set."""
    os.makedirs(instance_dir, mode=0o700, exist_ok=True)
    path = os.path.join(instance_dir, SECRET_KEY_FILE)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        with open(path, encoding='ascii') as f:
            key = f.read().strip()
        if len(key) >= 32:
            return key
        raise RuntimeError(f'{path} does not hold a usable key; move it away to make a new one')
    key = secrets.token_hex(32)
    with os.fdopen(fd, 'w', encoding='ascii') as f:
        f.write(key + '\n')
    return key


def load_env_file(folder, environ=None):
    """The KEY=VALUE lines of <folder>/contaautonomo.env into the
    environment. A variable already set wins. The first time, the file is
    created with commented examples. Returns the names set (values are
    never logged: the file may hold keys)."""
    environ = os.environ if environ is None else environ
    path = os.path.join(folder, ENV_FILE)
    try:
        f = open(path, encoding='utf-8')
    except FileNotFoundError:
        os.makedirs(folder, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            out.write(ENV_TEMPLATE)
        return []
    names = []
    with f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('export '):
                line = line[len('export '):].lstrip()
            key, sep, value = line.partition('=')
            key, value = key.strip(), value.strip()
            if not sep or not _ENV_KEY.match(key):
                logger.warning('%s line %d is not KEY=VALUE; ignored', path, number)
                continue
            if key in _ENV_FILE_IGNORED:
                logger.warning('%s line %d: %s cannot be set here; ignored', path, number, key)
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            if key not in environ:
                environ[key] = os.path.expanduser(value)
                names.append(key)
    return names


def extend_path(environ=None, platform=None, home=None):
    """Add the folders of user-installed programs to PATH (not on Windows),
    after the system ones, so the AI Agent finds a CLI such as `claude`."""
    environ = os.environ if environ is None else environ
    if (platform or sys.platform).startswith('win'):
        return
    home = home or os.path.expanduser('~')
    parts = [p for p in environ.get('PATH', '').split(os.pathsep) if p]
    for d in USER_BIN_DIRS:
        d = os.path.join(home, d[2:]) if d.startswith('~/') else d
        if os.path.isdir(d) and d not in parts:
            parts.append(d)
    environ['PATH'] = os.pathsep.join(parts)


def restore_library_path(environ=None):
    """Linux: the packaged program starts with LD_LIBRARY_PATH set to its own
    folder. Programs it starts (the browser, an AI CLI) must not get that."""
    environ = os.environ if environ is None else environ
    if not (sys.platform.startswith('linux') and getattr(sys, 'frozen', False)):
        return
    original = environ.pop('LD_LIBRARY_PATH_ORIG', None)
    environ.pop('LD_LIBRARY_PATH', None)
    if original:
        environ['LD_LIBRARY_PATH'] = original


def prepare_environment(folder, environ=None):
    """Set what the app reads when it is imported: the data folder, the
    secret key, the host names, production mode. Values already set are kept."""
    environ = os.environ if environ is None else environ
    instance = os.path.join(folder, 'instance')
    environ.setdefault('CONTAAUTONOMO_DATA_DIR', folder)
    if not environ.get('SECRET_KEY'):
        environ['SECRET_KEY'] = ensure_secret_key(instance)
    if not environ.get('TRUSTED_HOSTS'):
        environ['TRUSTED_HOSTS'] = TRUSTED_HOSTS
    environ['FLASK_DEBUG'] = '0'
    environ.pop('FLASK_ENV', None)
    return instance


# --- One copy at a time ------------------------------------------------------- #

class SingleInstance:
    """An exclusive lock on instance/desktop.lock. A second launch finds it
    taken and has the running copy show its window (instance/desktop.show), or
    opens its address (instance/desktop.url), instead of starting another
    server on the same data."""

    def __init__(self, instance_dir):
        self.lock_path = os.path.join(instance_dir, LOCK_FILE)
        self.url_path = os.path.join(instance_dir, URL_FILE)
        self.show_path = os.path.join(instance_dir, SHOW_FILE)
        self._file = None

    def acquire(self):
        os.makedirs(os.path.dirname(self.lock_path), mode=0o700, exist_ok=True)
        f = open(self.lock_path, 'a+')
        try:
            _lock(f)
        except OSError:
            f.close()
            return False
        self._file = f
        self.show_asked()           # left by a launch that nobody answered
        return True

    def running_url(self):
        try:
            with open(self.url_path, encoding='utf-8') as f:
                return f.read().strip() or None
        except FileNotFoundError:
            return None

    def publish(self, url):
        # Written whole, then renamed: a second launch never reads half an address.
        tmp = self.url_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(url + '\n')
        os.replace(tmp, self.url_path)

    def ask_to_show(self, timeout=SHOW_TIMEOUT):
        """Ask the running copy for its window; False when it has none."""
        if os.name == 'nt':
            # Windows lets a program come to the front only if the one the
            # user just started allows it (-1: any program).
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        with open(self.show_path, 'w', encoding='ascii'):
            pass
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not os.path.exists(self.show_path):
                return True
            time.sleep(0.1)
        return not self.show_asked()

    def show_asked(self):
        """Whether a second launch asked for the window since the last call."""
        try:
            os.remove(self.show_path)
        except OSError:             # not there; on Windows, also: just being written
            return False
        return True

    def release(self):
        if self._file is None:
            return
        # The address file may never have been written (the app did not start).
        with contextlib.suppress(FileNotFoundError):
            os.remove(self.url_path)
        _unlock(self._file)
        self._file.close()
        self._file = None


def _lock(f):
    if os.name == 'nt':
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(f):
    if os.name == 'nt':
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_UN)


# --- The server --------------------------------------------------------------- #

def pick_port(preferred=PREFERRED_PORT, host=HOST):
    """The preferred port when it is free, else one the OS gives."""
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if os.name != 'nt':
                # After a quit, closed connections hold the port for a while
                # (TIME_WAIT); with this, reopening the app keeps its address.
                # A port in use is still refused. On Windows the option would
                # allow taking a port in use, so it is not set there.
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise RuntimeError('no free port on 127.0.0.1')


class Server:
    """waitress serving the app on 127.0.0.1 in a background thread. waitress
    has no stop call, so its event loop runs in short steps that check a
    flag; the same thread then closes the socket and the worker threads."""

    def __init__(self, wsgi_app, port, host=HOST, threads=8):
        from waitress import create_server
        self.url = f'http://{host}:{port}'
        self._server = create_server(wsgi_app, host=host, port=port, threads=threads,
                                     ident='ContaAutonomo')
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, name='waitress', daemon=True)

    def _serve(self):
        srv = self._server
        try:
            while not self._stop.is_set():
                srv.asyncore.loop(timeout=0.5, map=srv._map, count=1,
                                  use_poll=srv.adj.asyncore_use_poll)
        finally:
            srv.close()
            srv.task_dispatcher.shutdown()

    def start(self):
        self._thread.start()
        return self

    def wait_until_ready(self, timeout=READY_TIMEOUT):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(self.url + '/health', timeout=2) as r:
                    if r.status == 200:
                        return True
            except (urllib.error.URLError, OSError):
                # Not listening yet, or still starting: ask again until the deadline.
                logger.debug('Waiting for %s/health', self.url)
            time.sleep(0.2)
        return False

    def stop(self, timeout=10):
        self._stop.set()
        self._thread.join(timeout)


# --- Start and stop ------------------------------------------------------------ #

def _log_file_handler(folder):
    """logs/desktop.log: what a double-clicked program has instead of a
    terminal. Attached to the root logger again after the app is imported,
    because the app sets up its own logging then (web.py)."""
    logs = os.path.join(folder, 'logs')
    os.makedirs(logs, exist_ok=True)
    handler = logging.FileHandler(os.path.join(logs, 'desktop.log'), encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s [%(name)s] %(levelname)s: %(message)s'))
    return handler


def _attach(handler):
    root = logging.getLogger()
    if handler not in root.handlers:
        root.addHandler(handler)
    if root.level > logging.INFO or root.level == logging.NOTSET:
        root.setLevel(logging.INFO)


def _wait_for_signal():
    stop = threading.Event()
    for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):       # the last on Windows only
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    while not stop.wait(1):
        pass


def _open(url):
    try:
        webbrowser.open(url)
    except Exception:
        logger.warning('Could not open the browser; go to %s', url, exc_info=True)


def _window_check():
    """What this computer can show: 'window' (the app's pages), 'panel' (only
    a small window next to the browser) or ''. macOS and Windows can show the
    window; Linux systems differ (no screen, a missing library, graphics
    drivers, no sandbox for the web engine), and Qt ends the process on some
    of these, so another process tries it first (qt.check)."""
    if not sys.platform.startswith('linux'):
        return 'window'
    program = [sys.executable] if getattr(sys, 'frozen', False) \
        else [sys.executable, '-m', 'desktop.main']
    try:
        done = subprocess.run([*program, '--check-window'], timeout=READY_TIMEOUT,
                              capture_output=True, text=True, errors='replace')
    except subprocess.TimeoutExpired:
        logger.warning('The window check did not finish')
        return ''
    answer = (done.stdout.split() or [''])[-1]
    if answer != 'window':
        logger.warning('No window on this system: %s', done.stderr.strip()[-500:])
    return answer


def main(argv=None):
    parser = argparse.ArgumentParser(prog='ContaAutonomo')
    parser.add_argument('--headless', action='store_true',
                        help='serve only: no window, no browser, no Dock icon (tests, CI)')
    parser.add_argument('--no-browser', action='store_true',
                        help='do not open the window or the browser at start')
    parser.add_argument('--check-window', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--port', type=int, default=PREFERRED_PORT)
    args, _unknown = parser.parse_known_args(argv)   # macOS may pass -psn_…

    if args.check_window:
        from desktop import qt
        qt.check()
        return 0

    folder = data_dir()
    log_file = None
    try:
        log_file = _log_file_handler(folder)
        _attach(log_file)
        return _run(args, folder, log_file)
    except Exception as e:
        if log_file is not None:
            _attach(log_file)     # the app may have replaced the handlers
        logger.exception('ContaAutónomo could not start or stopped on an error')
        _report_failure(e, folder, args.headless)
        return 1


def _report_failure(error, folder, headless):
    """Tell the user: a double-clicked program has no terminal to print to."""
    log_path = os.path.join(folder, 'logs', 'desktop.log')
    print(f'ContaAutonomo: {error} (see {log_path})', file=sys.stderr, flush=True)
    if headless:
        return
    try:
        if sys.platform == 'darwin':
            from desktop import macos as gui
        else:
            from desktop import qt as gui
            if not _window_check():
                return
        gui.show_error(str(error) or type(error).__name__, log_path)
    except Exception:
        logger.warning('Could not show the error', exc_info=True)


def _run(args, folder, log_file):
    """Start the app and serve it until the user quits; the exit code."""
    from_file = load_env_file(folder)
    if from_file:
        logger.info('Settings from %s: %s', ENV_FILE, ', '.join(sorted(from_file)))
    extend_path()
    restore_library_path()
    instance = prepare_environment(folder)
    single = SingleInstance(instance)
    if not single.acquire():
        url = single.running_url()
        logger.info('Already running at %s; opening it', url)
        if url and not args.headless and not single.ask_to_show():
            _open(url)
        return 0 if url else 1

    server = None
    stopped = threading.Event()

    def stop():
        """Once: the scheduler first (no new job mid-exit), then the server."""
        if stopped.is_set():
            return
        stopped.set()
        try:
            from contaautonomo.app import shutdown
            shutdown()
        except Exception:
            logger.warning('Stopping the scheduler failed', exc_info=True)
        if server is not None:
            server.stop()
        single.release()
        logger.info('ContaAutónomo stopped')

    try:
        # Imported only now: the app reads the environment set above.
        from contaautonomo.app import app, bootstrap
        _attach(log_file)
        bootstrap()
        server = Server(app, pick_port(args.port)).start()
        if not server.wait_until_ready():
            raise RuntimeError(f'The app did not answer at {server.url}')
        single.publish(server.url)
        logger.info('ContaAutónomo is running at %s (data: %s)', server.url, folder)
        print(server.url, flush=True)

        if args.headless:
            _wait_for_signal()
        elif sys.platform == 'darwin':
            from desktop import macos
            macos.run(server.url, folder, open_at_start=not args.no_browser,
                      on_quit=stop)
        else:
            can_show = _window_check()
            if can_show:
                from desktop import qt
                qt.run(server.url, folder, open_at_start=not args.no_browser, on_quit=stop,
                       show_asked=single.show_asked, in_browser=can_show == 'panel')
            else:
                if not args.no_browser:
                    _open(server.url)
                _wait_for_signal()
        return 0
    finally:
        stop()
