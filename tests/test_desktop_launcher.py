"""The desktop launcher (desktop/launcher.py): data folder, secret key, one
copy at a time, port choice, and a real start and stop of `python -m
desktop.main --headless`. The macOS Dock part (desktop/macos.py) needs a
screen session and is not imported here."""
import logging
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest

from desktop import launcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
posix_paths = pytest.mark.skipif(os.name == 'nt', reason='macOS and Linux paths')


# --- Data folder ------------------------------------------------------------- #

@posix_paths
def test_default_data_dir_macos():
    assert launcher.default_data_dir('darwin', {}, '/Users/u') == \
        '/Users/u/Library/Application Support/ContaAutonomo'


def test_default_data_dir_windows_uses_appdata():
    path = launcher.default_data_dir('win32', {'APPDATA': r'C:\Users\u\AppData\Roaming'},
                                     r'C:\Users\u')
    assert path == os.path.join(r'C:\Users\u\AppData\Roaming', 'ContaAutonomo')


@posix_paths
def test_default_data_dir_linux_follows_xdg():
    assert launcher.default_data_dir('linux', {}, '/home/u') == \
        '/home/u/.local/share/contaautonomo'
    assert launcher.default_data_dir('linux', {'XDG_DATA_HOME': '/data'}, '/home/u') == \
        '/data/contaautonomo'


def test_data_dir_variable_wins(tmp_path):
    assert launcher.data_dir({'CONTAAUTONOMO_DATA_DIR': str(tmp_path)}) == str(tmp_path)


# --- Secret key -------------------------------------------------------------- #

def test_secret_key_is_made_once_owner_only(tmp_path):
    instance = tmp_path / 'instance'
    key = launcher.ensure_secret_key(str(instance))
    path = instance / launcher.SECRET_KEY_FILE
    assert len(key) == 64
    if os.name != 'nt':
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert launcher.ensure_secret_key(str(instance)) == key


def test_short_secret_key_is_refused(tmp_path):
    (tmp_path / launcher.SECRET_KEY_FILE).write_text('short\n')
    with pytest.raises(RuntimeError):
        launcher.ensure_secret_key(str(tmp_path))


def test_prepare_environment_keeps_values_already_set(tmp_path):
    env = {'SECRET_KEY': 'k' * 40, 'FLASK_DEBUG': '1', 'FLASK_ENV': 'development',
           'TRUSTED_HOSTS': 'conta.test'}
    instance = launcher.prepare_environment(str(tmp_path), env)
    assert env['SECRET_KEY'] == 'k' * 40
    assert env['TRUSTED_HOSTS'] == 'conta.test'
    assert env['CONTAAUTONOMO_DATA_DIR'] == str(tmp_path)
    assert env['FLASK_DEBUG'] == '0' and 'FLASK_ENV' not in env
    assert not os.path.exists(os.path.join(instance, launcher.SECRET_KEY_FILE))


def test_prepare_environment_makes_the_key(tmp_path):
    env = {}
    launcher.prepare_environment(str(tmp_path), env)
    assert len(env['SECRET_KEY']) == 64
    assert env['TRUSTED_HOSTS'] == '127.0.0.1,localhost'


# --- Settings file and PATH --------------------------------------------------- #

def test_settings_file_is_created_with_examples(tmp_path):
    assert launcher.load_env_file(str(tmp_path), {}) == []
    path = tmp_path / launcher.ENV_FILE
    assert '# AI_PARSER_ALLOW_CLI=1' in path.read_text(encoding='utf-8')
    if os.name != 'nt':
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_settings_file_lines(tmp_path):
    (tmp_path / launcher.ENV_FILE).write_text(
        '# a comment\n'
        '\n'
        'AI_PARSER_ALLOW_CLI=1\n'
        'export QUOTED="two words"\n'
        "SINGLE='x=y'\n"
        'HOME_PATH=~/bin/tool\n'
        'ALREADY=from-file\n'
        'CONTAAUTONOMO_DATA_DIR=/elsewhere\n'
        'not a setting\n'
        '1BAD=x\n', encoding='utf-8')
    env = {'ALREADY': 'from-environment'}
    names = launcher.load_env_file(str(tmp_path), env)
    assert sorted(names) == ['AI_PARSER_ALLOW_CLI', 'HOME_PATH', 'QUOTED', 'SINGLE']
    assert env['AI_PARSER_ALLOW_CLI'] == '1'
    assert env['QUOTED'] == 'two words'
    assert env['SINGLE'] == 'x=y'
    assert env['HOME_PATH'] == os.path.expanduser('~/bin/tool')
    assert env['ALREADY'] == 'from-environment'
    assert 'CONTAAUTONOMO_DATA_DIR' not in env


@posix_paths
@pytest.mark.parametrize('platform', ['darwin', 'linux'])
def test_extend_path_adds_user_program_folders(tmp_path, platform):
    (tmp_path / '.local' / 'bin').mkdir(parents=True)
    env = {'PATH': '/usr/bin:/bin'}
    launcher.extend_path(env, platform, str(tmp_path))
    parts = env['PATH'].split(os.pathsep)
    assert parts[:2] == ['/usr/bin', '/bin']
    assert str(tmp_path / '.local' / 'bin') in parts
    launcher.extend_path(env, platform, str(tmp_path))
    assert env['PATH'].split(os.pathsep).count(str(tmp_path / '.local' / 'bin')) == 1


def test_extend_path_leaves_windows_alone(tmp_path):
    env = {'PATH': '/usr/bin'}
    launcher.extend_path(env, 'win32', str(tmp_path))
    assert env == {'PATH': '/usr/bin'}


# --- One copy at a time ------------------------------------------------------- #

def test_second_copy_finds_the_first(tmp_path):
    first, second = launcher.SingleInstance(str(tmp_path)), launcher.SingleInstance(str(tmp_path))
    assert first.acquire()
    first.publish('http://127.0.0.1:47115')
    assert not second.acquire()
    assert second.running_url() == 'http://127.0.0.1:47115'
    first.release()
    assert second.running_url() is None
    assert second.acquire()
    second.release()


def test_second_launch_asks_for_the_window(tmp_path):
    first, second = launcher.SingleInstance(str(tmp_path)), launcher.SingleInstance(str(tmp_path))
    (tmp_path / launcher.SHOW_FILE).touch()      # left by a launch nobody answered
    assert first.acquire() and not first.show_asked()
    assert not second.ask_to_show(timeout=0.2)   # nobody answers: the browser is opened
    assert not first.show_asked()                # and the request does not stay
    answers = []

    def window():
        while not answers:
            if first.show_asked():
                answers.append(True)
            time.sleep(0.05)
    thread = threading.Thread(target=window, daemon=True)
    thread.start()
    assert second.ask_to_show(timeout=10)
    thread.join(10)
    first.release()


# --- The window on Linux ------------------------------------------------------ #

def test_window_check(monkeypatch):
    calls = []

    def run(command, **_):
        calls.append(command)
        return subprocess.CompletedProcess(command, *answer)
    answer = (0, 'panel\nwindow\n', '')
    monkeypatch.setattr(launcher.subprocess, 'run', run)
    monkeypatch.setattr(launcher.sys, 'platform', 'win32')
    assert launcher._window_check() == 'window' and not calls
    monkeypatch.setattr(launcher.sys, 'platform', 'linux')
    assert launcher._window_check() == 'window'
    assert calls == [[sys.executable, '-m', 'desktop.main', '--check-window']]
    answer = (-6, 'panel\n', 'Could not initialize GLX')      # the web engine died
    assert launcher._window_check() == 'panel'
    answer = (-6, '', 'no Qt platform plugin could be initialized')
    assert launcher._window_check() == ''


def test_started_programs_do_not_get_the_library_path(monkeypatch):
    env = {'LD_LIBRARY_PATH': '/opt/contaautonomo/_internal'}
    launcher.restore_library_path(env)
    assert env                              # not the packaged program
    monkeypatch.setattr(launcher.sys, 'platform', 'linux')
    monkeypatch.setattr(launcher.sys, 'frozen', True, raising=False)
    launcher.restore_library_path(env)
    assert env == {}
    env = {'LD_LIBRARY_PATH': '/opt/contaautonomo/_internal', 'LD_LIBRARY_PATH_ORIG': '/mine'}
    launcher.restore_library_path(env)
    assert env == {'LD_LIBRARY_PATH': '/mine'}


# --- Port --------------------------------------------------------------------- #

def test_pick_port_prefers_the_given_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        free = s.getsockname()[1]
    assert launcher.pick_port(free) == free


def test_pick_port_falls_back_when_taken():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        s.listen()
        taken = s.getsockname()[1]
        port = launcher.pick_port(taken)
    assert port != taken and port > 0


@pytest.mark.skipif(os.name == 'nt', reason='SO_REUSEADDR is not used on Windows')
def test_pick_port_keeps_the_port_after_a_quick_restart():
    # A server that closes a connection first leaves its port in TIME_WAIT.
    # It sets SO_REUSEADDR as waitress does: Linux needs it on both sockets.
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        server.listen()
        port = server.getsockname()[1]
        client = socket.create_connection(('127.0.0.1', port))
        conn, _ = server.accept()
        conn.close()
        assert client.recv(1) == b''
        client.close()
    assert launcher.pick_port(port) == port


# --- A failed start ----------------------------------------------------------- #

def test_failed_start_is_logged_and_reported(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('CONTAAUTONOMO_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('SECRET_KEY', raising=False)
    monkeypatch.setenv('PATH', os.environ['PATH'])     # main() extends it
    (tmp_path / 'instance').mkdir()
    (tmp_path / 'instance' / launcher.SECRET_KEY_FILE).write_text('short\n')
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    try:
        assert launcher.main(['--headless']) == 1
    finally:
        for h in [h for h in root.handlers if h not in handlers]:
            root.removeHandler(h)
            h.close()
        root.setLevel(level)
    log = (tmp_path / 'logs' / 'desktop.log').read_text(encoding='utf-8')
    assert 'does not hold a usable key' in log and 'Traceback' in log
    assert 'does not hold a usable key' in capsys.readouterr().err


# --- A real start and stop ---------------------------------------------------- #

def test_headless_start_serves_and_stops(tmp_path):
    pytest.importorskip('waitress')
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items()
           if k not in ('SECRET_KEY', 'FLASK_DEBUG', 'DATABASE_URL', 'VERIFACTU_KEY',
                        'CREDENTIALS_KEY', 'TRUSTED_HOSTS')}
    env['CONTAAUTONOMO_DATA_DIR'] = str(tmp_path)
    proc = subprocess.Popen([sys.executable, '-m', 'desktop.main', '--headless',
                             '--port', str(port)],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True,
                            # Windows: Ctrl+Break then reaches only this program.
                            creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0))
    try:
        url = proc.stdout.readline().strip()
        assert url == f'http://127.0.0.1:{port}'
        with urllib.request.urlopen(url + '/health', timeout=10) as r:
            assert r.status == 200
        # Another name for this address (DNS rebinding) is refused.
        foreign = urllib.request.Request(url + '/setup', headers={'Host': f'evil.example:{port}'})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(foreign, timeout=10)
        assert refused.value.code == 400
        url_file = tmp_path / 'instance' / launcher.URL_FILE
        assert url_file.read_text().strip() == url
        assert (tmp_path / 'instance' / launcher.SECRET_KEY_FILE).exists()

        # A second launch on the same data does not start a server.
        second = subprocess.run([sys.executable, '-m', 'desktop.main', '--headless'],
                                cwd=ROOT, env=env, capture_output=True, timeout=60)
        assert second.returncode == 0
    finally:
        proc.send_signal(signal.SIGTERM if os.name != 'nt' else signal.CTRL_BREAK_EVENT)
        assert proc.wait(30) == 0
    assert not url_file.exists()
    # Nothing listens any more (connections of the test may still be in
    # TIME_WAIT, so a plain bind would not tell).
    deadline = time.monotonic() + 5
    while True:
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1', port)) != 0:
                break
        assert time.monotonic() < deadline, 'the server still answers'
        time.sleep(0.2)
    log = (tmp_path / 'logs' / 'desktop.log').read_text(encoding='utf-8')
    assert 'is running at' in log and 'stopped' in log
