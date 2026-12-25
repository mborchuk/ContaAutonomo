#!/usr/bin/env python3
"""
Backup Module
Full backup/restore: DB (JSON) + all uploaded files in a single ZIP archive.
Supports optional AES encryption, custom backup path, and external storage integration.
"""

from contaautonomo.core.module_manager import BaseModule
from contaautonomo.utils.settings_forms import secret_from_form
from flask import (Blueprint, request, redirect, url_for,
                   flash, send_file, render_template)
from datetime import datetime, date
from pathlib import Path
from io import BytesIO
import contextlib
import os
import re
import json
import shutil
import zipfile
import logging
from contaautonomo.security.secret_box import EncryptedString, encrypt_existing
from contaautonomo.utils.timeutil import utcnow


# Synthetic demo dataset this module loads on request (Settings → Backup).
DEMO_DATA = Path(__file__).resolve().parent / 'demo_data.json'

logger = logging.getLogger(__name__)


_FTS_SHADOWS = ('_data', '_idx', '_content', '_docsize', '_config')


def _search_indexes(connection):
    """(virtual tables, all their table names) of SQLite full-text indexes.
    They are derived data: never in a backup, dropped by a restore, and
    rebuilt by the module that owns them when it starts."""
    from sqlalchemy import text
    if connection.dialect.name != 'sqlite':
        return set(), set()
    virtual = {name for (name,) in connection.execute(text(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND sql LIKE 'CREATE VIRTUAL TABLE%'"))}
    names = set(virtual) | {v + s for v in virtual for s in _FTS_SHADOWS}
    return virtual, names


def _sanitize_for_log(value, max_length=200):
    """
    Sanitize potentially user-controlled values before logging.

    - Coerces the value to a string.
    - Removes ASCII control characters (including line breaks) to prevent
      log injection via forged line breaks or terminal control sequences.
    - Truncates overly long values to avoid log flooding.
    """
    # Ensure we are working with a string representation
    if not isinstance(value, str):
        value = str(value)
    # Strip all ASCII control characters (U+0000–U+001F and U+007F), including CR/LF
    control_chars = ''.join(chr(i) for i in range(32)) + chr(127)
    translation_table = str.maketrans('', '', control_chars)
    cleaned = value.translate(translation_table)
    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length] + '…'
    return cleaned


_SAFE_NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
# Rows of tables, and values of columns, that did not exist at the restore.
PENDING_FILE = 'restore_pending.json'
# Columns stored as text by SQLite whose restored values are normalised.
_DATE_FIELDS = {'invoice_date', 'due_date', 'expense_date'}
_DATETIME_FIELDS = {'created_at', 'updated_at'}


def _check_name(name):
    """Validate an identifier before it goes into SQL."""
    if not _SAFE_NAME.match(name):
        raise ValueError(f'Invalid identifier: {name!r}')
    return name


def _fk_order(inspector, names):
    """`names` with every table after the tables it references."""
    names = set(names)
    deps = {t: {fk.get('referred_table') for fk in inspector.get_foreign_keys(t)
                if fk.get('referred_table') not in (None, t)}
            for t in names}
    ordered, visited = [], set()

    def visit(t):
        if t in visited or t not in deps:
            return
        visited.add(t)
        for dep in deps[t]:
            visit(dep)
        ordered.append(t)

    for t in sorted(names):
        visit(t)
    return ordered


def _normalize(rd):
    """Normalize date and datetime fields to the text form SQLite stores (what
    the deprecated sqlite3 default adapters produced: isoformat() /
    isoformat(' '))."""
    for k, v in list(rd.items()):
        if v and k in _DATE_FIELDS:
            try:
                rd[k] = datetime.fromisoformat(v).date().isoformat()
            except (ValueError, TypeError) as exc:
                logger.debug("Skipping invalid date value for key '%s': %r (%s)",
                             _sanitize_for_log(k), _sanitize_for_log(repr(v)), exc)
        elif v and k in _DATETIME_FIELDS:
            try:
                rd[k] = datetime.fromisoformat(v).isoformat(' ')
            except (ValueError, TypeError) as exc:
                logger.debug("Skipping invalid datetime value for key [%s]: %r (%s)",
                             _sanitize_for_log(k), _sanitize_for_log(repr(v)), exc)
    return rd


def _insert_rows(db, inspector, tname, rows):
    """Insert backup rows, keeping only the columns the table has now. Every
    name in the SQL comes from the database's own schema, never from the
    backup file."""
    from sqlalchemy import text
    safe_t = _check_name(tname)
    cols = [_check_name(c['name']) for c in inspector.get_columns(tname)]
    for rd in rows:
        _normalize(rd)
        row_cols = [c for c in cols if c in rd]
        if not row_cols:
            continue
        placeholders = ', '.join(f':{c}' for c in row_cols)
        col_names = ', '.join(f'"{c}"' for c in row_cols)
        db.session.execute(text(f'INSERT INTO "{safe_t}" ({col_names}) VALUES ({placeholders})'),
                           {c: rd[c] for c in row_cols})


def _missing_columns(inspector, tname, rows):
    """The backup values of columns `tname` does not have yet (a module adds
    them to a core table when it loads, e.g. the tax forms' read figures),
    keyed by the primary key: {'key': [pk], 'rows': [{pk..., col: value}]}.
    None when nothing is missing or the rows cannot be matched again."""
    cols = {c['name'] for c in inspector.get_columns(tname)}
    missing = sorted({k for rd in rows if isinstance(rd, dict) for k in rd} - cols)
    missing = [c for c in missing if _SAFE_NAME.match(c)]
    key = inspector.get_pk_constraint(tname).get('constrained_columns') or []
    if not missing or not key:
        return None
    kept = []
    for rd in rows:
        if not isinstance(rd, dict) or any(rd.get(k) is None for k in key):
            continue
        values = {c: rd[c] for c in missing if c in rd}
        if values:
            kept.append({**{k: rd[k] for k in key}, **values})
    return {'key': key, 'rows': kept} if kept else None


def _update_columns(db, inspector, tname, entry):
    """Write the waiting column values whose columns exist now. Returns
    (what still waits, or None; whether anything was written). Every name in
    the SQL comes from the database's own schema."""
    from sqlalchemy import text
    safe_t = _check_name(tname)
    cols = [_check_name(c['name']) for c in inspector.get_columns(tname)]
    key = [_check_name(k) for k in
           inspector.get_pk_constraint(tname).get('constrained_columns') or []]
    if not key or key != list(entry.get('key') or []):
        return entry, False     # the table's key changed: the rows cannot be matched
    where = ' AND '.join(f'"{k}" = :{k}' for k in key)
    still, wrote = [], False
    for rd in entry['rows']:
        _normalize(rd)
        ready = [c for c in cols if c not in key and c in rd]
        if ready:
            sets = ', '.join(f'"{c}" = :{c}' for c in ready)
            db.session.execute(text(f'UPDATE "{safe_t}" SET {sets} WHERE {where}'),
                               {c: rd[c] for c in key + ready})
            wrote = True
        rest = {c: v for c, v in rd.items() if c not in key and c not in cols}
        if rest:
            still.append({**{k: rd[k] for k in key}, **rest})
    return ({'key': entry['key'], 'rows': still} if still else None), wrote


def _keep_enabled(db, module_id):
    """Make sure module_enabled says `module_id` is on."""
    from sqlalchemy import text
    done = db.session.execute(text('UPDATE module_enabled SET enabled = 1 WHERE module_id = :m'),
                              {'m': module_id}).rowcount
    if not done:
        db.session.execute(text('INSERT INTO module_enabled (module_id, enabled) VALUES (:m, 1)'),
                           {'m': module_id})


FILE_FOLDERS = ['expenses_files', 'documents_files', 'tax_forms', 'invoices_pdf',
                'invoice_logos', 'pdf_signature_files']

# Encryption methods: 'key' (default) — the deployment's backup key, from the
# BACKUP_KEY environment variable or the key file instance/backup.key (BACKUP_KEY_FILE);
# 'custom' — a password stored in backup_config; 'none'. The legacy
# 'app_password' (key derived from the login password, only available inside
# a logged-in request) is migrated to 'key' because unattended backups could
# never use it.
DEFAULT_ENCRYPT_METHOD = 'key'


class BackupModule(BaseModule):

    enabled_by_default = True

    @property
    def module_id(self):
        return 'backup'

    @property
    def name(self):
        return 'Backup & Restore'

    @property
    def description(self):
        return 'Full encrypted backups (DB + files) with scheduling'

    @property
    def version(self):
        return '0.1.0'

    @property
    def nav_items(self):
        return []

    @property
    def settings_tab(self):
        return {'id': 'backup', 'label': 'Backup'}

    # ── models ──────────────────────────────────────────────────────

    def register_models(self, db):
        self._db = db

        class BackupConfig(db.Model):
            __tablename__ = 'backup_config'
            __table_args__ = {'extend_existing': True}
            id = db.Column(db.Integer, primary_key=True)
            backup_path = db.Column(db.String(500), default='')
            encrypt_method = db.Column(db.String(20), default=DEFAULT_ENCRYPT_METHOD)
            custom_password = db.Column(EncryptedString(500), default='')
            use_external_storage = db.Column(db.Boolean, default=True)
            # Before 2.0.0 these two were columns of the core Settings table.
            auto_backup_enabled = db.Column(db.Boolean, default=True)
            daily_backup_retention_count = db.Column(db.Integer, default=4)
            updated_at = db.Column(db.DateTime, default=utcnow)

        self.BackupConfig = BackupConfig
        return {'BackupConfig': BackupConfig}

    # ── routes ──────────────────────────────────────────────────────

    def register_routes(self, app):
        bp = Blueprint('backup', __name__,
                       template_folder='templates',
                       url_prefix='/backup')
        login_required = self.core.login_required
        module = self
        self._app = app

        # Rate-limit the resource-intensive backup/restore endpoints.
        from contaautonomo.app import limiter

        def _rl(rule):
            def deco(f):
                return limiter.limit(rule)(f) if limiter else f
            return deco

        @bp.route('/', methods=['POST'])
        @_rl('10/minute')
        @login_required
        def create_backup():
            encrypt = request.form.get('encrypt', 'yes') == 'yes'
            password = None
            if encrypt:
                cfg = module._get_config()
                password = module._encryption_password(cfg)
                if cfg.encrypt_method != 'none' and not password:
                    flash('No password available for encryption.', 'danger')
                    return redirect(url_for('settings') + '#security')
            prefix = 'manual_'
            ok, result = module._create_full_backup(password=password, prefix=prefix)
            if ok:
                module.log('backup_created', result, category='backup')
            flash(f'Backup created: {result}' if ok else f'Backup failed: {result}',
                  'success' if ok else 'danger')
            return redirect(url_for('settings') + '#security')

        @bp.route('/download/<filename>')
        @login_required
        def download_backup(filename):
            path = module._get_backup_file_path(filename)
            if path:
                return send_file(str(path), as_attachment=True)
            flash('Backup file not found', 'danger')
            return redirect(url_for('settings') + '#security')

        @bp.route('/restore/<filename>', methods=['POST'])
        @_rl('10/minute')
        @login_required
        def restore_backup(filename):
            ok, msg = module._restore_full_backup(
                filename, module._decryption_candidates(
                    request.form.get('password', '').strip() or None))
            if ok:
                module.log('backup_restored', filename, category='backup', level='warning')
            flash(msg, 'success' if ok else 'danger')
            return redirect(url_for('settings') + '#security')

        @bp.route('/delete/<filename>', methods=['POST'])
        @login_required
        def delete_backup(filename):
            ok, msg = module._delete_backup_file(filename)
            flash(msg, 'success' if ok else 'danger')
            return redirect(url_for('settings') + '#security')

        @bp.route('/upload-restore', methods=['GET', 'POST'])
        @_rl('10/minute')
        @login_required
        def upload_restore():
            if request.method == 'GET':
                return render_template('restore.html')
            f = request.files.get('backup_file')
            if not f or not f.filename:
                flash('No file selected.', 'danger')
                return redirect(url_for('backup.upload_restore'))
            try:
                jd = json.loads(f.read().decode('utf-8'))
            except Exception:
                flash('Invalid JSON file.', 'danger')
                return redirect(url_for('backup.upload_restore'))
            ok, msg = module._restore_db_from_json(jd)
            if ok:
                module.log('backup_restored',
                           f'JSON upload: {f.filename}',
                           category='backup',
                           level='warning')
                flash('Data restored successfully! Please restart the application.',
                      'success')
            else:
                flash(f'Restore failed: {msg}', 'danger')
            return redirect(url_for('settings') + '#security')

        @bp.route('/load-demo', methods=['POST'])
        @_rl('10/minute')
        @login_required
        def load_demo():
            demo_path = DEMO_DATA
            if not demo_path.exists():
                flash('demo_data.json not found.', 'danger')
                return redirect(url_for('settings') + '#security')
            try:
                jd = json.loads(demo_path.read_text('utf-8'))
            except Exception:
                flash('Failed to parse demo_data.json.', 'danger')
                return redirect(url_for('settings') + '#security')
            ok, msg = module._restore_db_from_json(jd)
            if ok:
                module.log('demo_data_loaded', 'demo_data.json', category='backup', level='warning')
                flash('Demo data loaded! Please restart the application.', 'success')
            else:
                flash(f'Demo load failed: {msg}', 'danger')
            return redirect(url_for('settings') + '#security')

        app.register_blueprint(bp)

    def on_enable(self):
        self._migrate()
        self._start_backups()

    def _migrate(self):
        """Bring an older backup_config up to date (runs on every start)."""
        encrypt_existing(self._db, 'backup_config', ['custom_password'])
        # Add the columns an older backup_config table lacks. The
        # automatic-backup switch and retention were columns of the core
        # Settings table before 2.0.0: copy them over once, when added.
        added = []
        try:
            from sqlalchemy import inspect as sa_inspect, text
            inspector = sa_inspect(self._db.engine)
            cols = [c['name'] for c in inspector.get_columns('backup_config')]
            with self._db.engine.connect() as conn:
                for name, ddl in (('use_external_storage', 'BOOLEAN DEFAULT 1'),
                                  ('auto_backup_enabled', 'BOOLEAN DEFAULT 1'),
                                  ('daily_backup_retention_count', 'INTEGER DEFAULT 4')):
                    if name not in cols:
                        conn.execute(text(f'ALTER TABLE backup_config ADD COLUMN {name} {ddl}'))
                        added.append(name)
                conn.commit()
        except Exception as e:
            logger.debug('backup_config migration: %s', e)  # table may not exist yet
        if 'auto_backup_enabled' in added:
            existing = self.BackupConfig.query.first()
            if existing is not None:
                self._copy_legacy_settings(existing)
                self._db.session.commit()

        # Legacy 'app_password' cannot encrypt unattended backups: use the key.
        cfg = self._get_config()
        if cfg.encrypt_method == 'app_password':
            cfg.encrypt_method = DEFAULT_ENCRYPT_METHOD
            self._db.session.commit()
            logger.info('Backup encryption switched from app_password to the '
                        'backup key; earlier backups still restore with the '
                        'login password')

    def _start_backups(self):
        """The deferred startup backup and the daily backup job."""
        # Defer the startup backup ~60s instead of running it inline: a large
        # DB + many files could otherwise delay the app becoming available.
        import threading

        def _deferred_startup_backup():
            # Every worker loads this module; only the scheduler leader backs up.
            if not self.core.scheduler.is_leader:
                return
            with self.core.app.app_context():
                try:
                    self._perform_startup_backup()
                except Exception as e:
                    logger.exception('Deferred startup backup failed: %s', e)

        t = threading.Timer(60.0, _deferred_startup_backup)
        t.daemon = True
        t.start()

        # Register daily backup job with the scheduler
        self.core.scheduler.add_job(
            job_id='backup.daily',
            func=self._scheduled_backup,
            job_type='daily',
            time_str='03:00',
            description='Daily automatic backup & cleanup',
        )

    # ── config helpers ──────────────────────────────────────────────

    def _get_config(self):
        cfg = self.BackupConfig.query.first()
        if not cfg:
            cfg = self.BackupConfig(
                backup_path='', encrypt_method=DEFAULT_ENCRYPT_METHOD,
                use_external_storage=True, auto_backup_enabled=True,
                daily_backup_retention_count=4)
            self._copy_legacy_settings(cfg)
            self._db.session.add(cfg)
            self._db.session.commit()
        return cfg

    def _copy_legacy_settings(self, cfg):
        """Take the automatic-backup switch and retention from the core
        Settings table, where they were before 2.0.0 (the old columns stay in
        an upgraded database; a new one does not have them)."""
        from sqlalchemy import text
        try:
            row = self._db.session.execute(text('SELECT * FROM settings LIMIT 1')).mappings().first()
        except Exception as e:
            logger.debug('legacy backup settings: %s', e)
            return
        if not row:
            return
        if row.get('auto_backup_enabled') is not None:
            cfg.auto_backup_enabled = bool(row['auto_backup_enabled'])
        if row.get('daily_backup_retention_count'):
            cfg.daily_backup_retention_count = int(row['daily_backup_retention_count'])

    def _backup_key(self):
        """The deployment's backup key: BACKUP_KEY, else the key file
        (created on first use, readable by the owner only)."""
        return self.core.deployment_key('BACKUP_KEY', 'backup', 'backup.key')

    def _encryption_password(self, cfg):
        """Password used to encrypt a new backup (None = unencrypted)."""
        if cfg.encrypt_method == 'none':
            return None
        if cfg.encrypt_method == 'custom':
            return cfg.custom_password or None
        return self._backup_key()

    def _decryption_candidates(self, typed_password=None):
        """Passwords to try on an encrypted backup, most likely first.

        *typed_password* is what the owner entered on restore: a custom
        backup password, or the login password of a backup made with the
        legacy 'app_password' method (its key is derived the same way).
        """
        cfg = self._get_config()
        candidates = [self._encryption_password(cfg), self._backup_key()]
        if typed_password:
            candidates.append(typed_password)
            try:
                from contaautonomo.security.auth import auth_manager
                key = auth_manager.get_encryption_key(typed_password)
                candidates.append(key.decode('utf-8') if isinstance(key, bytes) else key)
            except Exception as e:  # no auth config (external login only)
                logger.debug('legacy backup key derivation: %s', e)
        return [c for i, c in enumerate(candidates) if c and c not in candidates[:i]]

    def _backup_dir(self):
        cfg = self._get_config()
        if cfg.backup_path and cfg.backup_path.strip():
            p = Path(cfg.backup_path.strip())
        else:
            p = Path(self.core.app_path) / 'backups'
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _is_external_storage_enabled(self):
        try:
            mm = self.core.module_manager
            if mm and mm.is_enabled('external_storage'):
                return 'external_storage' in mm.modules
        except Exception as e:
            logger.debug('external_storage check: %s', e)
        return False

    # ── settings UI ─────────────────────────────────────────────────

    def get_settings_html(self, settings):
        cfg = self._get_config()
        method = cfg.encrypt_method if cfg.encrypt_method in ('none', 'custom') else 'key'
        return self.render_settings_template(
            'backup_settings_panel.html',
            cfg=cfg, method=method,
            auto_backup=bool(cfg.auto_backup_enabled),
            ext_ok=self._is_external_storage_enabled(),
            key_source=self._key_source(),
            demo_available=DEMO_DATA.exists(),
            backups=self._get_backup_list())

    def _key_source(self):
        """Where the backup key comes from, for the settings page (never the key)."""
        if os.environ.get('BACKUP_KEY', '').strip():
            return 'the BACKUP_KEY environment variable'
        return f"the key file {self.core.deployment_key_path('BACKUP_KEY', 'backup.key')}"

    def save_settings(self, settings, form):
        # Only update auto_backup if the field was actually in the form
        # (i.e. submitted from the Security tab, not General Settings)
        if 'bk_encrypt_method' in form:
            cfg = self._get_config()
            cfg.auto_backup_enabled = form.get('auto_backup_enabled') == 'on'
            try:
                cfg.daily_backup_retention_count = max(1, int(
                    form.get('daily_backup_retention_count', '4')))
            except ValueError:
                cfg.daily_backup_retention_count = 4
            cfg.backup_path = form.get('bk_backup_path', '').strip()
            method = form.get('bk_encrypt_method', DEFAULT_ENCRYPT_METHOD)
            cfg.encrypt_method = (method if method in ('key', 'custom', 'none')
                                  else DEFAULT_ENCRYPT_METHOD)
            cfg.custom_password = secret_from_form(form, 'bk_custom_password',
                                                   cfg.custom_password or '')
            cfg.use_external_storage = form.get('bk_use_external_storage') == 'on'
            cfg.updated_at = utcnow()
            self._db.session.commit()

    # ── core backup logic ───────────────────────────────────────────

    def _create_full_backup(self, password=None, prefix=''):
        try:
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
            ext = '.zip.enc' if password else '.zip'
            filename = f'{prefix}backup_{ts}{ext}'
            backup_dir = self._backup_dir()
            app_root = Path(self.core.app_path)

            buf = BytesIO()
            with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('db_backup.json', self._dump_db_json())
                for folder in FILE_FOLDERS:
                    fp = app_root / folder
                    if fp.exists() and fp.is_dir():
                        for f in fp.rglob('*'):
                            if f.is_file() and not f.name.startswith('.'):
                                zf.write(f, str(f.relative_to(app_root)))

            data = buf.getvalue()
            if password:
                data = self._encrypt_bytes(data, password)

            # Exclusive create: never overwrite a backup made the same second.
            stem, n = filename, 1
            while True:
                try:
                    with open(backup_dir / filename, 'xb') as f:
                        f.write(data)
                    break
                except FileExistsError:
                    n += 1
                    filename = stem.replace(ts, f'{ts}_{n}', 1)
            logger.info('Backup saved locally: %s', backup_dir / filename)

            cfg = self._get_config()
            if cfg.use_external_storage and self._is_external_storage_enabled():
                try:
                    self.core.storage.save(data, f'backups/{filename}')
                    logger.info('Backup sent to external storage: backups/%s', filename)
                except Exception as e:
                    logger.warning('Could not save to external storage: %s', e)

            return True, filename
        except Exception as e:
            logger.exception('Error creating backup: %s', e)
            return False, str(e)

    def _dump_db_json(self):
        """Dump ALL database tables to JSON dynamically (no hardcoded models)."""
        from sqlalchemy import text, inspect as sa_inspect
        data = {'version': '2.1', 'created_at': datetime.now().isoformat(),
                'tables': {}}
        inspector = sa_inspect(self._db.engine)
        skip = {'backup_config'}  # don't backup our own config
        skip |= _search_indexes(self._db.session.connection())[1]
        for table_name in inspector.get_table_names():
            if table_name in skip:
                continue
            if not _SAFE_NAME.match(table_name):
                continue
            columns = [c['name'] for c in inspector.get_columns(table_name)]
            rows = []
            result = self._db.session.execute(
                text(f'SELECT * FROM "{table_name}"'))
            for row in result:
                d = {}
                for i, col in enumerate(columns):
                    v = row[i]
                    if isinstance(v, (datetime, date)):
                        v = v.isoformat()
                    d[col] = v
                rows.append(d)
            data['tables'][table_name] = rows
        return json.dumps(data, indent=2, ensure_ascii=False)

    def _restore_full_backup(self, filename, passwords=()):
        """Restore a backup; *passwords* are tried in order on an encrypted one."""
        if isinstance(passwords, str):
            passwords = [passwords]
        try:
            file_path = self._get_backup_file_path(filename)
            if not file_path:
                return False, 'Backup file not found'
            raw = file_path.read_bytes()
            if filename.endswith('.enc'):
                if not passwords:
                    return False, 'Password required to decrypt this backup'
                for password in passwords:
                    try:
                        raw = self._decrypt_bytes(raw, password)
                        break
                    except Exception:
                        continue
                else:
                    return False, 'Decryption failed. Wrong password?'
            # Safety copy of the current SQLite file before it is overwritten.
            db_file = self._db.engine.url.database
            if db_file and db_file != ':memory:' and os.path.exists(db_file):
                ts = datetime.now().strftime('%Y%m%d_%H%M%S')
                shutil.copy2(db_file, f'{db_file}.backup_{ts}')
            app_root = Path(self.core.app_path)
            with zipfile.ZipFile(BytesIO(raw), 'r') as zf:
                if 'db_backup.json' in zf.namelist():
                    jd = json.loads(zf.read('db_backup.json').decode('utf-8'))
                    ok, msg = self._restore_db_from_json(jd)
                    if not ok:
                        return False, msg
                for name in zf.namelist():
                    if name == 'db_backup.json':
                        continue
                    parts = name.split('/')
                    if parts[0] in FILE_FOLDERS:
                        target = app_root / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(zf.read(name))
            return True, 'Backup restored! Please restart the application.'
        except zipfile.BadZipFile:
            return False, 'Invalid backup file (not a valid ZIP)'
        except Exception as e:
            return False, f'Error restoring backup: {e}'

    def _restore_db_from_json(self, json_data):
        """Replace the database tables with the backup's rows (parents first).

        The list of enabled modules is restored when the backup has it, so
        the same modules load at the restart (the demo data has no such list
        and leaves the modules as they are). Rows of a table this database
        does not have yet (its module is off here, e.g. on a new installation)
        wait in instance/restore_pending.json and are written when the module
        loads and creates the table (on_modules_loaded), instead of being
        lost. So do the values of columns a module adds to an existing table
        (the tax forms' status and read figures): they are written into the
        restored rows, by primary key, once the module has added the column."""
        from sqlalchemy import text, inspect as sa_inspect

        try:
            tables = json_data.get('tables', json_data)
            db = self._db
            # Inspect through the session's own connection: an engine-level
            # inspector checks out (and on return rolls back) a connection,
            # which on a shared connection undoes the deletes below.
            # Search indexes would no longer match the restored rows: drop
            # them; their modules rebuild them at the restart.
            for name in _search_indexes(db.session.connection())[0]:
                db.session.execute(text(f'DROP TABLE IF EXISTS "{_check_name(name)}"'))
            inspector = sa_inspect(db.session.connection())
            existing = set(inspector.get_table_names())
            skip = {'backup_config'}
            if 'module_enabled' not in tables:
                skip.add('module_enabled')

            ordered = _fk_order(inspector, [t for t in existing if t not in skip])

            # Delete in reverse order (children first)
            for tname in reversed(ordered):
                try:
                    db.session.execute(text(f'DELETE FROM "{_check_name(tname)}"'))
                except Exception as e:
                    logger.debug('Could not clear table %s: %s', tname, e)

            # Insert in forward order (parents first)
            columns = {}
            for tname in ordered:
                if tname in tables and isinstance(tables[tname], list):
                    entry = _missing_columns(inspector, tname, tables[tname])
                    if entry:
                        columns[tname] = entry
                    _insert_rows(db, inspector, tname, tables[tname])

            if 'module_enabled' not in skip:
                # This restore runs in the backup module: keep it on.
                _keep_enabled(db, self.module_id)

            waiting = {t: rows for t, rows in tables.items()
                       if t not in existing and t not in skip and rows
                       and isinstance(rows, list) and _SAFE_NAME.match(t)}
            db.session.commit()
            self._save_pending(waiting, columns)
            if waiting or columns:
                logger.info('Restore: data of %d table(s) waits for its module to load: %s',
                            len(set(waiting) | set(columns)),
                            ', '.join(sorted(set(waiting) | set(columns))))
            return True, 'OK'
        except Exception as e:
            db.session.rollback()
            return False, f'DB restore error: {e}'

    # --- Rows waiting for their module ----------------------------------- #

    def _pending_path(self):
        app = self.core.app
        return (app.config.get('BACKUP_RESTORE_PENDING_FILE')
                or os.path.join(app.instance_path, PENDING_FILE))

    def _save_pending(self, tables, columns=None):
        """Write (or, with nothing waiting, remove) the waiting rows and column
        values. A new restore replaces what an earlier one left. Owner-only,
        like the database: they are the user's data."""
        path = self._pending_path()
        if not tables and not columns:
            with contextlib.suppress(FileNotFoundError):
                os.remove(path)     # nothing waits: no file
            return
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        tmp = path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump({'created_at': datetime.now().isoformat(), 'tables': tables,
                       'columns': columns or {}}, f, ensure_ascii=False, default=str)
        os.replace(tmp, path)

    def on_modules_loaded(self):
        self._apply_pending_restore()

    def _apply_pending_restore(self):
        """Write the waiting rows and column values into what exists now.

        A module's tables are created, and its columns added, when it loads
        at start-up (enabling it takes effect at the restart), so a table
        found here was created in this start and holds at most the rows its
        module wrote while starting (default settings): they are replaced by
        the backup's. A waiting column value goes into its restored row by
        primary key. What belongs to modules still off keeps waiting."""
        from sqlalchemy import text, inspect as sa_inspect

        path = self._pending_path()
        if not os.path.exists(path):
            return
        try:
            with open(path, encoding='utf-8') as f:
                pending = json.load(f)
            tables = pending.get('tables') or {}
            columns = pending.get('columns') or {}
        except (OSError, ValueError, AttributeError) as e:
            logger.warning('Restore: could not read %s: %s', path, e)
            return
        db = self._db
        try:
            inspector = sa_inspect(db.session.connection())
            existing = set(inspector.get_table_names())
            ready = _fk_order(inspector, [t for t in tables if t in existing])
            for tname in reversed(ready):
                db.session.execute(text(f'DELETE FROM "{_check_name(tname)}"'))
            for tname in ready:
                _insert_rows(db, inspector, tname, tables[tname])
            left, done = {}, set(ready)
            for tname, entry in columns.items():
                if tname not in existing:
                    left[tname] = entry
                    continue
                rest, wrote = _update_columns(db, inspector, tname, entry)
                if rest:
                    left[tname] = rest
                if wrote:
                    done.add(tname)
            db.session.commit()
        except Exception:
            db.session.rollback()
            logger.exception('Restore: writing the waiting data failed; it keeps waiting')
            return
        done = sorted(done)
        for tname in ready:
            tables.pop(tname)
        self._save_pending(tables, left)
        if done:
            logger.info('Restore: data of %s written from the backup', ', '.join(done))
            self.log('backup_restore_completed', ', '.join(done), category='backup',
                     level='warning')

    def _encrypt_bytes(self, data, password):
        import hashlib
        import hmac
        try:
            from cryptography.hazmat.primitives.ciphers import (
                Cipher, algorithms, modes)
            from cryptography.hazmat.backends import default_backend
        except ImportError:
            return self._encrypt_fallback(data, password)
        salt = os.urandom(16)
        key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 100000)
        iv = os.urandom(16)
        pad_len = 16 - (len(data) % 16)
        padded = data + bytes([pad_len] * pad_len)
        cipher = Cipher(algorithms.AES(key), modes.CBC(iv),
                        backend=default_backend())
        enc = cipher.encryptor()
        ct = enc.update(padded) + enc.finalize()
        mac = hmac.new(key, salt + iv + ct, hashlib.sha256).digest()
        return salt + iv + mac + ct

    def _decrypt_bytes(self, data, password):
        import hashlib
        import hmac as hmac_mod
        try:
            from cryptography.hazmat.primitives.ciphers import (
                Cipher, algorithms, modes)
            from cryptography.hazmat.backends import default_backend
        except ImportError:
            return self._decrypt_fallback(data, password)
        salt, iv = data[:16], data[16:32]
        mac_stored, ct = data[32:64], data[64:]
        key = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 100000)
        mac_calc = hmac_mod.new(key, salt + iv + ct, hashlib.sha256).digest()
        if not hmac_mod.compare_digest(mac_stored, mac_calc):
            raise ValueError('HMAC verification failed')
        dec = Cipher(algorithms.AES(key), modes.CBC(iv),
                     backend=default_backend()).decryptor()
        padded = dec.update(ct) + dec.finalize()
        return padded[:-padded[-1]]

    def _encrypt_fallback(self, data, password):
        import tempfile
        from contaautonomo.security.auth import auth_manager
        with tempfile.NamedTemporaryFile(delete=False, suffix='.dat') as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        try:
            enc_path = auth_manager.encrypt_file(tmp_path, password)
            result = Path(enc_path).read_bytes()
            Path(enc_path).unlink(missing_ok=True)
            return result
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def _decrypt_fallback(self, data, password):
        import tempfile
        from contaautonomo.security.auth import auth_manager
        with tempfile.NamedTemporaryFile(delete=False, suffix='.enc') as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        try:
            dec_path = tmp_path.replace('.enc', '.dec')
            auth_manager.decrypt_file(tmp_path, password, dec_path)
            result = Path(dec_path).read_bytes()
            Path(dec_path).unlink(missing_ok=True)
            return result
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    # ── file listing & utilities ────────────────────────────────────

    def _backup_folders(self):
        """Folders whose files count as backups: the configured backup
        directory, then the legacy `backups/` in the working directory.

        Never `instance/`: it holds the live database and the auth config,
        which must not be listed, downloaded, restored from or deleted here.
        """
        folders = [self._backup_dir()]
        legacy = Path('backups')
        if legacy.is_dir() and legacy.resolve() != folders[0].resolve():
            folders.append(legacy)
        return folders

    def _get_backup_list(self):
        backups = []
        valid_ext = {'.zip', '.enc', '.encrypted', '.db'}
        try:
            folders = self._backup_folders()
        except OSError as e:        # e.g. on a drive that is not connected
            logger.warning('The backup folder cannot be used: %s', e)
            return backups          # Settings must open: the folder is changed there
        for folder in folders:
            if not folder.exists():
                continue
            for f in folder.iterdir():
                if f.is_file() and (f.suffix in valid_ext
                                     or f.name.endswith('.zip.enc')):
                    if not any(b['filename'] == f.name for b in backups):
                        backups.append(self._backup_info(f))
        backups.sort(key=lambda x: x['sort_key'], reverse=True)
        return backups

    @staticmethod
    def _backup_info(path):
        size = path.stat().st_size
        if size < 1024:
            sz = f"{size} B"
        elif size < 1024 * 1024:
            sz = f"{size / 1024:.1f} KB"
        else:
            sz = f"{size / (1024 * 1024):.1f} MB"
        m = re.search(r'(\d{8}_\d{6})', path.name)
        if m:
            d = m.group(1)
            fmt = f"{d[6:8]}/{d[4:6]}/{d[0:4]} {d[9:11]}:{d[11:13]}"
            sk = d
        else:
            fmt, sk = "Unknown", "0"
        btype = "Manual" if path.name.startswith('manual_') else "Daily"
        return {'filename': path.name, 'date': fmt, 'size': sz,
                'type': btype, 'sort_key': sk}

    def _get_backup_file_path(self, filename):
        if '..' in filename or '/' in filename or '\\' in filename:
            return None
        for folder in self._backup_folders():
            p = folder / filename
            if p.is_file():
                return p
        return None

    def _delete_backup_file(self, filename):
        if '..' in filename or '/' in filename:
            return False, 'Invalid filename'
        path = self._get_backup_file_path(filename)
        if not path:
            return False, 'Backup file not found'
        try:
            path.unlink()
            cfg = self._get_config()
            if cfg.use_external_storage and self._is_external_storage_enabled():
                try:
                    self.core.storage.delete(f'backups/{filename}')
                except Exception as e:
                    logger.debug('Could not delete remote backup %s: %s',
                                 _sanitize_for_log(filename), e)
            return True, f'Backup {filename} deleted'
        except Exception as e:
            return False, f'Error: {e}'

    def _cleanup_old_backups(self, retention_count=4):
        try:
            backup_dir = self._backup_dir()
            if not backup_dir.exists():
                return
            daily = [f for f in backup_dir.iterdir()
                     if f.is_file() and not f.name.startswith('manual_')]
            daily.sort(key=lambda x: x.stat().st_mtime, reverse=True)
            for old in daily[retention_count:]:
                try:
                    old.unlink()
                    logger.info('Deleted old daily backup: %s', old.name)
                except Exception as e:
                    logger.warning('Error deleting %s: %s', old.name, e)
        except Exception as e:
            logger.exception('Error cleaning up backups: %s', e)

    def _should_create_backup(self):
        try:
            backup_dir = self._backup_dir()
            if not backup_dir.exists():
                return True
            today = date.today().strftime('%Y%m%d')
            today_bk = [f for f in backup_dir.glob(f'backup_{today}_*')
                        if not f.name.startswith('manual_')]
            return len(today_bk) == 0
        except Exception:
            return True

    def _perform_startup_backup(self):
        try:
            cfg = self._get_config()
            if not cfg.auto_backup_enabled:
                return
            if not self._should_create_backup():
                logger.info('Daily backup already exists, skipping...')
                return
            password = self._encryption_password(cfg)
            if not password and cfg.encrypt_method != 'none':
                logger.warning('Automatic backup skipped: no password available')
                return
            logger.info('Automatic Full Backup (Daily)')
            ok, result = self._create_full_backup(password=password)
            if ok:
                ret = cfg.daily_backup_retention_count or 4
                self._cleanup_old_backups(ret)
                logger.info('Keeping %d most recent daily backups', ret)
            else:
                logger.error('Backup failed: %s', result)
        except Exception as e:
            logger.exception('Error during startup backup: %s', e)

    def _scheduled_backup(self):
        """Called by the core scheduler for daily automatic backups."""
        try:
            cfg = self._get_config()
            if not cfg.auto_backup_enabled:
                return
            if not self._should_create_backup():
                return
            password = self._encryption_password(cfg)
            if not password and cfg.encrypt_method != 'none':
                logger.warning('Scheduled backup skipped: no password available')
                return
            logger.info('Running scheduled daily backup...')
            ok, result = self._create_full_backup(password=password)
            if ok:
                ret = cfg.daily_backup_retention_count or 4
                self._cleanup_old_backups(ret)
            else:
                logger.error('Scheduled backup failed: %s', result)
        except Exception as e:
            logger.exception('Scheduled backup error: %s', e)
            raise
