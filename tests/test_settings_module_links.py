"""Links into a module's Settings section use its section id, `mod_<tab id>`
(settings.html); `#<tab id>` alone opens nothing since #209."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
LINK = re.compile(r"""(?:url_for\('settings'\)\s*\}\}|url_for\('settings'\)\s*\+\s*')#([a-z_]+)""")
CORE_SECTIONS = {'general', 'business', 'customers', 'contractors', 'banks', 'defaults',
                 'modules', 'security'}


def test_every_settings_link_names_a_section_that_exists():
    tabs = set()
    for index in (ROOT / 'modules').glob('*/index.py'):
        match = re.search(r"def settings_tab\(self\):\s+return \{'id': '([a-z_]+)'",
                          index.read_text(encoding='utf-8'))
        if match:
            tabs.add('mod_' + match.group(1))
    wrong = []
    for path in list((ROOT / 'modules').rglob('*.html')) + list((ROOT / 'modules').rglob('*.py')) \
            + list((ROOT / 'contaautonomo').rglob('*.html')) \
            + list((ROOT / 'contaautonomo').rglob('*.py')):
        for anchor in LINK.findall(path.read_text(encoding='utf-8')):
            if anchor not in CORE_SECTIONS | tabs:
                wrong.append(f'{path.relative_to(ROOT)}: #{anchor}')
    assert tabs and wrong == []
