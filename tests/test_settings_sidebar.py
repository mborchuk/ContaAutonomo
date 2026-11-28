"""Settings page: its sections replace the main menu in the sidebar, and a Save
button replaces the Settings item in the sidebar footer.

The button submits the form of the section on screen (its `form` attribute,
set by the page script); sections without one form save item by item. After a
save the page returns to the section that was saved.
"""
import re

import pytest


def _login(client):
    with client.session_transaction() as sess:
        sess['authenticated'] = True


def _settings_html(client):
    _login(client)
    resp = client.get('/settings')
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


def _between(html, start, end):
    a = html.index(start)
    return html[a:html.index(end, a)]


def test_sidebar_lists_settings_sections_instead_of_the_main_menu(loaded_modules, client):
    html = _settings_html(client)
    assert 'aria-label="Primary"' not in html
    nav = _between(html, 'aria-label="Settings sections"', '</nav>')
    assert 'class="side-link side-back"' in nav and '>Main menu<' in nav
    links = re.findall(r'data-tab-link="([^"]+)"', nav)
    assert links[:8] == ['general', 'business', 'customers', 'contractors', 'banks',
                         'defaults', 'modules', 'security']
    assert 'mod_reports' in links                  # a module's own settings tab
    for tab in links:
        assert f'id="{tab}" class="tab-content' in html


def test_every_module_section_with_a_form_has_the_id_save_targets(loaded_modules, client):
    html = _settings_html(client)
    nav = _between(html, 'aria-label="Settings sections"', '</nav>')
    for tab in re.findall(r'data-tab-link="(mod_[^"]+)"', nav):
        assert f'id="settings-form-{tab}" data-settings-form' in html
    for tab in ('general', 'business', 'defaults'):
        assert f'id="settings-form-{tab}" data-settings-form' in html


def test_save_replaces_the_settings_item_in_the_footer(loaded_modules, client):
    footer = _between(_settings_html(client), 'class="sidebar-footer"', '</aside>')
    assert 'id="settings-save"' in footer
    assert 'form="settings-form-general"' in footer   # General is on screen first
    assert 'href="/settings"' not in footer
    assert 'id="theme-toggle"' in footer and 'action="/logout"' in footer


def test_other_pages_keep_the_main_menu_and_the_settings_item(loaded_modules, client):
    _login(client)
    html = client.get('/invoices').get_data(as_text=True)
    assert 'aria-label="Primary"' in html and 'Settings sections' not in html
    footer = _between(html, 'class="sidebar-footer"', '</aside>')
    assert 'href="/settings"' in footer and 'id="settings-save"' not in footer


@pytest.mark.parametrize('tab, anchor', [
    ('business', '#business'),
    ('defaults', '#defaults'),
    ('reports', '#mod_reports'),
    ('<script>', ''),
])
def test_saving_returns_to_the_saved_section(app, loaded_modules, client, tab, anchor):
    _login(client)
    resp = client.post('/settings', data={'_settings_tab': tab, 'business_name': 'ACME'})
    assert resp.status_code == 302
    assert resp.headers['Location'].endswith('/settings' + anchor)


def test_section_anchor_rules():
    from contaautonomo.routes.settings import _section_anchor
    assert _section_anchor('general') == 'general'
    assert _section_anchor('ai_agent') == 'mod_ai_agent'
    assert _section_anchor('') is None
    assert _section_anchor('a' * 65) is None
    assert _section_anchor('x y') is None
