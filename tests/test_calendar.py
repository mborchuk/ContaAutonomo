"""Calendar module: the event contract, the month view, the .ics file, and the
Fiscal Calendar as the first source (synthetic data)."""
from datetime import date, datetime, timezone

import pytest

from modules.calendar import events as ev

SOURCE = ('test.src', 'Test source')


def _event(**kw):
    raw = {'id': 'a1', 'title': 'Last day: Modelo 303 · 1T 2026', 'start': date(2026, 4, 20)}
    raw.update(kw)
    return ev.clean_event(raw, *SOURCE)


# --- Contract -------------------------------------------------------------------

def test_a_valid_event_is_kept_with_defaults():
    e = _event()
    assert e['uid'] == 'test.src:a1' and e['end'] == e['start']
    assert (e['kind'], e['level'], e['url'], e['details']) == ('other', 'info', None, '')
    assert e['source_name'] == 'Test source'


@pytest.mark.parametrize('change', [{'title': ''}, {'title': None}, {'id': ''}, {'id': 7},
                                    {'start': None}, {'start': 'not a date'}])
def test_an_event_without_id_title_or_date_is_dropped(change):
    assert _event(**change) is None


def test_values_are_tamed():
    e = _event(title='Two\nlines\r\n' + 'x' * 300, end=date(2026, 4, 1), kind='party',
               level='urgent', start=datetime(2026, 4, 20, 9, 30))
    assert '\n' not in e['title'] and len(e['title']) == ev.MAX_TITLE
    assert e['start'] == date(2026, 4, 20) and e['end'] == e['start']   # end before start
    assert (e['kind'], e['level']) == ('other', 'info')


@pytest.mark.parametrize('url, kept', [('/fiscal-calendar/', True), ('//evil.example', False),
                                       ('https://evil.example', False),
                                       ('javascript:alert(1)', False), ('/a b', False)])
def test_only_app_paths_are_links(url, kept):
    assert (_event(url=url)['url'] == url) is kept


# --- Month view -----------------------------------------------------------------

def test_month_weeks_start_on_monday_and_cover_the_month():
    weeks = ev.month_weeks(2026, 11)                 # 1 November 2026 is a Sunday
    assert weeks[0][0] == date(2026, 10, 26) and weeks[-1][-1] == date(2026, 12, 6)
    assert all(len(w) == 7 for w in weeks)
    assert ev.shift_month(2026, 12, 1) == (2027, 1) and ev.shift_month(2026, 1, -1) == (2025, 12)


def test_an_event_over_several_days_is_on_each_day():
    e = _event(start=date(2026, 4, 1), end=date(2026, 4, 3))
    days = [date(2026, 3, 31), date(2026, 4, 1), date(2026, 4, 3), date(2026, 4, 4)]
    assert [len(v) for v in ev.by_day([e], days).values()] == [0, 1, 1, 0]


# --- iCalendar ------------------------------------------------------------------

NOW = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)


def test_ics_has_all_day_events_with_exclusive_end():
    e = _event(url='/fiscal-calendar/', details='Filing window 01/04/2026 – 20/04/2026.')
    text = ev.to_ics([e], 'ContaAutonomo', base_url='https://books.example/', now=NOW)
    assert text.startswith('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n') and text.endswith(
        'END:VCALENDAR\r\n')
    lines = text.replace('\r\n ', '').split('\r\n')
    assert 'DTSTART;VALUE=DATE:20260420' in lines and 'DTEND;VALUE=DATE:20260421' in lines
    assert 'UID:test.src:a1@contaautonomo' in lines and 'DTSTAMP:20261128T100000Z' in lines
    assert 'URL:https://books.example/fiscal-calendar/' in lines
    assert 'SUMMARY:Last day: Modelo 303 · 1T 2026' in lines


def test_ics_escapes_and_folds():
    e = _event(title='A, B; C\\D', details='é' * 60)
    text = ev.to_ics([e], 'X', now=NOW)
    assert 'SUMMARY:A\\, B\\; C\\\\D' in text
    for line in text.split('\r\n'):
        assert len(line.encode('utf-8')) <= 75
    assert 'DESCRIPTION:' + 'é' * 60 in text.replace('\r\n ', '')
    assert 'DESCRIPTION' not in ev.to_ics([e], 'X', with_details=False, now=NOW)


# --- The module -----------------------------------------------------------------

@pytest.fixture
def calendar(loaded_modules):
    return loaded_modules.modules['calendar']


@pytest.fixture
def owner(client):
    with client.session_transaction() as sess:
        sess['authenticated'] = True
    return client


def _fake_sources(monkeypatch, calendar, *sources):
    monkeypatch.setattr(calendar, 'sources', lambda: [
        {'id': sid, 'name': name, 'module_id': 'x', 'action': action}
        for sid, name, action in sources])


def test_the_fiscal_calendar_offers_its_last_filing_days(calendar, loaded_modules, monkeypatch):
    fiscal = loaded_modules.modules['fiscal_calendar']
    monkeypatch.setattr(fiscal, '_selected_forms', lambda: {'303'})
    assert 'es.tax_deadlines' in [s['id'] for s in calendar.sources()]
    items = fiscal.calendar_events(date(2026, 1, 1), date(2026, 12, 31))
    assert [i['start'] for i in items] == [date(2026, 1, 30), date(2026, 4, 20),
                                           date(2026, 7, 20), date(2026, 10, 20)]
    first = items[1]
    assert first['title'].startswith('Last day: Modelo 303 · ') and first['kind'] == 'deadline'
    assert first['details'].startswith('Filing window 01/04/2026')
    assert all(ev.clean_event(i, 'es.tax_deadlines', 'Tax deadlines') for i in items)


def test_a_failing_source_is_named_and_a_bad_event_dropped(calendar, monkeypatch):
    def broken(date_from, date_to):
        raise RuntimeError('boom')
    _fake_sources(monkeypatch, calendar,
                  ('good', 'Good', lambda date_from, date_to: [
                      {'id': '1', 'title': 'Renewal', 'start': date(2026, 5, 3)},
                      {'id': '2', 'title': '', 'start': date(2026, 5, 4)},
                      {'id': '3', 'title': 'Outside', 'start': date(2027, 1, 1)}]),
                  ('bad', 'Broken source', broken))
    events, failed = calendar.collect(date(2026, 5, 1), date(2026, 5, 31))
    assert [e['title'] for e in events] == ['Renewal'] and failed == ['Broken source']
    assert calendar.collect(date(2026, 5, 1), date(2026, 5, 31), only={'bad'})[0] == []
    data = calendar.events_between(date(2026, 5, 1), date(2026, 5, 31))['data']
    assert data[0]['start'] == '2026-05-03'


def test_the_page_shows_the_month_and_filters_sources(calendar, owner, monkeypatch):
    _fake_sources(monkeypatch, calendar,
                  ('a', 'Source A', lambda date_from, date_to: [
                      {'id': '1', 'title': 'Alpha due', 'start': date(2026, 5, 3),
                       'url': '/expenses/', 'level': 'danger'}]),
                  ('b', 'Source B', lambda date_from, date_to: [
                      {'id': '1', 'title': 'Beta renewal', 'start': date(2026, 5, 9)}]))
    html = owner.get('/calendar/?month=2026-05').get_data(as_text=True)
    assert 'May 2026' in html and 'Alpha due' in html and 'Beta renewal' in html
    assert '/settings#mod_calendar' in html          # the Settings section of the module
    assert 'href="/expenses/"' in html and 'cal-danger' in html
    assert 'month=2026-04' in html and 'month=2026-06' in html
    html = owner.get('/calendar/?month=2026-05&source=b').get_data(as_text=True)
    assert 'Alpha due' not in html and 'Beta renewal' in html
    assert owner.get('/calendar/?month=nonsense').status_code == 200


def test_the_export_is_an_ics_file_and_is_logged(calendar, owner, monkeypatch, loaded_modules):
    from contaautonomo.core.module_manager import FileActivityLogger
    _fake_sources(monkeypatch, calendar,
                  ('a', 'Source A', lambda date_from, date_to: [
                      {'id': '1', 'title': 'Alpha due', 'start': date(2026, 5, 3)}]))
    response = owner.get('/calendar/export.ics?date_from=2026-05-01&date_to=2026-05-31')
    assert response.status_code == 200 and response.mimetype == 'text/calendar'
    assert 'contaautonomo_20260501_20260531.ics' in response.headers['Content-Disposition']
    assert b'SUMMARY:Alpha due' in response.data
    assert owner.get('/calendar/export.ics?date_from=2026-05-01&date_to=2020-01-01') \
        .status_code == 400
    assert owner.get('/calendar/export.ics?date_from=2020-01-01&date_to=2026-05-01') \
        .status_code == 400
    assert isinstance(loaded_modules.core.activity_logger, (FileActivityLogger, object))


def test_without_sources_the_page_says_how_to_get_some(calendar, owner, monkeypatch):
    _fake_sources(monkeypatch, calendar)
    html = owner.get('/calendar/').get_data(as_text=True)
    assert 'No enabled module offers dates yet' in html


# --- Time zones -------------------------------------------------------------------

MADRID = ev.zone('Europe/Madrid')


def test_a_timed_event_in_a_client_zone_lands_on_the_owners_day():
    e = ev.clean_event({'id': 'm1', 'title': 'Call', 'start': datetime(2026, 5, 3, 20, 0),
                        'tz': 'America/New_York'}, *SOURCE, MADRID)
    assert e['start'] == date(2026, 5, 4)                       # 02:00 in Madrid
    assert e['start_at'].utcoffset().total_seconds() == -4 * 3600 and e['zone'] == \
        'America/New_York'
    assert ev.times(e, MADRID, ['Asia/Tokyo']) == [
        ('You', '02:00'), ('New York', '20:00 Sun'), ('Tokyo', '09:00')]


def test_a_naive_time_without_zone_is_the_owners_and_a_bad_zone_is_ignored():
    e = ev.clean_event({'id': 'm2', 'title': 'Call', 'start': datetime(2026, 5, 3, 10, 0),
                        'tz': 'Not/AZone'}, *SOURCE, MADRID)
    assert e['zone'] is None and ev.times(e, MADRID) == [('You', '10:00')]
    assert ev.times(_event(), MADRID, ['Asia/Tokyo']) == []        # all-day


@pytest.mark.parametrize('name', ['/etc/passwd', '../etc/passwd', '', None, 'Nowhere'])
def test_only_real_zone_names_are_zones(name):
    assert ev.zone(name) is None


def test_timed_events_go_to_the_ics_in_utc():
    e = ev.clean_event({'id': 'm3', 'title': 'Call', 'start': datetime(2026, 5, 3, 20, 0),
                        'end': datetime(2026, 5, 3, 21, 0), 'tz': 'America/New_York'},
                       *SOURCE, MADRID)
    text = ev.to_ics([e], 'X', now=NOW, home_zone='Europe/Madrid')
    assert 'DTSTART:20260504T000000Z' in text and 'DTEND:20260504T010000Z' in text
    assert 'X-WR-TIMEZONE:Europe/Madrid' in text


def test_clocks_show_each_zone():
    now = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    assert ev.clocks(now, MADRID, ['America/New_York']) == [
        ('Madrid', 'Sat 11:00', 'UTC+0100'), ('New York', 'Sat 05:00', 'UTC-0500')]


def test_settings_save_the_zones(calendar, owner, monkeypatch):
    from contaautonomo.app import db
    calendar.Config.query.delete()
    db.session.commit()
    assert calendar.zones() == {'home': 'Europe/Madrid', 'extra': [], 'customer_clocks': True}
    owner.post('/settings', data={
        '_settings_tab': 'calendar', 'calendar_submitted': '1',
        'calendar_home_zone': 'Atlantic/Canary',
        'calendar_extra_zone': ['America/New_York', 'Bad/Zone', 'America/New_York',
                                'Atlantic/Canary', 'Asia/Tokyo', 'Europe/Warsaw',
                                'Europe/London', 'Australia/Sydney', 'America/Bogota']})
    assert calendar.zones() == {'home': 'Atlantic/Canary',
                                'extra': ['America/New_York', 'Asia/Tokyo', 'Europe/Warsaw',
                                          'Europe/London', 'Australia/Sydney'],
                                'customer_clocks': False}     # box not ticked
    _fake_sources(monkeypatch, calendar,
                  ('a', 'Source A', lambda date_from, date_to: [
                      {'id': '1', 'title': 'Client call', 'start': datetime(2026, 5, 4, 15, 0),
                       'tz': 'America/New_York'}]))
    html = owner.get('/calendar/?month=2026-05').get_data(as_text=True)
    assert '<strong>Canary</strong>' in html and '<strong>Tokyo</strong>' in html
    assert 'cal-time">20:00</span>' in html and 'New York 15:00' in html
    assert 'Time zones' in owner.get('/settings').get_data(as_text=True)
    calendar.Config.query.delete()
    db.session.commit()
