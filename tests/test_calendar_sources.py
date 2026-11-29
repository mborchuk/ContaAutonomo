"""Calendar sources of the modules: invoices due, recurring drafts, document
expiry and retention, the RETA debit (synthetic data)."""
import json
from datetime import date

import pytest

from modules.calendar import events as ev

FIRST, LAST = date(2031, 3, 1), date(2031, 5, 31)
TODAY = date(2031, 4, 10)


def _usable(items, source='x'):
    return all(ev.clean_event(i, source, 'X') for i in items)


@pytest.fixture
def mm(loaded_modules, app):
    return loaded_modules


def test_every_source_is_listed(mm):
    ids = {s['id'] for s in mm.modules['calendar'].sources()}
    assert {'invoices.due', 'recurring.drafts', 'documents.dates', 'es.reta_payments',
            'es.tax_deadlines'} <= ids


def test_unpaid_invoices_show_on_their_due_date(mm):
    from contaautonomo.app import Invoice, db
    rows = []
    for number, due, status in (('CAL-1', date(2031, 4, 1), 'issued'),     # overdue
                                ('CAL-2', date(2031, 4, 15), 'issued'),    # this week
                                ('CAL-3', date(2031, 5, 30), 'pending'),
                                ('CAL-4', date(2031, 4, 2), 'paid'),
                                ('CAL-5', date(2031, 4, 2), 'draft'),
                                ('CAL-6', date(2031, 7, 1), 'issued')):    # outside
        rows.append(Invoice(invoice_number=number, client_name='Synthetic SL', amount_usd=0.0,
                            amount_eur=100.0, exchange_rate=1.0, currency='EUR',
                            invoice_date=date(2031, 3, 1), due_date=due, status=status))
    db.session.add_all(rows)
    db.session.commit()
    items = mm.modules['calendar'].invoices_due(FIRST, LAST, today=TODAY)
    mine = {i['title']: i for i in items if 'CAL-' in i['title']}
    assert sorted(mine) == ['Invoice CAL-1 due', 'Invoice CAL-2 due', 'Invoice CAL-3 due']
    assert [mine[t]['level'] for t in sorted(mine)] == ['danger', 'warning', 'info']
    assert mine['Invoice CAL-1 due']['url'] == f'/view/{rows[0].id}'
    assert 'Synthetic' not in json.dumps([i['title'] for i in items])   # no customer name
    assert _usable(items)


def test_recurring_templates_show_each_coming_draft(mm):
    from contaautonomo.app import db
    module = mm.modules['recurring_invoices']
    for old in module.RecurringInvoice.query.all():
        old.active = False
    tpl = module.RecurringInvoice(name='Synthetic retainer', client_name='Synthetic SL',
                                  currency='EUR', items_json='[]', cadence='monthly',
                                  next_run_date=date(2031, 3, 31), active=True)
    db.session.add(tpl)
    db.session.commit()
    items = module.calendar_events(FIRST, LAST)
    # The module's own cadence: 31 March -> 30 April -> 30 May (the day stays clamped).
    assert [i['start'] for i in items] == [date(2031, 3, 31), date(2031, 4, 30),
                                           date(2031, 5, 30)]
    assert items[0]['title'] == 'Recurring invoice draft'
    assert 'Synthetic retainer' in items[0]['details'] and _usable(items)
    tpl.active = False
    db.session.commit()
    assert module.calendar_events(FIRST, LAST) == []


def test_documents_show_expiry_and_retention_end(mm):
    from datetime import datetime
    from contaautonomo.app import db
    dm = mm.modules['documents']
    doc = dm.Document(name='Synthetic insurance policy', file_path='_multi_',
                      expiry_date=date(2031, 4, 20), identifier='DOC-2031-9001')
    record = dm.Document(name='Synthetic contract', file_path='_multi_',
                         identifier='DOC-2031-9002', record_declared_at=datetime(2025, 1, 1),
                         retain_until=date(2031, 5, 2))
    db.session.add_all([doc, record])
    db.session.commit()
    try:
        items = {i['id']: i for i in dm.calendar_events(FIRST, LAST, today=TODAY)}
        expiry = items[f'expiry:{doc.id}']
        assert expiry['title'] == 'Document DOC-2031-9001 expires'
        assert expiry['level'] == 'warning' and expiry['url'] == f'/documents/view/{doc.id}'
        assert expiry['details'] == 'Synthetic insurance policy'
        assert items[f'retention:{record.id}']['title'] == 'Retention of DOC-2031-9002 ends'
        assert _usable(items.values())
    finally:
        db.session.delete(doc)
        db.session.delete(record)
        db.session.commit()


def test_reta_debits_on_the_last_working_day_only_with_a_quota(mm):
    from contaautonomo.app import Settings, db
    module = mm.modules['reta_advisor']
    settings = Settings.query.first()
    if settings is None:
        settings = Settings()
        db.session.add(settings)
    settings.social_security_monthly = 0.0
    db.session.commit()
    assert module.calendar_events(FIRST, LAST) == []
    settings.social_security_monthly = 300.0
    db.session.commit()
    try:
        items = module.calendar_events(FIRST, LAST)
        # 31 March 2031 Monday, 30 April Wednesday, 31 May Saturday -> Friday 30 May
        assert [i['start'] for i in items] == [date(2031, 3, 31), date(2031, 4, 30),
                                               date(2031, 5, 30)]
        assert items[0]['title'] == 'Social Security (RETA) quota' and _usable(items)
        assert '300' not in json.dumps([i['title'] for i in items])
    finally:
        settings.social_security_monthly = 0.0
        db.session.commit()


def test_the_page_shows_events_of_every_source(mm, client):
    from contaautonomo.app import Invoice, db
    db.session.add(Invoice(invoice_number='CAL-PAGE', client_name='Synthetic SL',
                           amount_usd=0.0, amount_eur=1.0, exchange_rate=1.0, currency='EUR',
                           invoice_date=date(2031, 4, 1), due_date=date(2031, 4, 22),
                           status='issued'))
    db.session.commit()
    with client.session_transaction() as sess:
        sess['authenticated'] = True
    html = client.get('/calendar/?month=2031-04').get_data(as_text=True)
    assert 'Invoice CAL-PAGE due' in html and 'Invoices due' in html
