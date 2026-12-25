"""First-run setup, login and the password change are CSRF-protected: a form
posted from another website (no token) changes nothing, and the pages carry
the token in the form itself, so they work without JavaScript."""
import re

import pytest

TOKEN_FIELD = re.compile(r'<input type="hidden" name="csrf_token" value="([^"]+)">')
PASSWORD = 'synthetic-csrf-pass'


@pytest.fixture
def auth_client(loaded_modules, app, client, tmp_path, monkeypatch):
    from contaautonomo.security.auth import auth_manager

    def reset_counters():
        for limiter in app.extensions.get('limiter', ()):
            limiter.reset()

    monkeypatch.setattr(auth_manager, 'config_file', str(tmp_path / 'auth_config.json'))
    app.config['WTF_CSRF_ENABLED'] = True
    reset_counters()
    yield client
    reset_counters()
    app.config['WTF_CSRF_ENABLED'] = False


def _token(client, path):
    page = client.get(path)
    assert page.status_code == 200
    match = TOKEN_FIELD.search(page.get_data(as_text=True))
    assert match, f'{path} has no CSRF token in its form'
    return match.group(1)


def _signed_in(client):
    with client.session_transaction() as sess:
        return bool(sess.get('authenticated'))


def test_setup_without_token_sets_no_password(auth_client):
    from contaautonomo.security.auth import auth_manager

    resp = auth_client.post('/setup', data={'password': PASSWORD, 'confirm_password': PASSWORD},
                            follow_redirects=True)
    assert auth_manager.is_first_run()
    assert not _signed_in(auth_client)
    assert resp.request.path == '/setup'
    assert 'Session expired or invalid request' in resp.get_data(as_text=True)


def test_setup_with_token_sets_the_password(auth_client):
    from contaautonomo.security.auth import auth_manager

    token = _token(auth_client, '/setup')
    auth_client.post('/setup', data={'password': PASSWORD, 'confirm_password': PASSWORD,
                                     'csrf_token': token})
    assert not auth_manager.is_first_run()
    assert _signed_in(auth_client)


def test_login_without_token_does_not_sign_in(auth_client):
    from contaautonomo.security.auth import auth_manager

    auth_manager.setup_password(PASSWORD)
    resp = auth_client.post('/login', data={'password': PASSWORD}, follow_redirects=True)
    assert not _signed_in(auth_client)
    assert resp.request.path == '/login'
    assert 'Session expired or invalid request' in resp.get_data(as_text=True)


def test_login_with_token_signs_in(auth_client):
    from contaautonomo.security.auth import auth_manager

    auth_manager.setup_password(PASSWORD)
    token = _token(auth_client, '/login')
    auth_client.post('/login', data={'password': PASSWORD, 'csrf_token': token})
    assert _signed_in(auth_client)


def test_password_change_without_token_changes_nothing(auth_client):
    from contaautonomo.security.auth import auth_manager

    auth_manager.setup_password(PASSWORD)
    with auth_client.session_transaction() as sess:
        sess['authenticated'] = True
    auth_client.post('/security', data={'action': 'change_password',
                                        'current_password': PASSWORD,
                                        'new_password': 'synthetic-new-pass',
                                        'confirm_password': 'synthetic-new-pass'})
    assert auth_manager.verify_password(PASSWORD)


@pytest.mark.parametrize('path', ['/security', '/settings'])
def test_password_change_forms_carry_the_token(auth_client, path):
    from contaautonomo.security.auth import auth_manager

    auth_manager.setup_password(PASSWORD)
    with auth_client.session_transaction() as sess:
        sess['authenticated'] = True
    html = auth_client.get(path).get_data(as_text=True)
    form = html[html.index('action="/security"'):]
    assert TOKEN_FIELD.search(form[:form.index('</form>')])


def test_pages_do_not_claim_the_password_encrypts_the_data(auth_client):
    pages = {'/setup': auth_client.get('/setup').get_data(as_text=True)}
    token = _token(auth_client, '/setup')
    auth_client.post('/setup', data={'password': PASSWORD, 'confirm_password': PASSWORD,
                                     'csrf_token': token})
    for path in ('/security', '/settings'):
        pages[path] = auth_client.get(path, follow_redirects=True).get_data(as_text=True)
    for path, page in pages.items():
        text = ' '.join(page.split())
        assert 'Your password protects the login to the app. It does not encrypt the database' \
            in text, path
        assert 'password encrypts' not in text and 'used to encrypt' not in text, path
