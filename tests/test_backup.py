"""Backups run unattended with the default settings, and restore round-trips.

All data is synthetic; files are written under pytest's tmp_path only.
"""
import os
import stat
from datetime import date, datetime, timedelta

import pytest


@pytest.fixture
def bk(loaded_modules, tmp_path, monkeypatch):
    """The backup module, isolated to tmp_path, with default configuration."""
    from contaautonomo.app import Settings, db
    from contaautonomo.core.module_manager import CoreServices

    module = loaded_modules.modules['backup']
    root = tmp_path / 'app_root'
    root.mkdir()
    monkeypatch.setattr(CoreServices, 'app_path', property(lambda self: str(root)))
    monkeypatch.setitem(module.core.app.config, 'BACKUP_KEY_FILE',
                        str(tmp_path / 'instance' / 'backup.key'))
    monkeypatch.delenv('BACKUP_KEY', raising=False)

    module.BackupConfig.query.delete()
    db.session.commit()
    cfg = module._get_config()  # fresh row with the defaults
    cfg.backup_path = str(tmp_path / 'backups')
    if not Settings.query.first():
        db.session.add(Settings())
    db.session.commit()
    return module


def _backups(module):
    return sorted(p.name for p in module._backup_dir().iterdir())


def test_backup_module_enabled_by_default(loaded_modules):
    mm = loaded_modules
    model = mm._get_module_enabled_model()
    assert model.query.filter_by(module_id='backup').first() is None
    assert mm.is_enabled('backup')
    assert 'backup' in mm.modules
    assert not mm.is_enabled('tax_poland')


def test_disabling_a_default_enabled_module_persists(loaded_modules):
    from contaautonomo.app import db

    mm = loaded_modules
    model = mm._get_module_enabled_model()
    module = mm.modules['backup']
    try:
        mm.disable_module('backup')
        assert mm.is_enabled('backup') is False
    finally:
        model.query.filter_by(module_id='backup').delete()
        db.session.commit()
        mm.modules['backup'] = module


def test_defaults_encrypt_with_backup_key_and_auto_backup_on(bk):
    cfg = bk._get_config()
    assert cfg.encrypt_method == 'key'
    assert cfg.auto_backup_enabled is True and cfg.daily_backup_retention_count == 4


def test_scheduled_backup_runs_with_defaults(bk, tmp_path):
    bk._scheduled_backup()

    files = _backups(bk)
    assert len(files) == 1 and files[0].endswith('.zip.enc')
    key_file = tmp_path / 'instance' / 'backup.key'
    if os.name != 'nt':             # Windows: the user's folder is private
        assert stat.S_IMODE(key_file.stat().st_mode) == 0o600
    raw = (bk._backup_dir() / files[0]).read_bytes()
    assert bk._decrypt_bytes(raw, key_file.read_text().strip())[:2] == b'PK'


def test_backup_key_from_environment(bk, tmp_path, monkeypatch):
    monkeypatch.setenv('BACKUP_KEY', 'synthetic-env-key')
    assert bk._backup_key() == 'synthetic-env-key'
    assert not (tmp_path / 'instance' / 'backup.key').exists()


def test_legacy_app_password_config_switches_to_key(bk):
    from contaautonomo.app import db

    cfg = bk._get_config()
    cfg.encrypt_method = 'app_password'
    db.session.commit()
    bk.on_enable()
    assert bk._get_config().encrypt_method == 'key'


def test_restore_round_trip_database_and_files(bk):
    from contaautonomo.app import Customer, Invoice, db
    from modules.backup.index import FILE_FOLDERS

    root = bk.core.app_path
    db.session.add(Customer(name='ACME Synthetic SL'))
    db.session.add(Invoice(invoice_number='2026/0001', client_name='ACME Synthetic SL',
                           amount_usd=100, amount_eur=100, exchange_rate=1,
                           invoice_date=date(2026, 1, 15), status='issued',
                           series='2026', sequence_number=1, snap_vat_rate=21.0))
    db.session.commit()
    for folder in FILE_FOLDERS:
        os.makedirs(os.path.join(root, folder))
        with open(os.path.join(root, folder, 'synthetic.txt'), 'w') as f:
            f.write(folder)

    ok, filename = bk._create_full_backup(password=bk._backup_key())
    assert ok, filename

    Invoice.query.delete()
    Customer.query.delete()
    db.session.commit()
    for folder in FILE_FOLDERS:
        os.remove(os.path.join(root, folder, 'synthetic.txt'))

    ok, msg = bk._restore_full_backup(filename, bk._decryption_candidates())
    assert ok, msg
    db.session.expire_all()
    inv = Invoice.query.one()
    assert (inv.invoice_number, inv.series, inv.snap_vat_rate) == ('2026/0001', '2026', 21.0)
    assert Customer.query.one().name == 'ACME Synthetic SL'
    for folder in FILE_FOLDERS:
        with open(os.path.join(root, folder, 'synthetic.txt')) as f:
            assert f.read() == folder


def test_restore_legacy_app_password_backup_with_login_password(bk, tmp_path, monkeypatch):
    """Backups made with the old 'app_password' method restore when the owner
    types the login password; no key is kept in the session any more."""
    from contaautonomo.security.auth import auth_manager

    monkeypatch.setattr(auth_manager, 'config_file', str(tmp_path / 'auth_config.json'))
    auth_manager.setup_password('synthetic-login-pass')
    legacy_key = auth_manager.get_encryption_key('synthetic-login-pass').decode()
    ok, filename = bk._create_full_backup(password=legacy_key)
    assert ok, filename

    ok, msg = bk._restore_full_backup(filename, bk._decryption_candidates())
    assert not ok
    ok, msg = bk._restore_full_backup(
        filename, bk._decryption_candidates('synthetic-login-pass'))
    assert ok, msg


def test_wrong_key_does_not_restore(bk):
    ok, filename = bk._create_full_backup(password='synthetic-other-key')
    assert ok
    ok, msg = bk._restore_full_backup(filename, bk._decryption_candidates())
    assert not ok and 'Decryption failed' in msg


def test_backups_in_the_same_second_do_not_overwrite(bk):
    now = datetime.now()
    for t in (now, now + timedelta(seconds=1)):
        (bk._backup_dir() / f"backup_{t.strftime('%Y%m%d_%H%M%S')}.zip").write_bytes(b'x')

    ok, filename = bk._create_full_backup()
    assert ok
    assert filename.endswith('_2.zip')
    assert len(_backups(bk)) == 3


# --- C-3: the live database is never treated as a backup ---------------------

@pytest.fixture
def cwd_with_instance(bk, tmp_path, monkeypatch):
    """Working directory holding an instance/ folder with a live-looking DB
    and a legacy backups/ folder, like a real checkout."""
    work = tmp_path / 'cwd'
    (work / 'instance').mkdir(parents=True)
    (work / 'instance' / 'invoices.db').write_bytes(b'live database')
    (work / 'backups').mkdir()
    (work / 'backups' / 'manual_20260101_120000.zip').write_bytes(b'old backup')
    monkeypatch.chdir(work)
    return work


def test_backup_list_excludes_instance_db(cwd_with_instance, bk):
    names = [b['filename'] for b in bk._get_backup_list()]
    assert 'invoices.db' not in names
    assert 'manual_20260101_120000.zip' in names   # legacy backups/ still listed


def test_instance_db_cannot_be_downloaded_restored_or_deleted(cwd_with_instance, bk, client):
    assert bk._get_backup_file_path('invoices.db') is None

    with client.session_transaction() as sess:
        sess['authenticated'] = True
    resp = client.get('/backup/download/invoices.db')
    assert resp.status_code == 302            # "not found" flash, no file

    ok, _ = bk._restore_full_backup('invoices.db', [])
    assert not ok
    ok, _ = bk._delete_backup_file('invoices.db')
    assert not ok
    assert (cwd_with_instance / 'instance' / 'invoices.db').read_bytes() == b'live database'


@pytest.mark.parametrize('name', ['../instance/invoices.db', 'a/b.zip', 'a\\b.zip'])
def test_backup_file_path_rejects_paths(bk, name):
    assert bk._get_backup_file_path(name) is None


# --- Restoring into an installation where modules are off ------------------- #

@pytest.fixture
def pending(bk, tmp_path, monkeypatch):
    """Where waiting rows go; tax_form starts empty (module tables outlive a test)."""
    from contaautonomo.app import db
    path = tmp_path / 'instance' / 'restore_pending.json'
    monkeypatch.setitem(bk.core.app.config, 'BACKUP_RESTORE_PENDING_FILE', str(path))
    _sql('DELETE FROM tax_form')
    db.session.commit()
    return path


def _sql(statement, **params):
    from sqlalchemy import text
    from contaautonomo.app import db
    return db.session.execute(text(statement), params)


def _enabled(module_id):
    row = _sql('SELECT enabled FROM module_enabled WHERE module_id = :m', m=module_id).first()
    return None if row is None else bool(row[0])


def _drop(table):
    """The table as on an installation where its module was never enabled."""
    from contaautonomo.app import db
    _sql(f'DROP TABLE "{table}"')
    db.session.commit()


def _create(table):
    """What loading the module at the restart does: create its table."""
    from contaautonomo.app import db
    db.metadata.tables[table].create(bind=db.session.connection())
    db.session.commit()


def _add_tax_form(boxes):
    from contaautonomo.app import db
    _sql("INSERT INTO tax_form (form_type, year, quarter, file_path, filed_boxes) "
         "VALUES ('303', 2026, 3, 'tax_forms/2026/Q3/synthetic.pdf', :b)", b=boxes)
    db.session.commit()


def test_rows_of_a_missing_table_wait_and_return_when_the_module_loads(bk, pending):
    import json
    _add_tax_form('{"27": "123.45"}')
    backup = json.loads(bk._dump_db_json())
    _drop('tax_form')

    ok, msg = bk._restore_db_from_json(backup)
    assert ok, msg
    assert json.loads(pending.read_text())['tables']['tax_form'][0]['filed_boxes'] == \
        '{"27": "123.45"}'
    if os.name != 'nt':             # Windows: the user's folder is private
        assert stat.S_IMODE(pending.stat().st_mode) == 0o600

    _create('tax_form')
    _sql("INSERT INTO tax_form (form_type, year, file_path) VALUES ('default', 2026, 'x')")
    bk.on_modules_loaded()

    rows = _sql('SELECT form_type, filed_boxes FROM tax_form').all()
    assert [tuple(r) for r in rows] == [('303', '{"27": "123.45"}')]
    assert not pending.exists()


def test_tables_of_modules_still_off_keep_waiting(bk, pending):
    import json
    _add_tax_form('{"01": "1"}')
    backup = json.loads(bk._dump_db_json())
    backup['tables']['synthetic_module_table'] = [{'id': 1, 'name': 'waits'}]
    _drop('tax_form')

    bk._restore_db_from_json(backup)
    _create('tax_form')
    bk.on_modules_loaded()

    assert _sql('SELECT COUNT(*) FROM tax_form').scalar() == 1
    assert list(json.loads(pending.read_text())['tables']) == ['synthetic_module_table']


def test_restore_brings_back_the_enabled_modules_and_keeps_backup_on(bk, pending):
    import json
    from contaautonomo.app import db
    before = [tuple(r) for r in _sql('SELECT module_id, enabled FROM module_enabled')]
    try:
        backup = json.loads(bk._dump_db_json())
        # The source installation had the Calendar on; this one has it off.
        backup['tables']['module_enabled'] = [
            {'id': 1, 'module_id': 'calendar', 'enabled': 1},
            {'id': 2, 'module_id': 'backup', 'enabled': 0},
        ]
        _sql('DELETE FROM module_enabled')
        _sql("INSERT INTO module_enabled (module_id, enabled) VALUES ('calendar', 0)")
        db.session.commit()

        ok, msg = bk._restore_db_from_json(backup)
        assert ok, msg
        assert _enabled('calendar') is True
        assert _enabled('backup') is True
    finally:
        _sql('DELETE FROM module_enabled')
        for module_id, enabled in before:
            _sql('INSERT INTO module_enabled (module_id, enabled) VALUES (:m, :e)',
                 m=module_id, e=enabled)
        db.session.commit()


def test_demo_data_leaves_the_modules_as_they_are(bk, pending):
    import json
    from contaautonomo.app import db
    from modules.backup.index import DEMO_DATA
    states = {r[0]: r[1] for r in _sql('SELECT module_id, enabled FROM module_enabled')}
    pending.parent.mkdir(parents=True, exist_ok=True)
    pending.write_text('{"tables": {"old": [{"id": 1}]}}')

    with open(DEMO_DATA, encoding='utf-8') as f:
        ok, msg = bk._restore_db_from_json(json.load(f))
    assert ok, msg
    db.session.expire_all()
    assert {r[0]: r[1] for r in _sql('SELECT module_id, enabled FROM module_enabled')} == states
    assert not pending.exists()     # a new restore replaces what an earlier one left


def _drop_columns(table, *names):
    """The table as on an installation where the module that adds these
    columns to it was never enabled."""
    from contaautonomo.app import db
    for name in names:
        _sql(f'ALTER TABLE "{table}" DROP COLUMN "{name}"')
    db.session.commit()


def test_values_of_columns_a_module_adds_return_when_it_loads(bk, loaded_modules, pending):
    """tax_form is a core table; the tax module adds the read figures to it.
    On a new installation those columns do not exist at the restore yet."""
    import json
    from contaautonomo.app import db
    _add_tax_form('{"27": "123.45"}')
    _sql("UPDATE tax_form SET status = 'paid', amount = 99.5, filed_date = '2026-10-20'")
    db.session.commit()
    backup = json.loads(bk._dump_db_json())
    _drop_columns('tax_form', 'filed_boxes', 'status', 'amount', 'filed_date', 'payment_date')

    ok, msg = bk._restore_db_from_json(backup)
    assert ok, msg
    assert _sql('SELECT form_type FROM tax_form').scalar() == '303'
    waiting = json.loads(pending.read_text())['columns']['tax_form']
    assert waiting['key'] == ['id']
    assert waiting['rows'][0]['filed_boxes'] == '{"27": "123.45"}'

    db.session.close()
    loaded_modules.modules['tax_management'].on_enable()   # the module loads: adds them
    bk.on_modules_loaded()

    row = _sql('SELECT filed_boxes, status, amount, filed_date FROM tax_form').one()
    assert tuple(row) == ('{"27": "123.45"}', 'paid', 99.5, '2026-10-20')
    assert not pending.exists()


def test_values_of_columns_still_missing_keep_waiting(bk, pending):
    import json
    _add_tax_form('{"01": "1"}')
    backup = json.loads(bk._dump_db_json())
    for row in backup['tables']['tax_form']:
        row['synthetic_extra'] = 'waits'

    ok, msg = bk._restore_db_from_json(backup)
    assert ok, msg
    bk.on_modules_loaded()

    assert _sql('SELECT filed_boxes FROM tax_form').scalar() == '{"01": "1"}'
    rows = json.loads(pending.read_text())['columns']['tax_form']['rows']
    assert [r['synthetic_extra'] for r in rows] == ['waits']


def test_settings_open_when_the_backup_folder_cannot_be_used(app, loaded_modules, tmp_path):
    """E.g. a folder on a drive that is not connected."""
    from contaautonomo.app import Settings, db
    mod = loaded_modules.modules['backup']
    (tmp_path / 'file').touch()
    mod._get_config().backup_path = str(tmp_path / 'file' / 'backups')
    db.session.commit()
    assert mod._get_backup_list() == []
    with app.test_request_context():
        assert mod.get_settings_html(Settings.query.first())
