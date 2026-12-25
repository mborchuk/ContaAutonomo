"""What the desktop window does with an address or a response (desktop/pages.py)."""
import pytest

from desktop import pages

APP = 'http://127.0.0.1:47115'


@pytest.mark.parametrize('url, place', [
    (APP + '/invoice/1?x=1#banks', 'app'),
    ('about:blank', 'app'),
    ('blob:' + APP + '/0f3c', 'app'),
    ('blob:https://example.com/0f3c', 'block'),
    ('http://127.0.0.1:5000/', 'outside'),              # another program
    ('http://localhost:47115/', 'outside'),
    ('https://127.0.0.1:47115/', 'outside'),
    ('http://127.0.0.1:47115@example.com/', 'outside'),  # not this computer
    ('https://github.com/mborchuk/ContaAutonomo', 'outside'),
    ('mailto:client@example.com', 'outside'),
    ('file:///etc/passwd', 'block'),
    ('javascript:alert(1)', 'block'),
    ('x-apple.systempreferences:com.apple.preference', 'block'),
    ('http://127.0.0.1:port/', 'block'),
    ('', 'block'),
    (None, 'block'),
])
def test_where_a_link_goes(url, place):
    assert pages.where(url, APP) == place


@pytest.mark.parametrize('disposition, expected', [
    ('attachment; filename="report.pdf"', True),
    ('Attachment', True),
    ('inline', False),
    ('inline; filename="attachment.pdf"', False),
    ('', False),
    (None, False),
])
def test_is_attachment(disposition, expected):
    assert pages.is_attachment(disposition) is expected


@pytest.mark.parametrize('suggested, name', [
    ('Factura 2026-001.pdf', 'Factura 2026-001.pdf'),
    ('../../.ssh/config', 'config'),
    ('C:\\temp\\a.csv', 'a.csv'),
    ('.hidden', 'hidden'),
    ('', 'download'),
    (None, 'download'),
])
def test_file_name(suggested, name):
    assert pages.file_name(suggested) == name


def test_file_name_gets_the_ending_of_its_type():
    assert pages.file_name('preview', 'application/pdf') == 'preview.pdf'
    assert pages.file_name('303.txt', 'application/pdf') == '303.txt'
    assert pages.file_name('data', 'application/x-unknown') == 'data'
