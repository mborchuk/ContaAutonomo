"""Calendar subscription link: shown once, stored as a fingerprint, read
without login by the token, titles only unless allowed, renewed or turned off
(synthetic data)."""
import re
from datetime import date, timedelta

import pytest


@pytest.fixture
def calendar(loaded_modules, app, monkeypatch):
    from contaautonomo.app import db
    module = loaded_modules.modules['calendar']
    day = date.today() + timedelta(days=3)
    monkeypatch.setattr(module, 'sources', lambda: [
        {'id': 'a', 'name': 'Source A', 'module_id': 'x', 'action': lambda date_from, date_to: [
            {'id': '1', 'title': 'Alpha renewal', 'start': day, 'details': 'Secret-ish detail'}]},
        {'id': 'b', 'name': 'Source B', 'module_id': 'x', 'action': lambda date_from, date_to: [
            {'id': '1', 'title': 'Beta due', 'start': day}]}])
    module.Config.query.delete()
    db.session.commit()
    yield module
    module.Config.query.delete()
    db.session.commit()


@pytest.fixture
def owner(client):
    with client.session_transaction() as sess:
        sess['authenticated'] = True
    return client


def _new_link(owner, **form):
    html = owner.post('/calendar/feed/new', data=form).get_data(as_text=True)
    match = re.search(r'value="(http[^"]+/calendar/feed/([A-Za-z0-9_-]+)\.ics)"', html)
    assert match, 'the link is shown once'
    return match.group(1), match.group(2), html


def test_the_link_is_shown_once_and_only_its_fingerprint_is_kept(calendar, owner):
    assert calendar.feed() is None
    link, token, html = _new_link(owner)
    assert 'shown only this once' in html
    stored = calendar.Config.query.filter_by(key='feed').one().value
    assert token not in stored and calendar.feed()['hash'] in stored
    page = owner.get('/calendar/').get_data(as_text=True)
    assert token not in page and 'No calendar has read it yet' in page


def test_a_calendar_reads_it_without_login_titles_only(calendar, owner, app):
    _link, token, _html = _new_link(owner)
    anonymous = app.test_client()
    response = anonymous.get(f'/calendar/feed/{token}.ics')
    assert response.status_code == 200 and response.mimetype == 'text/calendar'
    assert b'SUMMARY:Alpha renewal' in response.data and b'SUMMARY:Beta due' in response.data
    assert b'DESCRIPTION' not in response.data
    assert response.headers['Cache-Control'] == 'private, max-age=900'
    assert 'noindex' in response.headers['X-Robots-Tag']
    assert calendar.feed()['last_read']


def test_details_and_sources_as_chosen(calendar, owner, app):
    _link, token, _html = _new_link(owner, details='1', source=['a'])
    data = app.test_client().get(f'/calendar/feed/{token}.ics').data
    assert b'DESCRIPTION:Secret-ish detail' in data and b'Beta due' not in data


@pytest.mark.parametrize('token', ['nope', 'x' * 43, 'a.b' * 15, 'A' * 200])
def test_a_wrong_token_is_not_found(calendar, owner, app, token):
    _new_link(owner)
    assert app.test_client().get(f'/calendar/feed/{token}.ics').status_code == 404


def test_a_path_is_never_a_token(calendar, owner, app):
    _new_link(owner)
    response = app.test_client().get('/calendar/feed/../../etc/passwd.ics')
    assert response.status_code != 200 and b'VCALENDAR' not in response.data


def test_renewing_or_turning_off_stops_the_old_link(calendar, owner, app):
    _link, old, _html = _new_link(owner)
    _link, new, _html = _new_link(owner)
    anonymous = app.test_client()
    assert anonymous.get(f'/calendar/feed/{old}.ics').status_code == 404
    assert anonymous.get(f'/calendar/feed/{new}.ics').status_code == 200
    owner.post('/calendar/feed/off')
    assert calendar.feed() is None
    assert anonymous.get(f'/calendar/feed/{new}.ics').status_code == 404


def test_without_a_link_nothing_is_served(calendar, app):
    assert app.test_client().get('/calendar/feed/' + 'A' * 43 + '.ics').status_code == 404


def test_making_a_link_needs_login(calendar, app):
    response = app.test_client().post('/calendar/feed/new')
    assert response.status_code in (302, 401) and calendar.feed() is None
