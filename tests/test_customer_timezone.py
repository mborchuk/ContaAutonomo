"""A time zone per customer: saved from the customer form (only a real IANA
name), shown on the customer, returned by ledger.list_customers, and used by
the Calendar for clocks and for the times of events about the customer
(synthetic data)."""
from datetime import date, datetime, timezone

import pytest

from contaautonomo.utils import timezones as tz


@pytest.fixture
def owner(loaded_modules, client):
    # Modules load before the first request: Flask refuses blueprints after it.
    with client.session_transaction() as sess:
        sess['authenticated'] = True
    return client


def _customer(name, zone=None):
    from contaautonomo.app import Customer, db
    c = Customer(name=name, tax_type='non_eu', timezone=zone)
    db.session.add(c)
    db.session.commit()
    return c


# --- Helper -----------------------------------------------------------------------

@pytest.mark.parametrize('name, kept', [('America/New_York', 'America/New_York'),
                                        ('  Asia/Tokyo ', 'Asia/Tokyo'), ('Nowhere', None),
                                        ('/etc/passwd', None), ('../x', None), ('', None),
                                        (None, None), ('A/' + 'b' * 80, None)])
def test_only_real_zone_names_are_kept(name, kept):
    assert tz.clean_zone(name) == kept


def test_local_now_has_the_time_and_offset():
    now = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    assert tz.local_now('America/New_York', now) == ('Sat 05:00', 'UTC-05:00')
    assert tz.local_now('Asia/Kolkata', now) == ('Sat 15:30', 'UTC+05:30')
    assert tz.local_now('Nowhere', now) is None


# --- Customer form and page -------------------------------------------------------

def test_the_form_saves_a_real_zone_and_refuses_another(owner, app):
    from contaautonomo.app import Customer, db
    owner.post('/customers/create', data={'name': 'Zone Test Inc', 'tax_type': 'non_eu',
                                          'timezone': 'America/New_York'})
    customer = Customer.query.filter_by(name='Zone Test Inc').one()
    assert customer.timezone == 'America/New_York'
    html = owner.get(f'/customers/{customer.id}').get_data(as_text=True)
    assert 'America/New_York — now' in html and 'UTC-0' in html
    form = owner.get(f'/customers/{customer.id}/edit').get_data(as_text=True)
    assert 'value="America/New_York"' in form and '<option value="Asia/Tokyo">' in form
    response = owner.post(f'/customers/{customer.id}/edit', follow_redirects=True,
                          data={'name': 'Zone Test Inc', 'tax_type': 'non_eu',
                                'timezone': 'Mars/Olympus'})
    assert 'is not a time zone' in response.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(Customer, customer.id).timezone is None


def test_list_customers_returns_the_zone(loaded_modules, app):
    _customer('Zone List SL', 'Europe/London')
    rows = loaded_modules.functions.call('ledger.list_customers')['data']
    assert {'name': 'Zone List SL', 'timezone': 'Europe/London'}.items() <= next(
        r for r in rows if r['name'] == 'Zone List SL').items()


# --- Calendar ---------------------------------------------------------------------

def test_each_customer_zone_gets_a_clock(loaded_modules, app, owner):
    calendar = loaded_modules.modules['calendar']
    _customer('Clock One LLC', 'America/Chicago')
    _customer('Clock Two LLC', 'America/Chicago')
    _customer('Clock Home SL', 'Europe/Madrid')        # the owner's zone: no extra clock
    _customer('Clock Same GmbH', 'Europe/Berlin')      # same time as Madrid now: no clock
    now = datetime(2026, 11, 28, 10, 0, tzinfo=timezone.utc)
    clocks = calendar.customer_clocks(now, calendar.zones(), calendar.customers())
    chicago = next(c for c in clocks if c[0] == 'Chicago')
    assert chicago[1:3] == ('Sat 04:00', 'UTC-0600')
    assert {'Clock One LLC', 'Clock Two LLC'} <= set(chicago[3])
    assert not {'Madrid', 'Berlin'} & {c[0] for c in clocks}
    html = owner.get('/calendar/').get_data(as_text=True)
    assert '👤 <strong>Chicago</strong>' in html
    assert calendar.customer_clocks(now, dict(calendar.zones(), customer_clocks=False),
                                    calendar.customers()) == []


def test_an_event_about_a_customer_is_read_in_their_zone(loaded_modules, app, monkeypatch):
    calendar = loaded_modules.modules['calendar']
    client = _customer('Meeting Corp', 'America/New_York')
    monkeypatch.setattr(calendar, 'sources', lambda: [
        {'id': 'm', 'name': 'Meetings', 'module_id': 'x', 'action': lambda date_from, date_to: [
            {'id': '1', 'title': 'Call', 'start': datetime(2031, 5, 5, 10, 0),
             'customer_id': client.id},
            {'id': '2', 'title': 'Own zone wins', 'start': datetime(2031, 5, 5, 10, 0),
             'tz': 'Asia/Tokyo', 'customer_id': client.id}]}])
    events, _failed = calendar.collect(date(2031, 5, 1), date(2031, 5, 31))
    call = next(e for e in events if e['title'] == 'Call')
    assert call['zone'] == 'America/New_York' and call['customer_id'] == client.id
    home = calendar._home()
    assert ('Meeting Corp', '10:00') in [(label, t[:5]) for label, t in ev_times(call, home)]
    assert next(e for e in events if e['title'] == 'Own zone wins')['zone'] == 'Asia/Tokyo'


def ev_times(event, home):
    from modules.calendar import events as ev
    return ev.times(event, home)


def test_invoices_due_name_their_customer(loaded_modules, app):
    from contaautonomo.app import Invoice, db
    client = _customer('Due Corp', 'America/New_York')
    db.session.add(Invoice(invoice_number='TZ-1', client_name='Due Corp', customer_id=client.id,
                           amount_usd=0.0, amount_eur=1.0, exchange_rate=1.0, currency='EUR',
                           invoice_date=date(2031, 5, 1), due_date=date(2031, 5, 20),
                           status='issued'))
    db.session.commit()
    items = loaded_modules.modules['calendar'].invoices_due(date(2031, 5, 1), date(2031, 5, 31))
    item = next(i for i in items if i['title'] == 'Invoice TZ-1 due')
    assert item['customer_id'] == client.id and 'Due Corp' not in item['title']
