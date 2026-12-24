"""TRUSTED_HOSTS: the app answers only to the host names it is given, so a
website cannot reach it under a name of its own (DNS rebinding)."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOREIGN = 'http://evil.example:5000'


@pytest.fixture
def restricted(app, monkeypatch):
    monkeypatch.setitem(app.config, 'TRUSTED_HOSTS', ['127.0.0.1', 'localhost', 'conta.test'])
    return app.test_client()


@pytest.mark.parametrize('path', ['/health', '/auth/setup', '/setup', '/auth/login', '/',
                                  '/static/css/app.css', '/no-such-page'])
def test_foreign_host_is_refused(restricted, path):
    r = restricted.get(path, base_url=FOREIGN)
    assert r.status_code == 400
    assert 'Set-Cookie' not in r.headers and b'csrf' not in r.data


def test_foreign_host_cannot_post(restricted):
    r = restricted.post('/setup', base_url=FOREIGN, data={'password': 'a-long-password'})
    assert r.status_code == 400


@pytest.mark.parametrize('base', ['http://127.0.0.1:47115', 'http://localhost:5000',
                                  'http://conta.test', 'https://CONTA.test:8443'])
def test_own_names_work_on_any_port(restricted, base):
    assert restricted.get('/health', base_url=base).status_code == 200


def test_any_name_works_when_not_set(client):
    assert client.get('/health', base_url=FOREIGN).status_code == 200


@pytest.mark.parametrize('value,expected', [
    ('', 'None'),
    (' , ', 'None'),
    ('Conta.test, 192.0.2.7', "['127.0.0.1', 'localhost', 'conta.test', '192.0.2.7']"),
])
def test_variable_is_read(value, expected, tmp_path):
    env = dict(os.environ, TRUSTED_HOSTS=value, FLASK_DEBUG='1',
               DATABASE_URL='sqlite:///:memory:', CONTAAUTONOMO_DATA_DIR=str(tmp_path))
    out = subprocess.run(
        [sys.executable, '-c',
         'from contaautonomo.web import app; print(app.config["TRUSTED_HOSTS"])'],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert out.stdout.strip().splitlines()[-1] == expected, out.stderr[-2000:]
