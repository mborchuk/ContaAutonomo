#!/usr/bin/env python3
"""
Module Manager - Core module loading and management system.

Discovers, loads, and manages application modules.
Each module lives in modules/<name>/ with an index.py that defines a class
inheriting from BaseModule.
"""

import json
import os

from contaautonomo import paths
from contaautonomo.security.login import login_required
import logging

logger = logging.getLogger(__name__)


def _sanitize_log(value):
    """Strip control characters to prevent log injection."""
    if not isinstance(value, str):
        value = str(value)
    return value.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
import importlib
import importlib.util
from abc import ABC, abstractmethod
from contaautonomo.utils.db_helpers import db_get
from contaautonomo.utils.timeutil import utcnow

from contaautonomo.utils.constants import invoice_locked
from contaautonomo.core import core_functions
from contaautonomo.core.functions import FunctionRegistry


def valid_capability(cap):
    """The capability contract: a dict with a string 'type' and a callable
    'action' (see BaseModule.get_capabilities)."""
    return (isinstance(cap, dict) and isinstance(cap.get('type'), str)
            and bool(cap['type']) and callable(cap.get('action')))


class BaseModule(ABC):
    """
    Base class for all modules. Every module must inherit from this
    and implement the required methods.
    """

    def __init__(self, core):
        """
        Initialize module with core services.

        Args:
            core: CoreServices instance providing db, app, settings access, etc.
        """
        self.core = core
        self.logger = logging.getLogger(f'module.{self.module_id}')

    def log(self, action, details=None, category=None, level='info'):
        """Write an activity log entry (System → Logs) through the core
        function `log.write`, with this module as the source.

        `action` is what happened, snake_case and past tense
        ('expense_created'); `category` the area the Logs page filters by
        (LOG_CATEGORIES; default the module id); `level` info, warning or
        error. A dict in `details` is stored as compact JSON. Never raises: a
        logging problem is reported in the server log and the caller goes on.
        """
        if isinstance(details, (dict, list)):
            details = json.dumps(details, ensure_ascii=False, separators=(', ', ': '),
                                 default=str)
        elif details is not None:
            details = str(details)
        if details and len(details) > core_functions.LOG_MAX_DETAILS:
            details = details[:core_functions.LOG_MAX_DETAILS - 1] + '…'
        try:
            self.core.functions.call('log.write', source=self.module_id, action=action,
                                     details=details, category=category, level=level)
        except Exception:
            self.logger.exception('Could not write the activity log entry %r', action)

    @property
    @abstractmethod
    def module_id(self):
        """Unique module identifier (e.g., 'tax_management')"""
        pass

    @property
    @abstractmethod
    def name(self):
        """Human-readable module name (e.g., 'Tax Management')"""
        pass

    @property
    def description(self):
        """Module description"""
        return ''

    @property
    def version(self):
        """Module version"""
        return '0.1.0'

    # Enabled on an installation that has never toggled the module.
    enabled_by_default = False

    @property
    def dependencies(self):
        """What must be enabled for this module to work correctly: module ids
        or roles (see `provides`). A role is satisfied by any enabled module
        that provides it. Returns a list of strings (default: none)."""
        return []

    @property
    def provides(self):
        """Module ids this module can stand in for, e.g. ['expenses'] for an
        alternative expenses module. Every module fills its own id already.
        Returns a list of module ids (default: none)."""
        return []

    def get_functions(self):
        """Registry functions this module provides: a list of
        `functions.Function` — name, summary, parameters (`functions.Param`),
        what it returns, flags, the callable and an optional browser route.
        Other code calls them by name through `core.functions.call(name, ...)`,
        so a module that declares the same names can replace this one.

        The first provider to register a name owns it (the core, then modules
        in load order); a later declaration of the same name is not used and
        shows as a warning on this module's card. Read on every lookup: return
        the same declarations whatever the state, and raise inside a function
        when it cannot run (`functions.FunctionUnavailable`)."""
        return []

    @property
    def interface(self):
        """Attribute names other modules use on this module (methods, model
        classes). A module that `provides` this one's id must have all of
        them, or it is not used in its place. Returns a list (default: none)."""
        return []

    @property
    def nav_items(self):
        """
        Navigation menu items. Return list of dicts:
        [{'label': 'Tax Forms', 'endpoint': 'tax_management.tax_forms_index', 'icon': '📋'}]
        """
        return []

    @property
    def settings_panels(self):
        """
        Settings panels to add. Return list of dicts:
        [{'tab_id': 'tax_settings', 'tab_label': 'Tax Settings', 'template': 'tax_management/settings.html'}]
        If empty, no settings tab is added.
        """
        return []

    def register_models(self, db):
        """
        Register database models. Called once during module loading.
        Models should be defined as classes inside the module and returned here.

        Returns:
            dict: {'ModelName': ModelClass, ...}
        """
        return {}

    def register_routes(self, app):
        """
        Register Flask routes. Use self.blueprint to define routes,
        then register the blueprint here.
        """
        pass

    def register_template_filters(self, app):
        """Register any Jinja2 template filters"""
        pass

    def get_api_routes(self):
        """
        Contribute REST endpoints to the /api/v1 API (served by the 'api' module).

        Only called for enabled modules, so endpoints are automatically
        module-aware (a disabled module exposes nothing).

        Returns:
            list of dicts, each describing one endpoint:
              - 'path': sub-path under /api/v1/ (e.g. 'expenses') — no leading slash
              - 'methods': list of HTTP verbs (default ['GET'])
              - 'handler': callable(request, **path_params) -> (data, status)
                           where `data` is a JSON-serializable object and `status`
                           is an int HTTP code. May also return a Flask Response.
              - 'summary': short description for the OpenAPI manifest (optional)

        Example:
            return [
                {'path': 'expenses', 'methods': ['GET'],
                 'handler': self._api_list_expenses,
                 'summary': 'List expenses'},
            ]
        """
        return []

    def on_enable(self):
        """Called when module is enabled. Use for DB table creation, etc."""
        pass

    def on_disable(self):
        """Called when module is disabled."""
        pass

    def on_modules_loaded(self):
        """Called once per start, after every enabled module has loaded and
        created its tables (still inside the start-up lock, before the
        scheduler starts). For work that needs other modules' tables."""
        pass

    def get_dashboard_panels(self):
        """
        Return dashboard panel data if module contributes to dashboard.
        Returns:
            list of dicts: [{'template': 'tax_management/dashboard_panel.html', 'data': {...}, 'order': 10}]
        """
        return []

    def get_header_widgets(self):
        """
        Return widgets for the top bar shown above every page (for example
        a search box or a notifications bell).

        Returns:
            list of dicts: [{'id': 'notifications', 'template': 'notify_header_widget.html',
                             'data': {...}, 'order': 10, 'position': 'end'}]

        ``template`` is a module-prefixed file name found through the
        blueprint's template folder; it is included with ``data`` in the
        context. ``position`` is ``'end'`` (right, the default) or ``'start'``
        (left). Lower ``order`` comes first. Called on every page render, so
        keep it cheap.
        """
        return []

    def get_capabilities(self):
        """
        Declare capabilities this module provides for cross-module interaction.

        Returns a list of capability dicts. Each must have at least:
          - 'type': capability type string (e.g. 'pdf_sign', 'ocr', 'email_send')
          - 'action': callable(context) that performs the action

        Optional keys for filtering:
          - 'method': sub-type (e.g. 'visual', 'digital', 'x509')
          - 'name': human-readable label
          - 'accepts': list of file types (e.g. ['pdf', 'jpg'])
          - any other keys for filtering

        Example:
            return [
                {
                    'type': 'pdf_sign',
                    'method': 'visual',
                    'name': 'Visual Signature',
                    'accepts': ['pdf'],
                    'action': self._sign_visual,
                },
            ]
        """
        return []

    def get_report_sections(self):
        """
        Return report section generators if module contributes to reports.
        Returns:
            list of dicts: [{'id': 'ss_payments', 'title': 'Social Security', 'generator': callable}]
        """
        return []

    def filter_invoice_pdf(self, invoice, pdf_bytes):
        """Return the invoice PDF bytes, optionally changed (for example the
        Verifactu module adds the AEAT QR code). Called for every generated
        invoice PDF; return `pdf_bytes` unchanged when not relevant."""
        return pdf_bytes

    def render_settings_template(self, filename, **context):
        """Render `templates/<filename>` from this module's folder, auto-escaped.

        Use it in get_settings_html instead of building HTML with f-strings:
        stored values are escaped, and the shared `_secret_field.html` macro
        can be imported. Works for modules without a blueprint.
        """
        from flask import render_template_string
        module_dir = getattr(type(self), 'module_dir', None)  # set by discovery
        if not module_dir:
            import inspect
            module_dir = os.path.dirname(inspect.getfile(type(self)))
        folder = os.path.join(module_dir, 'templates')
        with open(os.path.join(folder, filename), encoding='utf-8') as f:
            source = f.read()
        return render_template_string(source, **context)

    def get_settings_html(self, settings):
        """
        Return HTML to inject into a settings tab.
        Called when rendering the settings page.

        Args:
            settings: The Settings model instance

        Returns:
            str or None: HTML string to inject, or None
        """
        return None

    @property
    def settings_tab(self):
        """
        Which settings tab this module's settings appear in.
        Return 'general', 'security', or any custom tab id.
        Default: 'general'
        """
        return 'general'

    def save_settings(self, settings, form):
        """
        Handle saving module-specific settings from the General Settings form.
        Called during settings POST.

        Args:
            settings: The Settings model instance
            form: The request.form data
        """
        pass

    def get_tax_obligations(self, context):
        """
        Contribute to the Tax Obligations panel on the dashboard.
        Called with context dict containing: current_year, base_currency,
        exchange_rates, settings, vat_collected, currency_symbol.

        Returns:
            dict or None with keys:
                - summary_columns: list of {'label': str, 'value': float} for the top summary row
                - breakdown_rows: list of {'label': str, 'amount': float} for the tax breakdown table
                - notes: list of str for the notes section
                - deductions: float — amount to subtract from income for taxable_income
                - tax_total: float — total tax amount this module contributes
        """
        return None

    def calculate_income_tax(self, context):
        """
        The dashboard's income tax for the year.

        The core has no income tax scale: the country's tax module provides
        it. Only the first module that returns a result is used; when none
        does, the dashboard shows no income tax and says that no income tax
        module is enabled.

        Args:
            context: dict with keys:
                - taxable_income: float
                - settings: Settings model instance
                - base_currency: str (e.g. 'EUR')
                - currency_symbol: str (e.g. '€')

        Returns:
            dict or None. If dict, must contain:
                - income_tax: float — total income tax amount
                - irpf_breakdown: list of dicts with keys:
                    bracket (str), rate (number), amount (float),
                    tax (float), active (bool)
                - label: str — name for the tax (e.g. 'Income Tax (PIT)')
            Return None when this module does not calculate it.
        """
        return None

    def calculate_vat(self, context):
        """
        Override the default VAT collection calculation.

        If a module returns a non-None result, it replaces the built-in
        VAT calculation. Only the first module that returns a result is used.

        Args:
            context: dict with keys:
                - invoices: every invoice dated this year except cancelled
                  ones, each with `amount_base` (amount in the base currency)
                - settings: Settings model instance
                - base_currency: str

        Returns:
            dict or None. If dict, must contain:
                - vat_collected: float — total VAT collected
                - vat_rate: float — rate used (e.g. 0.21)
                - label: str — name for the tax (e.g. 'VAT', 'IVA', 'PTU')
            Return None to use the default calculation.
        """
        return None

    def get_invoice_actions(self, invoice):
        """
        Provide extra action buttons/forms for the invoice view page.
        Called by core when rendering an invoice.

        Args:
            invoice: Invoice model instance

        Returns:
            list of str: rendered HTML snippets to inject into the actions bar
        """
        return []

    def get_invoice_view_panels(self, invoice):
        """
        Provide extra content panels for the invoice view page.
        Rendered below the action buttons. Use for comments, history, etc.

        Args:
            invoice: Invoice model instance

        Returns:
            list of str: rendered HTML snippets (full sections/panels)
        """
        return []

    def get_create_form_html(self):
        """
        Return HTML to inject into the invoice create form.
        Called when rendering the create invoice page.

        Returns:
            str or None: HTML string to inject before the submit button
        """
        return None

    def on_invoice_created(self, invoice, request):
        """
        Called after a new invoice is created and committed.
        Modules can process their custom form fields here.

        Args:
            invoice: the newly created Invoice instance (already committed)
            request: Flask request object (access form data and files)
        """
        pass

    def get_edit_form_html(self, invoice):
        """
        Return HTML to inject into the invoice edit form.
        Called when rendering the edit invoice page.

        Args:
            invoice: the Invoice being edited

        Returns:
            str or None: HTML string to inject before the submit button
        """
        return None

    def on_invoice_updated(self, invoice, request):
        """
        Called after an existing invoice is updated and committed.
        Modules can process their custom form fields here.

        Args:
            invoice: the updated Invoice instance (already committed)
            request: Flask request object (access form data and files)
        """
        pass

    def on_invoice_issued(self, invoice, request):
        """
        F2 — called when a draft invoice becomes ISSUED, before the transition
        commits. Unlike the swallowed panel hooks, a raise here ABORTS the issue
        (transactional) so compliance modules (e.g. verifactu) can veto.
        """
        pass

    def on_invoice_rectified(self, new_invoice, original, request):
        """
        F2 — called when a rectificative draft is created from an issued invoice,
        before commit. A raise aborts the rectification. `original` is never
        mutated.
        """
        pass

    def on_invoice_annulled(self, invoice, request):
        """
        F2 — called when an issued invoice is annulled (marked cancelled), before
        commit. A raise aborts the annulment.
        """
        pass

    def on_invoice_deleted(self, invoice):
        """
        Called when a draft invoice is deleted, before the delete is committed.
        Delete this module's rows that reference the invoice (the database
        enforces foreign keys, so a remaining row blocks the delete). A raise
        aborts the delete.
        """
        pass

    def get_invoice_templates(self):
        """
        Return invoice PDF templates provided by this module.

        Returns:
            list[dict]: each dict has:
                - 'id': unique template identifier (used in Settings.invoice_template)
                - 'name': human-readable name (shown in dropdown)
                - 'path': absolute path to the .py template file, or
                - 'render': callable(invoice, customer, settings) -> PDF bytes,
                  or None when the template no longer exists (the core then
                  falls back to the default template)
        """
        return []

    def get_invoice_blocks(self):
        """
        Return blocks this module adds to invoice layouts built with the invoice
        designer (for example the Verifactu tax QR). The designer lists them,
        lets the user place them within the allowed positions, and renders them
        when it builds an invoice PDF.

        Returns:
            list[dict]: each dict has:
                - 'id': unique block id (str), stored in the template config
                - 'label': name shown in the designer
                - 'help': optional rules shown under the block (str)
                - 'required': True = must be on the invoice (cannot be hidden);
                  False = suggested (shown by default, can be hidden)
                - 'slots': allowed positions, e.g. ['top-center', 'top-left']
                - 'default_slot': the suggested position (one of 'slots')
                - 'options': optional list of choices, each
                  {'id', 'label', 'choices': [[value, text], ...], 'default'}
                - 'render': callable(invoice, ctx) -> list of ReportLab
                  flowables ([] to show nothing, e.g. for a draft). ctx has
                  'slot', 'align' ('left'|'center'|'right'), 'options' (the
                  chosen values), 'font', 'font_bold' and 'preview' (True in
                  the designer preview, where `invoice` is sample data).
        """
        return []

    def get_field_labels(self):
        """
        Override UI labels for core fields.
        Country-specific modules can rename fields to match local terminology.

        Returns:
            dict: field_name -> label string, e.g. {'nie_number': 'PESEL'}
        """
        return {}

    def get_auth_providers(self):
        """Return auth providers this module offers.

        Modules can implement this to add external authentication methods
        (Google, Azure AD, Cognito, SAML, etc.).

        Returns:
            list[AuthProvider]: provider instances to register with AuthService

        Example:
            from contaautonomo.security.auth import AuthProvider, AuthResult

            class GoogleAuthProvider(AuthProvider):
                provider_id = 'google'
                display_name = 'Google Account'
                icon = '🔵'
                is_external = True

                def authenticate(self, request):
                    # Handle OAuth callback
                    ...

                def get_login_form_html(self):
                    return '<a href="/auth/google/start" class="btn">Sign in with Google</a>'

            def get_auth_providers(self):
                return [GoogleAuthProvider(self.core)]
        """
        return []

    def on_user_authenticated(self, identity):
        """Called after a user successfully authenticates (any provider).

        Args:
            identity: dict with user info — at minimum {'provider': '...'}
                      May also include 'name', 'email', 'avatar_url', etc.
        """
        pass

    def on_user_logout(self):
        """Called when a user logs out."""
        pass


class FileStorageBackend:
    """
    Abstract file storage backend.
    Modules can replace the default backend via CoreServices.set_storage_backend().
    """

    def save(self, file_data, relative_path):
        """
        Save file data to storage.

        Args:
            file_data: file-like object (e.g., from request.files) or bytes
            relative_path: path relative to app root (e.g., 'documents_files/20260315_doc.pdf')

        Returns:
            str: the storage key/path used to retrieve the file later
        """
        raise NotImplementedError

    def delete(self, storage_key):
        """
        Delete a file from storage.

        Args:
            storage_key: the key returned by save()
        """
        raise NotImplementedError

    def get(self, storage_key):
        """
        Get file content.

        Args:
            storage_key: the key returned by save()

        Returns:
            tuple: (file_bytes, filename) or None
        """
        raise NotImplementedError

    def send(self, storage_key, download_name=None):
        """
        Send file as Flask response (for downloads).

        Args:
            storage_key: the key returned by save()
            download_name: filename for the download

        Returns:
            Flask response
        """
        raise NotImplementedError

    def exists(self, storage_key):
        """Check if file exists in storage"""
        raise NotImplementedError


class LocalStorageBackend(FileStorageBackend):
    """Default local filesystem storage"""

    def __init__(self, app_root):
        self.app_root = app_root

    def _full_path(self, relative_path):
        # Handle both relative and absolute paths (backward compatibility)
        if os.path.isabs(relative_path):
            return relative_path
        return os.path.join(self.app_root, relative_path)

    def save(self, file_data, relative_path):
        full_path = self._full_path(relative_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        if hasattr(file_data, 'save'):
            file_data.save(full_path)
        else:
            with open(full_path, 'wb') as f:
                f.write(file_data if isinstance(file_data, bytes) else file_data.read())
        return relative_path

    def delete(self, storage_key):
        full_path = self._full_path(storage_key)
        if os.path.exists(full_path):
            os.remove(full_path)

    def get(self, storage_key):
        full_path = self._full_path(storage_key)
        if not os.path.exists(full_path):
            return None
        with open(full_path, 'rb') as f:
            return f.read(), os.path.basename(storage_key)

    def send(self, storage_key, download_name=None):
        from flask import send_from_directory
        full = self._full_path(storage_key)
        directory = os.path.dirname(full)
        filename = os.path.basename(full)
        return send_from_directory(directory, filename, as_attachment=True,
                                   download_name=download_name or filename)

    def exists(self, storage_key):
        return os.path.exists(self._full_path(storage_key))


LOG_LEVELS = core_functions.LOG_LEVELS     # 'info', 'warning', 'error'
# The areas the Logs page filters by. A module may use its own id instead.
LOG_CATEGORIES = ('auth', 'settings', 'system', 'invoice', 'expense', 'bank', 'tax',
                  'report', 'backup', 'documents', 'ai', 'messages', 'verifactu')


def levels_from(min_level):
    """The levels at or above `min_level` ('warning' -> warning, error);
    every level for None or an unknown name."""
    if min_level not in LOG_LEVELS:
        return LOG_LEVELS
    return LOG_LEVELS[LOG_LEVELS.index(min_level):]


def _takes_level(writer):
    """Whether an activity logger's log() accepts level and source."""
    import inspect
    try:
        params = inspect.signature(writer.log).parameters
    except (TypeError, ValueError):
        return False
    return ('level' in params and 'source' in params) or any(
        p.kind is p.VAR_KEYWORD for p in params.values())


class ActivityLogger:
    """
    Base activity logger. Stores user/system activity entries.
    Modules can subclass or replace via CoreServices.set_activity_logger().
    """

    def log(self, action, category='system', details=None, user=None,
            level='info', source=None):
        """
        Log an activity entry.

        Args:
            action: what happened, snake_case, e.g. 'login', 'invoice_created'
            category: 'auth', 'invoice', 'expense', 'backup', 'settings', 'system', etc.
            details: optional extra info (str or dict)
            user: optional user identifier
            level: 'info', 'warning' or 'error'
            source: who wrote it: 'core' or a module id
        """
        pass

    def get_entries(self, limit=100, category=None, offset=0, min_level=None):
        """
        Retrieve log entries.

        Returns:
            list of dicts: [{'timestamp', 'action', 'category', 'details',
            'user', 'level', 'source'}, ...]
        """
        return []

    def clear(self, before=None):
        """Clear log entries, optionally only those before a given datetime."""
        pass


class FileActivityLogger(ActivityLogger):
    """Default file-based activity logger: one JSON-lines file per day."""

    def __init__(self, log_dir):
        import json as _json
        self._json = _json
        self._log_dir = os.path.join(log_dir, 'logs')
        os.makedirs(self._log_dir, exist_ok=True)

    @property
    def log_dir(self):
        return self._log_dir

    @log_dir.setter
    def log_dir(self, path):
        self._log_dir = path
        os.makedirs(self._log_dir, exist_ok=True)

    def _today_file(self):
        from datetime import date
        return os.path.join(self._log_dir,
                            f'{date.today().isoformat()}.log')

    def log(self, action, category='system', details=None, user=None,
            level='info', source=None):
        try:
            det = details if isinstance(details, str) else (
                self._json.dumps(details, ensure_ascii=False)
                if details else None)
            entry = {
                'ts': utcnow().isoformat(),
                'action': action,
                'cat': category,
                'details': det,
                'user': user,
                'level': level or 'info',
                'src': source,
            }
            with open(self._today_file(), 'a', encoding='utf-8') as fh:
                fh.write(self._json.dumps(entry, ensure_ascii=False) + '\n')
        except Exception as e:
            logger.exception('FileLogger write error: %s', e)

    def get_entries(self, limit=100, category=None, offset=0,
                    date_from=None, date_to=None, search=None, min_level=None):
        """Read entries from log files, newest first. Entries written before
        levels existed are 'info'."""
        levels = levels_from(min_level)
        files = sorted(
            [f for f in os.listdir(self._log_dir) if f.endswith('.log')],
            reverse=True)
        if date_from:
            files = [f for f in files if f[:-4] >= date_from]
        if date_to:
            files = [f for f in files if f[:-4] <= date_to]
        entries = []
        skipped = 0
        for fname in files:
            if len(entries) >= limit:
                break
            fpath = os.path.join(self._log_dir, fname)
            try:
                with open(fpath, 'r', encoding='utf-8') as fh:
                    lines = fh.read().strip().split('\n')
            except Exception:
                continue
            for line in reversed(lines):
                if not line.strip():
                    continue
                try:
                    e = self._json.loads(line)
                except Exception:
                    continue
                if category and e.get('cat') != category:
                    continue
                if (e.get('level') or 'info') not in levels:
                    continue
                if search and search.lower() not in line.lower():
                    continue
                if skipped < offset:
                    skipped += 1
                    continue
                entries.append({
                    'timestamp': e.get('ts'),
                    'action': e.get('action'),
                    'category': e.get('cat', 'system'),
                    'details': e.get('details'),
                    'user': e.get('user'),
                    'level': e.get('level') or 'info',
                    'source': e.get('src'),
                })
                if len(entries) >= limit:
                    break
        return entries

    def get_categories(self):
        """Scan log files for unique categories."""
        cats = set()
        for fname in os.listdir(self._log_dir):
            if not fname.endswith('.log'):
                continue
            fpath = os.path.join(self._log_dir, fname)
            try:
                with open(fpath, 'r', encoding='utf-8') as fh:
                    for line in fh:
                        if line.strip():
                            try:
                                cats.add(
                                    self._json.loads(line).get('cat', 'system'))
                            except (ValueError, KeyError):
                                continue
            except OSError:
                continue
        return sorted(cats)

    def cleanup(self, retention_days):
        """Delete log files older than retention_days. 0 = keep all."""
        if retention_days <= 0:
            return
        from datetime import date, timedelta
        cutoff = (date.today() - timedelta(days=retention_days)).isoformat()
        for fname in os.listdir(self._log_dir):
            if fname.endswith('.log') and fname[:-4] < cutoff:
                try:
                    os.remove(os.path.join(self._log_dir, fname))
                except OSError:
                    continue

    def clear(self, before=None):
        if before:
            cutoff = before.strftime('%Y-%m-%d')
            for fname in os.listdir(self._log_dir):
                if fname.endswith('.log') and fname[:-4] < cutoff:
                    try:
                        os.remove(os.path.join(self._log_dir, fname))
                    except OSError:
                        continue
        else:
            for fname in os.listdir(self._log_dir):
                if fname.endswith('.log'):
                    try:
                        os.remove(os.path.join(self._log_dir, fname))
                    except OSError:
                        continue


class DbActivityLogger(ActivityLogger):
    """Database-backed activity logger: stores entries in an activity_log table."""

    def __init__(self, db, app):
        self._db = db
        self._app = app
        self._json = __import__('json')
        self._ensure_table()

    def _ensure_table(self):
        from sqlalchemy import text
        with self._app.app_context():
            with self._db.engine.connect() as conn:
                conn.execute(text('''
                    CREATE TABLE IF NOT EXISTS activity_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        timestamp TEXT NOT NULL,
                        action TEXT NOT NULL,
                        category TEXT DEFAULT 'system',
                        details TEXT,
                        user TEXT,
                        level TEXT DEFAULT 'info',
                        source TEXT
                    )
                '''))
                # Tables made before levels existed get the two columns.
                from sqlalchemy import inspect as _inspect
                have = {c['name'] for c in _inspect(conn).get_columns('activity_log')}
                for column, kind in (('level', "TEXT DEFAULT 'info'"), ('source', 'TEXT')):
                    if column not in have:
                        conn.execute(text(f'ALTER TABLE activity_log ADD COLUMN {column} {kind}'))
                conn.commit()

    def log(self, action, category='system', details=None, user=None,
            level='info', source=None):
        try:
            from sqlalchemy import text
            det = details if isinstance(details, str) else (
                self._json.dumps(details, ensure_ascii=False) if details else None)
            with self._db.engine.connect() as conn:
                conn.execute(text(
                    'INSERT INTO activity_log '
                    '(timestamp, action, category, details, user, level, source) '
                    'VALUES (:ts, :action, :cat, :det, :usr, :lvl, :src)'),
                    {'ts': utcnow().isoformat(), 'action': action,
                     'cat': category, 'det': det, 'usr': user,
                     'lvl': level or 'info', 'src': source})
                conn.commit()
        except Exception as e:
            logger.exception('DbLogger log error: %s', e)

    def get_entries(self, limit=100, category=None, offset=0,
                    date_from=None, date_to=None, search=None, min_level=None):
        from sqlalchemy import text
        clauses = []
        params = {}
        if min_level in LOG_LEVELS and min_level != 'info':
            levels = levels_from(min_level)
            clauses.append('COALESCE(level, \'info\') IN ('
                           + ', '.join(f':lv{i}' for i in range(len(levels))) + ')')
            params.update({f'lv{i}': lv for i, lv in enumerate(levels)})
        if category:
            clauses.append('category = :cat')
            params['cat'] = category
        if date_from:
            clauses.append('timestamp >= :df')
            params['df'] = date_from
        if date_to:
            clauses.append('timestamp <= :dt')
            params['dt'] = date_to + 'T23:59:59' if date_to and 'T' not in date_to else date_to
        if search:
            clauses.append("(action LIKE :s OR details LIKE :s)")
            params['s'] = f'%{search}%'
        where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
        sql = ('SELECT timestamp, action, category, details, user, level, source '
               f'FROM activity_log{where} ORDER BY id DESC LIMIT :lim OFFSET :off')
        params['lim'] = limit
        params['off'] = offset
        entries = []
        try:
            with self._db.engine.connect() as conn:
                rows = conn.execute(text(sql), params).fetchall()
            for r in rows:
                entries.append({
                    'timestamp': r[0], 'action': r[1],
                    'category': r[2] or 'system',
                    'details': r[3], 'user': r[4],
                    'level': r[5] or 'info', 'source': r[6],
                })
        except Exception as e:
            logger.exception('DbLogger get_entries error: %s', e)
        return entries

    def get_categories(self):
        from sqlalchemy import text
        try:
            with self._db.engine.connect() as conn:
                rows = conn.execute(text(
                    'SELECT DISTINCT category FROM activity_log ORDER BY category')).fetchall()
            return [r[0] for r in rows if r[0]]
        except Exception as e:
            logger.exception('DbLogger get_categories error: %s', e)
            return []

    def cleanup(self, retention_days):
        if retention_days <= 0:
            return
        from datetime import date, timedelta
        from sqlalchemy import text
        cutoff = (date.today() - timedelta(days=retention_days)).isoformat()
        try:
            with self._db.engine.connect() as conn:
                conn.execute(text('DELETE FROM activity_log WHERE timestamp < :c'), {'c': cutoff})
                conn.commit()
        except Exception as e:
            logger.exception('DbLogger cleanup error: %s', e)

    def clear(self, before=None):
        from sqlalchemy import text
        try:
            with self._db.engine.connect() as conn:
                if before:
                    conn.execute(text('DELETE FROM activity_log WHERE timestamp < :b'),
                                 {'b': before.strftime('%Y-%m-%dT%H:%M:%S')})
                else:
                    conn.execute(text('DELETE FROM activity_log'))
                conn.commit()
        except Exception as e:
            logger.exception('DbLogger clear error: %s', e)


class TaskScheduler:
    """
    Lightweight in-process task scheduler.

    Modules register periodic jobs via core.scheduler.add_job().
    The scheduler runs a single daemon thread that checks every 30 s
    which jobs are due and executes them inside an app context.

    Job types:
        'interval' – run every *interval* seconds
        'daily'    – run once per day at *time_str* (HH:MM, 24-h, local)

    One runner per deployment: every gunicorn worker starts a scheduler, but
    only the process holding an exclusive lock on *lock_path* (default
    ``app.config['SCHEDULER_LOCK_PATH']``) runs jobs. The others keep retrying, so
    when the leader exits another worker takes over.

    With *db*, each finished run is also stored in the table ``scheduler_run``
    (the last RUNS_KEPT per job), so Scheduled Tasks shows the same last run,
    error and history on every worker and after a restart.
    """

    RUNS_KEPT = 10

    def __init__(self, app, lock_path=None, db=None):
        self._app = app
        self._jobs = {}          # job_id -> dict
        self._lock = __import__('threading').Lock()
        self._running = False
        self._thread = None
        self._lock_path = (lock_path
                           or app.config.get('SCHEDULER_LOCK_PATH')
                           or os.path.join(app.instance_path, 'scheduler.lock'))
        self._leader_file = None
        self._db = db

    # ---- public API used by modules ----

    def add_job(self, job_id, func, job_type='interval',
                interval=3600, time_str='03:00', description='', timeout=3600,
                schedule=None):
        """
        Register a periodic job.

        Args:
            job_id:      unique string, e.g. 'backup.daily'
            func:        callable (no args) to execute
            job_type:    'interval' | 'daily'
            interval:    seconds between runs (for 'interval' type)
            time_str:    'HH:MM' local time (for 'daily' type)
            description: human-readable label
            timeout:     max seconds a single run may take before being
                         abandoned so it can't block the scheduler forever
            schedule:    optional callable (no args) for a job that wakes
                         often and decides itself when to work, from a
                         setting in the database: returns {'label',
                         'last_run', 'next_run'} (each optional; times as
                         datetimes) — what Scheduled Tasks shows instead of
                         the wake-up interval and this process's own runs
        """
        with self._lock:
            self._jobs[job_id] = {
                'func': func,
                'type': job_type,
                'interval': interval,
                'time_str': time_str,
                'description': description,
                'timeout': timeout,
                'schedule': schedule,
                'last_run': None,
                'next_run': self._calc_next(job_type, interval, time_str),
                'running': False,
                'last_error': None,
                'history': [],  # last runs: {ran_at, duration_ms, error}
            }

    def remove_job(self, job_id):
        """Unregister a job."""
        with self._lock:
            self._jobs.pop(job_id, None)

    def get_jobs(self):
        """Return a snapshot list of registered jobs (safe for templates).
        A job with a `schedule` callable reports its own label, last and next
        run (`schedule_label`; times replace the scheduler's), read outside
        the lock; a callable that fails leaves the scheduler's values."""
        with self._lock:
            out = []
            schedules = {}
            for jid, j in self._jobs.items():
                if j.get('schedule'):
                    schedules[jid] = j['schedule']
                out.append({
                    'id': jid,
                    'description': j['description'],
                    'type': j['type'],
                    'interval': j['interval'],
                    'time_str': j['time_str'],
                    'last_run': j['last_run'].isoformat() if j['last_run'] else None,
                    'next_run': j['next_run'].isoformat() if j['next_run'] else None,
                    'running': j['running'],
                    'last_error': j['last_error'],
                    'history': list(j.get('history', [])),
                    'schedule_label': None,
                })
        self._apply_stored_runs(out)
        for job in out:
            if job['id'] in schedules:
                self._apply_schedule(job, schedules[job['id']])
        return out

    # ---- stored runs (table scheduler_run) ----

    @staticmethod
    def _runs_table(conn):
        """Created when first needed (a restored database may not have it)."""
        from sqlalchemy import text
        conn.execute(text('''
            CREATE TABLE IF NOT EXISTS scheduler_run (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                ran_at TEXT NOT NULL,
                duration_ms INTEGER,
                error TEXT
            )
        '''))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_scheduler_run_job '
                          'ON scheduler_run (job_id, id)'))

    def _store_run(self, jid, run):
        """Keep one finished run; never raises (the run itself is done)."""
        if self._db is None:
            return
        from sqlalchemy import text
        try:
            with self._app.app_context(), self._db.engine.begin() as conn:
                self._runs_table(conn)
                conn.execute(text('INSERT INTO scheduler_run (job_id, ran_at, duration_ms, error) '
                                  'VALUES (:job, :ran_at, :ms, :error)'),
                             {'job': jid, 'ran_at': run['ran_at'], 'ms': run['duration_ms'],
                              'error': run['error']})
                conn.execute(text('DELETE FROM scheduler_run WHERE job_id = :job AND id NOT IN '
                                  '(SELECT id FROM scheduler_run WHERE job_id = :job '
                                  'ORDER BY id DESC LIMIT :keep)'),
                             {'job': jid, 'keep': self.RUNS_KEPT})
        except Exception:
            logger.warning('Scheduler: the run of %s could not be stored', jid, exc_info=True)

    def _apply_stored_runs(self, jobs):
        """Last run, error and history from scheduler_run, which every worker
        reads; a job's next run then follows its stored last run."""
        if self._db is None or not jobs:
            return
        from sqlalchemy import text
        try:
            with self._db.engine.begin() as conn:
                self._runs_table(conn)
                rows = conn.execute(text('SELECT job_id, ran_at, duration_ms, error '
                                         'FROM scheduler_run ORDER BY id')).fetchall()
        except Exception:
            logger.warning('Scheduler: stored runs could not be read', exc_info=True)
            return
        stored = {}
        for job_id, ran_at, ms, error in rows:
            stored.setdefault(job_id, []).append(
                {'ran_at': ran_at, 'duration_ms': ms, 'error': error})
        for job in jobs:
            runs = stored.get(job['id'])
            if not runs:
                continue
            last = runs[-1]
            if job['last_run'] and job['last_run'] > last['ran_at']:
                continue  # this process ran it after the stored run (store failed)
            job['history'] = runs[-self.RUNS_KEPT:]
            job['last_run'] = last['ran_at']
            job['last_error'] = last['error']
            if job['type'] == 'interval':
                from datetime import datetime, timedelta
                job['next_run'] = (datetime.fromisoformat(last['ran_at'])
                                   + timedelta(seconds=job['interval'])).isoformat()

    @staticmethod
    def _apply_schedule(job, schedule):
        try:
            info = schedule() or {}
        except Exception:
            logger.warning('Scheduler: the schedule of %s could not be read', job['id'],
                           exc_info=True)
            return
        job['schedule_label'] = info.get('label')
        for key in ('last_run', 'next_run'):
            if key in info:
                job[key] = info[key].isoformat() if info[key] else None

    def get_history(self, job_id, limit=10):
        """Return the recent run history for a job (most recent last)."""
        with self._lock:
            j = self._jobs.get(job_id)
            return list(j.get('history', []))[-limit:] if j else []

    def start(self):
        """Start the scheduler background thread (idempotent)."""
        if self._running:
            return
        self._running = True
        import threading
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name='task-scheduler')
        self._thread.start()

    def stop(self):
        """Signal the scheduler to stop; leadership is released when the
        loop exits (after any running job), or when the process ends."""
        self._running = False

    @property
    def is_leader(self):
        """True when this process runs the scheduled jobs."""
        return self._leader_file is not None

    def _try_lead(self):
        """Take the deployment-wide scheduler lock if it is free."""
        if self._leader_file is not None:
            return True
        try:
            import fcntl
        except ImportError:  # no flock (Windows): single-process deployment
            self._leader_file = False
            return True
        os.makedirs(os.path.dirname(self._lock_path), exist_ok=True)
        f = open(self._lock_path, 'a')
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._leader_file = f
        logger.info('Scheduler: this process (pid %s) runs scheduled jobs',
                    os.getpid())
        return True

    def _release_lead(self):
        f, self._leader_file = self._leader_file, None
        if f:
            f.close()  # closing the descriptor releases the flock

    # ---- internals ----

    def _calc_next(self, job_type, interval, time_str):
        from datetime import datetime, timedelta
        now = datetime.now()
        if job_type == 'daily':
            h, m = (int(x) for x in time_str.split(':'))
            target = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if target <= now:
                target += timedelta(days=1)
            return target
        else:
            return now + timedelta(seconds=interval)

    def _loop(self):
        import time as _time
        try:
            while self._running:
                if self._try_lead():
                    self._tick()
                _time.sleep(30)
        finally:
            self._release_lead()

    def _tick(self):
        from datetime import datetime
        now = datetime.now()
        with self._lock:
            due = [(jid, j) for jid, j in self._jobs.items()
                   if j['next_run'] and j['next_run'] <= now and not j['running']]
        for jid, j in due:
            self._run_job(jid, j)

    def _run_job(self, jid, j):
        from datetime import datetime
        import threading
        import time as _time
        _started = _time.time()
        with self._lock:
            j['running'] = True

        # Run the job body in a separate daemon thread so a hung job (slow S3,
        # an AI parse that never returns) can't block the scheduler indefinitely.
        result = {'error': None}

        def _execute():
            try:
                with self._app.app_context():
                    j['func']()
            except Exception as e:
                result['error'] = str(e)
                logger.exception('Scheduler job %s failed: %s', jid, e)

        timeout = j.get('timeout', 3600)
        worker = threading.Thread(target=_execute, name=f'job:{jid}', daemon=True)
        worker.start()
        worker.join(timeout=timeout)

        try:
            if worker.is_alive():
                # The thread keeps running (daemon) but we stop waiting on it and
                # schedule the next run so other jobs aren't starved.
                j['last_error'] = f'Job timed out after {timeout}s'
                logger.error('Scheduler job %s timed out after %ss', jid, timeout)
            else:
                j['last_error'] = result['error']
        finally:
            with self._lock:
                j['running'] = False
                j['last_run'] = datetime.now()
                j['next_run'] = self._calc_next(
                    j['type'], j['interval'], j['time_str'])
                # Keep a bounded in-memory run history for the Scheduled Tasks page.
                hist = j.setdefault('history', [])
                run = {
                    'ran_at': j['last_run'].isoformat(),
                    'duration_ms': int((_time.time() - _started) * 1000),
                    'error': j['last_error'],
                }
                hist.append(run)
                del hist[:-self.RUNS_KEPT]
            self._store_run(jid, run)


class CoreServices:
    """
    Services provided by the core to modules.
    This is the standardized interface modules use to interact with the core.
    """

    def __init__(self, app, db):
        self.app = app
        self.db = db
        self._settings_model = None
        self._invoice_model = None   # set by ModuleManager.register_core_functions
        self._module_enabled_model = None
        self._module_manager = None
        # MessageCenter (message_center.py) and InvoicePdf (invoice_pdf.py),
        # set by register_core_functions.
        self.message_center = None
        self.invoice_pdf = None
        self._storage_backend = LocalStorageBackend(paths.data_dir())
        self._activity_logger = FileActivityLogger(paths.data_dir())
        self._activity_listeners = []
        self._scheduler = TaskScheduler(app, db=db)

    @property
    def module_manager(self):
        """Get the ModuleManager instance"""
        return self._module_manager

    @property
    def functions(self):
        """The function registry (functions.py): `call(name, ...)`,
        `available(name)`, `find(...)`."""
        return self._module_manager.functions if self._module_manager else None

    @property
    def app_path(self):
        """The data folder: database and keys under instance/, logs/,
        backups/ and the uploaded files (`contaautonomo.paths`). Before the
        core moved into the package it was also the code's folder."""
        return paths.data_dir()

    def data_years(self):
        """Years to offer in year pickers: every year with an invoice or an
        expense, plus the current year. Newest first."""
        from datetime import date
        from sqlalchemy import extract, select
        tables = self.db.metadata.tables   # no import of app (avoids a cycle)
        years = {date.today().year}
        for table, column in (('invoice', 'invoice_date'), ('expense', 'expense_date')):
            if table not in tables:
                continue
            col = tables[table].c[column]
            rows = self.db.session.execute(
                select(extract('year', col)).where(col.isnot(None)).distinct())
            years.update(int(y) for (y,) in rows if y is not None)
        return sorted(years, reverse=True)

    def get_settings(self):
        """Get application settings"""
        if self._settings_model:
            return self._settings_model.query.first()
        return None

    def get_upload_path(self, subfolder):
        """
        Get a safe upload path for module files.
        Creates the directory if it doesn't exist.
        """
        path = os.path.join(paths.data_dir(), subfolder)
        os.makedirs(path, exist_ok=True)
        return path

    def deployment_key_path(self, env_var, file_name):
        """Where the key file of `env_var` lives: `<env_var>_FILE` from the
        environment or app.config when set, else `instance/<file_name>`."""
        override = f'{env_var}_FILE'
        return (os.environ.get(override, '').strip() or self.app.config.get(override)
                or os.path.join(self.app.instance_path, file_name))

    def deployment_key(self, env_var, purpose, file_name):
        """A per-deployment secret: the `env_var` environment variable, else a
        key file created on first use, readable by the owner only. The module
        that needs the key names it and its file (`file_name` under
        `instance/`, moved with `<env_var>_FILE`); the core knows no module's
        keys.

        Used for keys that must outlive `SECRET_KEY` rotation (backup
        encryption, Verifactu signatures). `purpose` names the key in the
        warning logged when the file is created.
        """
        key = os.environ.get(env_var, '').strip()
        if key:
            return key
        path = self.deployment_key_path(env_var, file_name)
        if not os.path.exists(path):
            import secrets
            os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(secrets.token_urlsafe(32) + '\n')
            logger.warning('Created %s key file %s — keep a copy in a password '
                           'manager: it cannot be recreated if lost', purpose, path)
        with open(path) as f:
            return f.read().strip()

    def flash(self, message, category='info'):
        """Flash a message to the user"""
        from flask import flash
        flash(message, category)

    def login_required(self, f):
        """Decorator: require login for a route"""
        return login_required(f)

    # --- File Storage ---

    @property
    def storage(self):
        """Get the active file storage backend"""
        return self._storage_backend

    def set_storage_backend(self, backend):
        """
        Replace the file storage backend.
        Called by storage modules (e.g., external_storage) to override default local storage.

        Args:
            backend: FileStorageBackend instance
        """
        self._storage_backend = backend

    def save_file(self, file_data, subfolder, filename):
        """
        Save a file using the active storage backend.

        Args:
            file_data: file-like object or bytes
            subfolder: e.g., 'documents_files', 'expenses_files'
            filename: target filename (already sanitized)

        Returns:
            str: storage key for later retrieval
        """
        # A key is stored in the database, so it is the same on every system
        # (a backup may move between them): '/', also on Windows.
        relative_path = f'{subfolder}/{filename}'
        return self._storage_backend.save(file_data, relative_path)

    def delete_file(self, storage_key):
        """Delete a file using the active storage backend"""
        if storage_key:
            self._storage_backend.delete(storage_key)

    def send_file(self, storage_key, download_name=None):
        """Send a file as download response using the active storage backend"""
        return self._storage_backend.send(storage_key, download_name)

    def file_exists(self, storage_key):
        """Check if a file exists in the active storage"""
        return self._storage_backend.exists(storage_key) if storage_key else False

    def preview_file(self, storage_key, filename=None):
        """
        Return a Flask Response that displays the file inline in the browser.
        Works with any storage backend (local, S3, GCS, Google Drive).

        Args:
            storage_key: the key returned by save_file / storage.save
            filename: optional original filename (used to detect MIME type)

        Returns:
            Flask Response or None if file not found
        """
        from flask import Response as _Response
        backend_name = type(self._storage_backend).__name__
        logger.info('[preview_file] key=%s, filename=%s, backend=%s',
                    storage_key, filename, backend_name)
        if not storage_key:
            logger.info('[preview_file] storage_key is empty/None')
            return None
        exists = self.file_exists(storage_key)
        logger.info('[preview_file] file_exists(%s) = %s', storage_key, exists)
        if not exists:
            return None
        result = self._storage_backend.get(storage_key)
        logger.info('[preview_file] backend.get() returned %s',
                    'data' if result else 'None')
        if not result:
            return None
        file_bytes, stored_name = result
        name = filename or stored_name or ''
        ext = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
        mime_map = {
            'pdf': 'application/pdf',
            'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
            'png': 'image/png', 'gif': 'image/gif',
            'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'xls': 'application/vnd.ms-excel',
            'doc': 'application/msword',
            'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        }
        mime = mime_map.get(ext, 'application/octet-stream')
        logger.info('[preview_file] serving %d bytes as %s', len(file_bytes), mime)
        return _Response(file_bytes, mimetype=mime,
                         headers={'Content-Disposition': 'inline'})

    # --- Activity Logging ---

    @property
    def activity_logger(self):
        """Get the active activity logger"""
        return self._activity_logger

    def set_activity_logger(self, logger):
        """
        Replace or wrap the activity logger.
        Called by modules that want to extend logging (e.g. remote logging).
        A logger whose `log()` does not take `level` and `source` (written
        before they existed) still works: it gets the first four arguments.

        Args:
            logger: ActivityLogger instance
        """
        self._activity_logger = logger

    def add_activity_listener(self, listener):
        """Call `listener(entry)` after every activity entry is written;
        `entry` is a dict with action, category, details, level, source.
        A listener that raises is logged and skipped: it never stops the
        entry or the other listeners."""
        if listener not in self._activity_listeners:
            self._activity_listeners.append(listener)

    def remove_activity_listener(self, listener):
        if listener in self._activity_listeners:
            self._activity_listeners.remove(listener)

    def log_activity(self, action, category='system', details=None, user=None,
                     level='info', source='core'):
        """
        Log a user or system activity.

        Args:
            action: e.g. 'login', 'invoice_created', 'backup_created'
            category: 'auth', 'invoice', 'expense', 'backup', 'settings', 'system'
            details: optional str or dict with extra info
            user: optional user identifier
            level: 'info' (default), 'warning' or 'error'
            source: 'core' (default) or the module id that writes it
        """
        level = level if level in LOG_LEVELS else 'info'
        writer = self._activity_logger
        if _takes_level(writer):
            writer.log(action, category, details, user, level=level, source=source)
        else:
            writer.log(action, category, details, user)
        entry = {'action': action, 'category': category, 'details': details,
                 'level': level, 'source': source}
        for listener in list(self._activity_listeners):
            try:
                listener(entry)
            except Exception:
                logger.exception('Activity listener %r failed', listener)

    def get_activity_log(self, limit=100, category=None, offset=0):
        """Retrieve activity log entries"""
        return self._activity_logger.get_entries(limit, category, offset)


    # --- Task Scheduler ---

    @property
    def scheduler(self):
        """Get the task scheduler"""
        return self._scheduler

    # --- Invoice Service (safe API for modules) ---

    @property
    def invoice_service(self):
        """Get the invoice service for safe module access to invoices.

        Provides read/write operations with built-in protection:
        - PAID invoices cannot be modified or deleted
        - All mutations are logged
        - PDF attachment/replacement is supported

        Usage from modules:
            svc = self.core.invoice_service
            inv = svc.get(invoice_id)
            svc.attach_pdf(invoice_id, file_data, filename)
        """
        if not hasattr(self, '_invoice_service'):
            self._invoice_service = InvoiceService(self)
        return self._invoice_service

    # --- Currency Service (exchange rates API for modules) ---

    @property
    def currency_service(self):
        """Get the currency service for exchange rate operations.

        Provides:
        - get_rate(from, to, date) — single pair conversion rate
        - get_rates(currencies, base, date) — multiple rates at once
        - convert(amount, from, to, date) — convert an amount
        - register_provider(name, fn) — modules can add custom rate sources
        - set_active_provider(name) — switch to a custom provider

        Usage from modules:
            svc = self.core.currency_service
            rate, date = svc.get_rate('USD', 'EUR', '2026-03-17')
            amount_eur, rate, date = svc.convert(1000, 'USD', 'EUR', '2026-03-17')
        """
        if not hasattr(self, '_currency_service'):
            self._currency_service = CurrencyService(self)
        return self._currency_service


class CurrencyService:
    """Currency exchange rate API for modules.

    Wraps the built-in currency_converter.py and allows modules to register
    custom rate providers (e.g. a module that fetches rates from a bank API).

    Default provider: ECB (European Central Bank) with exchangerate-api fallback.

    Usage from modules:
        svc = self.core.currency_service

        # Get a single rate
        rate, actual_date = svc.get_rate('USD', 'EUR', '2026-03-17')

        # Get multiple rates
        rates = svc.get_rates(['USD', 'GBP', 'CZK'], base='EUR', date_str='2026-03-17')

        # Convert amount
        eur_amount = svc.convert(1000, 'USD', 'EUR', '2026-03-17')

        # Register a custom provider
        svc.register_provider('my_bank', my_rate_function)
        svc.set_active_provider('my_bank')
    """

    def __init__(self, core):
        self._core = core
        self._providers = {}
        self._active_provider = None  # None = use default (ECB)
        self._logger = logging.getLogger('currency_service')

    # --- Provider management ---

    def register_provider(self, name, provider_fn):
        """Register a custom exchange rate provider.

        Args:
            name: unique provider name (e.g. 'my_bank', 'nbu')
            provider_fn: callable(from_currency, to_currency, date_str) -> (rate, actual_date)
                         Must return (float, str) or (None, None) on failure.
                         date_str is 'YYYY-MM-DD'.
        """
        self._providers[name] = provider_fn
        self._logger.info('Registered currency provider: %s', name)
        self._core.log_activity(
            'currency_provider_registered', 'system',
            f'Currency provider registered: {name}')

    def unregister_provider(self, name):
        """Remove a custom provider."""
        self._providers.pop(name, None)
        if self._active_provider == name:
            self._active_provider = None
        self._logger.info('Unregistered currency provider: %s', name)

    def set_active_provider(self, name):
        """Set which provider to use. Pass None to revert to default (ECB).

        Args:
            name: provider name (must be registered) or None for default
        """
        if name is not None and name not in self._providers:
            raise ValueError(f'Unknown currency provider: {name}. '
                             f'Available: {list(self._providers.keys())}')
        self._active_provider = name
        label = name or 'default (ECB)'
        self._logger.info('Active currency provider set to: %s', label)

    @property
    def active_provider(self):
        """Name of the active provider, or None if using default."""
        return self._active_provider

    @property
    def available_providers(self):
        """List of registered provider names."""
        return list(self._providers.keys())

    # --- Rate fetching ---

    def get_rate(self, from_currency, to_currency, date_str):
        """Get exchange rate between two currencies.

        Tries the active custom provider first, falls back to default ECB.

        Args:
            from_currency: source currency code (e.g. 'USD')
            to_currency: target currency code (e.g. 'EUR')
            date_str: date in 'YYYY-MM-DD' format

        Returns:
            (rate, actual_date) — rate is float, actual_date is str 'YYYY-MM-DD'
            rate means: 1 unit of from_currency = rate units of to_currency
        """
        # Try custom provider
        if self._active_provider and self._active_provider in self._providers:
            try:
                rate, actual_date = self._providers[self._active_provider](
                    from_currency, to_currency, date_str)
                if rate is not None:
                    self._logger.debug(
                        '%s->%s on %s via %s: %s (date: %s)',
                        from_currency, to_currency, date_str,
                        self._active_provider, rate, actual_date)
                    return rate, actual_date
                self._logger.warning(
                    'Provider %s returned None for %s->%s on %s, falling back to default',
                    self._active_provider, from_currency, to_currency, date_str)
            except Exception as e:
                self._logger.exception(
                    'Provider %s failed for %s->%s on %s: %s — falling back to default',
                    self._active_provider, from_currency, to_currency, date_str, e)

        # Default: use built-in currency_converter
        return self._default_rate(from_currency, to_currency, date_str)

    def get_rates(self, currencies, base='EUR', date_str=None):
        """Get exchange rates for multiple currencies relative to a base.

        Args:
            currencies: list of currency codes (e.g. ['USD', 'GBP', 'CZK'])
            base: base currency (default 'EUR')
            date_str: date in 'YYYY-MM-DD' (default: today)

        Returns:
            dict: {currency_code: rate} where rate is units of currency per 1 base
        """
        if date_str is None:
            from datetime import date
            date_str = date.today().strftime('%Y-%m-%d')

        from contaautonomo.utils.currency_converter import get_multiple_exchange_rates
        return get_multiple_exchange_rates(date_str, currencies, base_currency=base)

    def convert(self, amount, from_currency, to_currency, date_str):
        """Convert an amount between currencies.

        Args:
            amount: numeric amount to convert
            from_currency: source currency code
            to_currency: target currency code
            date_str: date in 'YYYY-MM-DD'

        Returns:
            (converted_amount, rate, actual_date)

        Raises:
            ValueError: no rate is available for the pair on that date.
        """
        if from_currency == to_currency:
            return amount, 1.0, date_str

        rate, actual_date = self.get_rate(from_currency, to_currency, date_str)
        if rate is None:
            raise ValueError(f'No exchange rate for {from_currency}->{to_currency} on {date_str}')
        return amount * rate, rate, actual_date

    # --- Default provider (ECB) ---

    def _default_rate(self, from_currency, to_currency, date_str):
        """Fetch rate using built-in ECB-based currency_converter."""
        from contaautonomo.utils.currency_converter import get_exchange_rate, get_multiple_exchange_rates

        if from_currency == to_currency:
            return 1.0, date_str

        # The built-in get_exchange_rate returns USD->EUR rate
        if from_currency == 'USD' and to_currency == 'EUR':
            return get_exchange_rate(date_str)

        if from_currency == 'EUR' and to_currency == 'USD':
            rate, actual_date = get_exchange_rate(date_str)
            return 1.0 / rate, actual_date

        # For arbitrary pairs, use get_multiple_exchange_rates
        # Get both currencies relative to EUR, then cross-calculate
        codes = set()
        if from_currency != 'EUR':
            codes.add(from_currency)
        if to_currency != 'EUR':
            codes.add(to_currency)
        rates = get_multiple_exchange_rates(date_str, list(codes), base_currency='EUR')

        # rates[X] = how many X per 1 EUR. A missing code means "no rate", not
        # 1.0: a silent 1:1 rate would store a wrong EUR tax base.
        from_per_eur = rates.get(from_currency) if from_currency != 'EUR' else 1.0
        to_per_eur = rates.get(to_currency) if to_currency != 'EUR' else 1.0
        if not from_per_eur or not to_per_eur:
            return None, None

        # 1 from_currency = (to_per_eur / from_per_eur) to_currency
        cross_rate = to_per_eur / from_per_eur if from_per_eur else 0.0
        return cross_rate, date_str


class InvoiceService:
    """Safe, controlled API for modules to interact with invoices.

    Rules enforced:
    - PAID invoices are read-only (no update, no delete, no PDF replace)
    - All write operations are logged via activity_logger
    - PDF files are stored in invoices_pdf/ with hash tracking
    """

    def __init__(self, core):
        self._core = core

    def _get_models(self):
        # The app hands the core its Invoice model (register_core_functions),
        # so the core never imports the app.
        Invoice = self._core._invoice_model
        if Invoice is None:
            raise RuntimeError('InvoiceService needs register_core_functions(Invoice=...) first')
        return Invoice, self._core.db

    def get(self, invoice_id):
        """Get an invoice by ID. Returns None if not found."""
        Invoice, _ = self._get_models()
        return db_get(Invoice, invoice_id)

    def get_all(self, **filters):
        """Query invoices with optional filters (status, client_name, etc.)"""
        Invoice, _ = self._get_models()
        return Invoice.query.filter_by(**filters).all()

    def get_by_number(self, invoice_number):
        """Get an invoice by its invoice_number."""
        Invoice, _ = self._get_models()
        return Invoice.query.filter_by(invoice_number=invoice_number).first()

    def is_locked(self, invoice):
        """Check if invoice is locked (read-only).

        F2 — generalized from "PAID only" to "issued or later": `issued`,
        `paid` and annulled invoices are immutable; changes go through
        rectificatives. Legacy `pending` and new `draft` invoices stay freely
        editable. The rule itself lives in constants.invoice_locked.
        """
        return invoice_locked(invoice)

    def update(self, invoice_id, **fields):
        """Update invoice fields. Raises ValueError if invoice is PAID.

        Args:
            invoice_id: int
            **fields: column=value pairs to update

        Returns:
            Updated Invoice object

        Raises:
            ValueError: if invoice is paid or not found
        """
        Invoice, _ = self._get_models()
        invoice = db_get(Invoice, invoice_id)
        if not invoice:
            raise ValueError(f'Invoice #{invoice_id} not found')
        if self.is_locked(invoice):
            raise ValueError(
                f'Invoice #{invoice.invoice_number} is PAID and cannot be modified')

        for key, value in fields.items():
            if hasattr(invoice, key) and key not in ('id', 'pdf_hash'):
                setattr(invoice, key, value)
        self._core.db.session.commit()
        self._core.log_activity(
            'invoice_updated_by_module', 'invoice',
            f'Invoice #{invoice.invoice_number} updated by module | '
            f'fields: {list(fields.keys())} | '
            f'values: { {k: str(v)[:50] for k, v in fields.items()} }')
        return invoice

    def attach_pdf(self, invoice_or_id, file_data, original_filename=None):
        """Attach or replace the PDF file for an invoice.

        Saves the file via core.storage and updates pdf_hash + pdf_storage_key.
        Raises ValueError if invoice is PAID and already has a sealed PDF.

        Args:
            invoice_or_id: Invoice object or int (invoice ID)
            file_data: file-like object or bytes
            original_filename: optional, used for logging

        Returns:
            str: storage key for the saved PDF
        """
        import hashlib as _hashlib

        if isinstance(invoice_or_id, int):
            Invoice, _ = self._get_models()
            invoice = db_get(Invoice, invoice_or_id)
        else:
            invoice = invoice_or_id

        if not invoice:
            raise ValueError('Invoice not found')

        pdf_filename = f'invoice_{invoice.invoice_number}.pdf'
        storage_key = getattr(invoice, 'pdf_storage_key', None)

        # PAID + existing PDF with hash = locked, cannot replace
        if self.is_locked(invoice) and invoice.pdf_hash:
            has_existing = False
            if storage_key:
                has_existing = self._core.storage.exists(storage_key)
            else:
                # Legacy: check local path
                legacy_path = f'invoices_pdf/{pdf_filename}'
                has_existing = self._core.storage.exists(legacy_path)
            if has_existing:
                raise ValueError(
                    f'Invoice #{invoice.invoice_number} is PAID with a sealed PDF. '
                    'Cannot replace.')

        # Read content
        if hasattr(file_data, 'read'):
            file_data.seek(0)
            content = file_data.read()
        else:
            content = file_data

        if not content:
            raise ValueError('PDF file is empty')

        # Check if replacing
        replaced = False
        if storage_key:
            replaced = self._core.storage.exists(storage_key)

        # Save via core.storage
        relative_path = f'invoices_pdf/{pdf_filename}'
        new_key = self._core.storage.save(content, relative_path)

        # Calculate and store hash + storage key
        pdf_hash = _hashlib.sha256(content).hexdigest()
        invoice.pdf_hash = pdf_hash
        if hasattr(invoice, 'pdf_storage_key'):
            invoice.pdf_storage_key = new_key
        if hasattr(invoice, 'pdf_generated'):
            invoice.pdf_generated = False   # attached by the user: never rebuilt
        self._core.db.session.commit()

        size_kb = len(content) / 1024
        action = 'replaced' if replaced else 'attached'
        self._core.log_activity(
            'invoice_pdf_attached', 'invoice',
            f'PDF {action} for invoice #{invoice.invoice_number} | '
            f'file={original_filename or pdf_filename} | '
            f'size={size_kb:.1f}KB | hash={pdf_hash[:12]}… | '
            f'key={new_key}')
        return new_key

    def get_pdf(self, invoice_or_id):
        """Get invoice PDF content via core.storage.

        Args:
            invoice_or_id: Invoice object or int (invoice ID)

        Returns:
            tuple (bytes, filename) or None
        """
        if isinstance(invoice_or_id, int):
            invoice = self.get(invoice_or_id)
        else:
            invoice = invoice_or_id
        if not invoice:
            return None

        key = self._resolve_storage_key(invoice)
        if not key:
            return None
        return self._core.storage.get(key)

    def send_pdf(self, invoice_or_id):
        """Send invoice PDF as download response via core.storage.

        Args:
            invoice_or_id: Invoice object or int (invoice ID)

        Returns:
            Flask response or None
        """
        if isinstance(invoice_or_id, int):
            invoice = self.get(invoice_or_id)
        else:
            invoice = invoice_or_id
        if not invoice:
            return None

        key = self._resolve_storage_key(invoice)
        if not key:
            return None
        pdf_filename = f'invoice_{invoice.invoice_number}.pdf'
        return self._core.storage.send(key, download_name=pdf_filename)

    def get_pdf_path(self, invoice_or_id):
        """Check if invoice has a PDF and return its storage key, or None.

        Note: for backwards compatibility this method name is kept, but it
        now returns the storage key (which may be a local path or a remote ID).

        Args:
            invoice_or_id: Invoice object or int (invoice ID)
        """
        if isinstance(invoice_or_id, int):
            invoice = self.get(invoice_or_id)
        else:
            invoice = invoice_or_id
        if not invoice:
            return None

        key = self._resolve_storage_key(invoice)
        if key and self._core.storage.exists(key):
            return key
        return None

    def has_pdf(self, invoice_or_id):
        """Check if an invoice has a PDF file.

        Args:
            invoice_or_id: Invoice object or int (invoice ID)
        """
        return self.get_pdf_path(invoice_or_id) is not None

    def _resolve_storage_key(self, invoice):
        """Resolve the storage key for an invoice PDF.
        Uses pdf_storage_key if set, otherwise falls back to legacy path convention.
        """
        key = getattr(invoice, 'pdf_storage_key', None)
        if key:
            return key
        # Legacy fallback: convention-based local path
        pdf_filename = f'invoice_{invoice.invoice_number}.pdf'
        legacy_path = f'invoices_pdf/{pdf_filename}'
        if self._core.storage.exists(legacy_path):
            return legacy_path
        return None


class ModuleManager:
    """
    Discovers, loads, and manages modules.
    """

    def __init__(self, app, db):
        self.app = app
        self.db = db
        self.core = CoreServices(app, db)
        self.core._module_manager = self
        self.functions = FunctionRegistry(self)
        self.modules = {}           # module_id -> module instance
        self.discovered = {}        # module_id -> module class
        self.failed_modules = {}    # module_id -> error message (load failures)
        self._enabled_cache = None

    def register_core_functions(self, Invoice, Customer, Message=None, Bank=None):
        """Register the core's functions (core_functions.py) with the app's
        models; the app calls this right after creating the manager. With
        `Message`, the message center (message_center.py) is created as
        `core.message_center` and its functions are registered. The invoice
        PDF builder (invoice_pdf.py) is `core.invoice_pdf`; `Bank` goes to the
        template files that take it."""
        self.core._invoice_model = Invoice
        center = None
        if Message is not None:
            from contaautonomo.core.message_center import MessageCenter
            center = MessageCenter(self.db, Message, self.core.log_activity)
        self.core.message_center = center
        from contaautonomo.core.invoice_pdf import InvoicePdf
        self.core.invoice_pdf = InvoicePdf(self, Bank=Bank)
        core_functions.register(self.functions, self.core, Invoice=Invoice, Customer=Customer,
                                message_center=center, invoice_pdf=self.core.invoice_pdf)

    def _get_module_enabled_model(self):
        """Get or create the ModuleEnabled model"""
        if self.core._module_enabled_model:
            return self.core._module_enabled_model

        # Define the model dynamically
        class ModuleEnabled(self.db.Model):
            __tablename__ = 'module_enabled'
            id = self.db.Column(self.db.Integer, primary_key=True)
            module_id = self.db.Column(self.db.String(100), unique=True, nullable=False)
            enabled = self.db.Column(self.db.Boolean, default=False)

            def __repr__(self):
                return f'<ModuleEnabled {self.module_id}: {self.enabled}>'

        self.core._module_enabled_model = ModuleEnabled
        return ModuleEnabled

    def discover_modules(self):
        """Scan modules/ directory for available modules"""
        modules_dir = paths.MODULES_DIR
        if not os.path.exists(modules_dir):
            os.makedirs(modules_dir)
            return

        for item in sorted(os.listdir(modules_dir)):  # load order decides function owners
            module_path = os.path.join(modules_dir, item)
            index_path = os.path.join(module_path, 'index.py')

            if os.path.isdir(module_path) and os.path.exists(index_path):
                try:
                    spec = importlib.util.spec_from_file_location(
                        f'modules.{item}.index', index_path
                    )
                    mod = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(mod)

                    # Find the BaseModule subclass
                    for attr_name in dir(mod):
                        attr = getattr(mod, attr_name)
                        if (isinstance(attr, type) and
                            issubclass(attr, BaseModule) and
                            attr is not BaseModule):
                            attr.module_dir = module_path
                            self.discovered[item] = attr
                            break
                except Exception as e:
                    logger.exception("Error discovering module '%s': %s",
                                 _sanitize_log(item), e)

    def init_db(self):
        """Create the module_enabled table if it doesn't exist"""
        ModuleEnabled = self._get_module_enabled_model()
        with self.app.app_context():
            # Create only the module_enabled table
            ModuleEnabled.__table__.create(self.db.engine, checkfirst=True)

    def is_enabled(self, module_id):
        """Check if a module is enabled"""
        ModuleEnabled = self._get_module_enabled_model()
        record = ModuleEnabled.query.filter_by(module_id=module_id).first()
        if record:
            return record.enabled
        mod_class = self.discovered.get(module_id)
        return bool(getattr(mod_class, 'enabled_by_default', False))

    def get_all_module_states(self):
        """Get list of all discovered modules with their enabled state"""
        result = []
        for mod_id, mod_class in self.discovered.items():
            load_error = self.failed_modules.get(mod_id)
            try:
                # Instantiate temporarily to read metadata
                instance = mod_class(self.core)
                name, description, version = (
                    instance.name, instance.description, instance.version)
            except Exception as e:
                # A module too broken to even instantiate still gets a row,
                # so the user can see it failed rather than wondering where it went.
                name, description, version = mod_id, 'Failed to load', '?'
                load_error = load_error or str(e)
            result.append({
                'module_id': mod_id,
                'name': name,
                'description': description,
                'version': version,
                'enabled': self.is_enabled(mod_id),
                'load_error': load_error,
                # Enabled but not running in this process: needs a restart.
                'restart_required': (self.is_enabled(mod_id)
                                     and mod_id not in self.modules
                                     and not load_error),
                'dependencies': self.declared_dependencies(mod_id),
                'provides': self._instance_attr(mod_id, 'provides'),
                **self._function_state(mod_id),
                'required_by': self.required_by(mod_id),
                'missing_dependencies': (self.missing_dependencies(mod_id)
                                         if self.is_enabled(mod_id) else []),
            })
        return result

    def _function_state(self, module_id):
        """For the module card: functions it provides, ones another provider
        owns ('conflicts'), and declarations that cannot be used ('problems')."""
        if module_id in self.modules:
            status = self.functions.status(module_id)
        else:  # not loaded: what it would declare
            status = {'provides': self.declared_functions(module_id),
                      'replaces_core': [], 'conflicts': [], 'problems': []}
        return {'functions': status['provides'],
                'function_replaces_core': status['replaces_core'],
                'function_conflicts': status['conflicts'],
                'function_problems': status['problems']}

    def _instance_attr(self, module_id, attr):
        cls = self.discovered.get(module_id)
        if not cls:
            return []
        try:
            return list(getattr(cls(self.core), attr) or [])
        except Exception:
            return []

    def declared_dependencies(self, module_id):
        """Module ids, roles or function names a module declares in `dependencies`."""
        return self._instance_attr(module_id, 'dependencies')

    def declared_functions(self, module_id):
        """Names of the registry functions a discovered module declares."""
        cls = self.discovered.get(module_id)
        if not cls:
            return []
        try:
            functions, _ = FunctionRegistry.declarations(cls(self.core))
        except Exception:
            return []
        return sorted(fn.name for fn in functions)

    @staticmethod
    def is_function_name(name):
        """Function names have a dot ('ledger.list_invoices'); module ids do not."""
        return '.' in name

    def providers(self, role):
        """Discovered modules that fill `role`: the module named like the role
        first (the native one), then the others in id order. For a function
        name: the modules that implement it, in id order (the core, when it
        implements it too, is not listed — see `_satisfied`)."""
        if self.is_function_name(role):
            return [m for m in sorted(self.discovered) if role in self.declared_functions(m)]
        found = sorted(m for m in self.discovered
                       if m != role and role in self._instance_attr(m, 'provides'))
        return ([role] if role in self.discovered else []) + found

    def provider_of(self, role):
        """The loaded module filling `role` (a module id), or None — the
        native one first. Other modules look each other up through this, so
        any module can be replaced by one that `provides` its id and has its
        `interface`."""
        interface = self._instance_attr(role, 'interface')
        for module_id in self.providers(role):
            instance = self.modules.get(module_id)
            if instance is None:
                continue
            missing = [n for n in interface if not hasattr(instance, n)]
            if missing:
                logger.warning("Module '%s' provides '%s' but lacks %s",
                               _sanitize_log(module_id), _sanitize_log(role),
                               ', '.join(missing))
                continue
            return instance
        return None

    def _satisfied(self, dep, without=None):
        if self.is_function_name(dep) and self.functions.core_provides(dep):
            return True
        return any(self.is_enabled(p) for p in self.providers(dep) if p != without)

    def missing_dependencies(self, module_id):
        """Declared dependencies of a module that no enabled module satisfies.
        Empty list means all dependencies satisfied."""
        return [d for d in self.declared_dependencies(module_id)
                if not self._satisfied(d)]

    def required_by(self, module_id):
        """Enabled modules that would lose a dependency if `module_id` were
        disabled (it is their only enabled provider)."""
        return [m for m in self.discovered
                if m != module_id and self.is_enabled(m)
                and any(module_id in self.providers(d)
                        and not self._satisfied(d, without=module_id)
                        for d in self.declared_dependencies(m))]

    def _set_enabled(self, module_id, enabled):
        ModuleEnabled = self._get_module_enabled_model()
        record = ModuleEnabled.query.filter_by(module_id=module_id).first()
        if record:
            record.enabled = enabled
        else:  # persist the choice, or enabled_by_default would win on restart
            self.db.session.add(ModuleEnabled(module_id=module_id, enabled=enabled))
        self.db.session.commit()

    def enable_module(self, module_id, _chain=()):
        """Enable a module and, first, every module it depends on.

        Returns the ids enabled by this call (dependencies first), so the
        caller can tell the user what else was switched on.
        """
        if module_id in _chain:  # dependency cycle: stop here
            return []
        enabled = []
        for dep in self.declared_dependencies(module_id):
            candidates = self.providers(dep)
            if self._satisfied(dep):
                continue
            if not candidates:
                logger.warning("Module '%s' depends on unknown %s '%s'",
                               _sanitize_log(module_id),
                               'function' if self.is_function_name(dep) else 'module',
                               _sanitize_log(dep))
            else:
                enabled += self.enable_module(candidates[0], _chain + (module_id,))
        self._set_enabled(module_id, True)
        enabled.append(module_id)

        # Load the module now only while the app is still being set up. Once
        # it has served a request Flask refuses new blueprints, so the module
        # loads at the next start (the choice is saved above).
        if module_id in self.discovered and module_id not in self.modules:
            if getattr(self.app, '_got_first_request', False):
                logger.info("Module '%s' enabled; it loads after a restart",
                            _sanitize_log(module_id))
            else:
                self._load_module(module_id)
        return enabled

    def ensure_dependencies(self):
        """Enable the missing dependencies of every enabled module (persisted).

        Runs before modules load, so installations where a dependency was
        disabled — or declared later — get a consistent set. Returns the ids
        it enabled.
        """
        enabled = []
        changed = True
        while changed:
            changed = False
            for module_id in list(self.discovered):
                if not self.is_enabled(module_id):
                    continue
                for dep in self.missing_dependencies(module_id):
                    candidates = self.providers(dep)
                    if candidates:
                        self._set_enabled(candidates[0], True)
                        enabled.append(candidates[0])
                        changed = True
                        logger.info("Module '%s' enabled: required by '%s'",
                                    _sanitize_log(candidates[0]), _sanitize_log(module_id))
        return enabled

    def disable_module(self, module_id):
        """Disable a module unless an enabled module depends on it.

        Returns the ids of the enabled modules that need it; the module is
        disabled only when that list is empty.
        """
        needed_by = self.required_by(module_id)
        if needed_by:
            return needed_by
        self._set_enabled(module_id, False)

        # Remove from active modules
        if module_id in self.modules:
            self.modules[module_id].on_disable()
            del self.modules[module_id]
        return []

    def load_enabled_modules(self):
        """Load all enabled modules (their dependencies enabled first)"""
        self.ensure_dependencies()
        for mod_id in self.discovered:
            if self.is_enabled(mod_id):
                self._load_module(mod_id)
        for mod_id, instance in list(self.modules.items()):
            try:
                instance.on_modules_loaded()
            except Exception as e:
                logger.exception("Module '%s' on_modules_loaded failed: %s",
                                 _sanitize_log(mod_id), e)
        self.functions.check_all()  # log invalid function registrations once

    def _load_module(self, module_id):
        """Load and initialize a single module"""
        if module_id not in self.discovered:
            return

        try:
            mod_class = self.discovered[module_id]
            instance = mod_class(self.core)

            # Register models
            models = instance.register_models(self.db)
            if models:
                # Create tables for module models
                with self.app.app_context():
                    for model_class in models.values():
                        model_class.__table__.create(self.db.engine, checkfirst=True)

            # Register routes
            instance.register_routes(self.app)

            # Register template filters
            instance.register_template_filters(self.app)

            # Call on_enable
            instance.on_enable()

            # Register auth providers from module
            try:
                providers = instance.get_auth_providers()
                if providers:
                    from contaautonomo.security.auth import auth_service
                    for provider in providers:
                        auth_service.register(provider)
                        logger.info("Auth provider '%s' registered from module '%s'",
                                    _sanitize_log(provider.provider_id),
                                    _sanitize_log(module_id))
            except Exception as e:
                logger.debug("Module '%s' auth provider registration: %s",
                             _sanitize_log(module_id), e)

            self.modules[module_id] = instance
            self.failed_modules.pop(module_id, None)
            logger.info("Loaded module: %s v%s",
                       _sanitize_log(instance.name),
                       _sanitize_log(instance.version))

        except Exception as e:
            # Track the failure so it can be surfaced in Settings → Modules
            # instead of the module silently disappearing from the UI.
            self.failed_modules[module_id] = str(e)
            logger.exception("Error loading module '%s': %s",
                         _sanitize_log(module_id), e)

    def get_nav_items(self):
        """Get navigation items from all active modules"""
        items = []
        for mod in self.modules.values():
            items.extend(mod.nav_items)
        return items

    def get_grouped_nav_items(self):
        """Get nav items split into ungrouped list and grouped dict.
        Returns (ungrouped_list, groups_dict).
        groups_dict preserves insertion order; core groups come first."""
        ungrouped = []
        groups = {}
        for item in self.get_nav_items():
            g = item.get('group')
            if g:
                groups.setdefault(g, []).append(item)
            else:
                ungrouped.append(item)
        # Optional 'order' sorts items within their list (lower first). The
        # sort is stable: items without it keep load order after ordered ones,
        # and groups keep the order in which they first appear.
        def by_order(i):
            return i.get('order', 1000)
        ungrouped.sort(key=by_order)
        for g_items in groups.values():
            g_items.sort(key=by_order)
        return ungrouped, groups

    def find_capabilities(self, cap_type, **filters):
        """Find capabilities across all enabled modules.

        Args:
            cap_type: capability type to search for (e.g. 'pdf_sign')
            **filters: optional key=value filters (e.g. method='digital')

        Returns:
            list of dicts, each with 'module', 'module_id', 'module_name' added:
            [{'type': 'pdf_sign', 'method': 'visual', 'action': callable,
              'module': <module_instance>, 'module_id': 'pdf_signature', 'module_name': 'PDF Signature'}, ...]
        """
        results = []
        for mod_id, mod in self.modules.items():
            try:
                caps = mod.get_capabilities()
            except Exception:
                continue
            for cap in caps:
                if not valid_capability(cap):
                    logger.warning("Module '%s' declares an invalid capability "
                                   "(needs a string 'type' and a callable 'action')",
                                   _sanitize_log(mod_id))
                    continue
                if cap.get('type') != cap_type:
                    continue
                # Apply filters
                match = True
                for k, v in filters.items():
                    if cap.get(k) != v:
                        match = False
                        break
                if match:
                    entry = dict(cap)
                    entry['module'] = mod
                    entry['module_id'] = mod_id
                    entry['module_name'] = mod.name
                    results.append(entry)
        return results

    def get_full_nav(self):
        """Build the complete navigation structure.

        Returns a list of nav entries, each is either:
          {'type': 'link', 'label': ..., 'endpoint': ..., 'icon': ...}
          {'type': 'dropdown', 'label': ..., 'items': [{'label':..., 'endpoint':..., 'icon':...}, ...]}

        Core menus (Invoices, System) are defined here with their
        hardcoded items.  Module nav_items with a matching ``group``
        are appended into the corresponding dropdown.  Modules that
        define a ``group`` not present in core menus get their own
        dropdown.  Ungrouped module items become top-level links.
        """
        ungrouped, groups = self.get_grouped_nav_items()

        # Core menu definitions — order matters
        core = [
            {
                'type': 'dropdown',
                'label': 'Invoices',
                'items': [
                    {'label': 'All Invoices', 'endpoint': 'index'},
                    {'label': 'Create Invoice', 'endpoint': 'create_invoice'},
                ],
            },
            # placeholder — ungrouped module links will be inserted here
            '__ungrouped__',
            # placeholder — extra module groups inserted here
            '__extra_groups__',
            {
                'type': 'dropdown',
                'label': 'System',
                'items': [
                    {'label': 'Messages', 'endpoint': 'messages_index'},
                    {'label': 'Logs', 'endpoint': 'system_logs'},
                    {'label': 'Scheduled Tasks', 'endpoint': 'scheduled_tasks'},
                ],
            },
            {'type': 'link', 'label': 'Settings', 'endpoint': 'settings'},
        ]

        # Inject module items into core dropdowns
        seen_groups = set()
        for entry in core:
            if isinstance(entry, dict) and entry.get('type') == 'dropdown':
                label = entry['label']
                if label in groups:
                    for item in groups[label]:
                        entry['items'].append({
                            'label': item.get('label', ''),
                            'endpoint': item.get('endpoint', ''),
                            'icon': item.get('icon', ''),
                        })
                    seen_groups.add(label)

        # Build final list, expanding placeholders
        result = []
        for entry in core:
            if entry == '__ungrouped__':
                for item in ungrouped:
                    result.append({
                        'type': 'link',
                        'label': item.get('label', ''),
                        'endpoint': item.get('endpoint', ''),
                        'icon': item.get('icon', ''),
                    })
            elif entry == '__extra_groups__':
                for gname, gitems in groups.items():
                    if gname not in seen_groups:
                        result.append({
                            'type': 'dropdown',
                            'label': gname,
                            'items': [{'label': i.get('label', ''),
                                       'endpoint': i.get('endpoint', ''),
                                       'icon': i.get('icon', '')} for i in gitems],
                        })
            else:
                result.append(entry)

        return result

    def get_settings_panels(self):
        """Get settings panels from all active modules"""
        panels = []
        for mod in self.modules.values():
            panels.extend(mod.settings_panels)
        return panels

    def get_dashboard_panels(self):
        """Get dashboard panels from all active modules"""
        panels = []
        for mod in self.modules.values():
            panels.extend(mod.get_dashboard_panels())
        panels.sort(key=lambda p: p.get('order', 99))
        return panels

    def get_header_widgets(self):
        """Top-bar widgets from all active modules, sorted by ``order``.

        Every page calls this through ``base.html``, so one failing module
        is logged and skipped instead of breaking the page. Entries without
        a ``template`` are dropped; ``position`` is ``'start'`` only when the
        module asks for it, otherwise ``'end'`` (right).
        """
        widgets = []
        for module_id, mod in self.modules.items():
            try:
                entries = mod.get_header_widgets() or []
            except Exception as e:
                logger.warning('Header widgets of module %s failed: %s',
                               _sanitize_log(module_id), e, exc_info=True)
                continue
            for entry in entries:
                if not isinstance(entry, dict) or not entry.get('template'):
                    continue
                widget = dict(entry)
                widget['position'] = 'start' if widget.get('position') == 'start' else 'end'
                widget.setdefault('data', {})
                widget.setdefault('module_id', module_id)
                widgets.append(widget)
        widgets.sort(key=lambda w: w.get('order', 99))
        return widgets

    def get_report_sections(self):
        """Get report sections from all active modules"""
        sections = []
        for mod in self.modules.values():
            sections.extend(mod.get_report_sections())
        return sections

    def get_api_routes(self):
        """Collect REST endpoints contributed by enabled modules.

        Called lazily (at request time) by the 'api' module so the result is
        always load-order independent and reflects only currently-enabled
        modules. Each entry is tagged with its owning module_id.

        Returns:
            list of dicts: {module_id, path, methods, handler, summary}
        """
        routes = []
        for mod_id, mod in self.modules.items():
            try:
                for route in mod.get_api_routes():
                    entry = dict(route)
                    entry['module_id'] = mod_id
                    entry.setdefault('methods', ['GET'])
                    routes.append(entry)
            except Exception as e:
                logger.exception("Module '%s' get_api_routes error: %s",
                             _sanitize_log(mod_id), e)
        return routes

    def filter_invoice_pdf(self, invoice, pdf_bytes):
        """Pass a generated invoice PDF through every module's
        filter_invoice_pdf hook. A failing module is logged and skipped."""
        for mod in self.modules.values():
            try:
                pdf_bytes = mod.filter_invoice_pdf(invoice, pdf_bytes)
            except Exception:
                logger.exception("Module '%s' filter_invoice_pdf failed",
                                 _sanitize_log(mod.module_id))
        return pdf_bytes

    def get_settings_html(self, settings):
        """Get settings HTML panels from all active modules"""
        panels = []
        for mod in self.modules.values():
            html = mod.get_settings_html(settings)
            if html:
                tab_info = mod.settings_tab
                if isinstance(tab_info, dict):
                    tab_id = tab_info.get('id', 'general')
                    tab_label = tab_info.get('label', tab_id)
                else:
                    tab_id = tab_info
                    tab_label = tab_info
                panels.append({
                    'module_id': mod.module_id,
                    'html': html,
                    'tab': tab_id,
                    'tab_label': tab_label,
                })
        return panels

    def save_settings(self, settings, form):
        """Let only modules whose tab matches the submitted tab handle settings save"""
        active_tab = form.get('_settings_tab', '')
        for mod in self.modules.values():
            tab = getattr(mod, 'settings_tab', None)
            if callable(tab):
                tab = tab()
            # Normalize: dict tabs use 'id' key
            if isinstance(tab, dict):
                tab_id = tab.get('id', 'general')
            else:
                tab_id = tab or 'general'

            if tab_id == active_tab:
                mod.save_settings(settings, form)

    def get_tax_obligations(self, context):
        """Collect tax obligation contributions from all active modules"""
        results = []
        for mod in self.modules.values():
            result = mod.get_tax_obligations(context)
            if result:
                results.append(result)
        return results

    def calculate_income_tax(self, context):
        """Ask modules to override income tax calculation. First non-None wins."""
        for mod in self.modules.values():
            try:
                result = mod.calculate_income_tax(context)
                if result is not None:
                    return result
            except Exception as e:
                logger.exception("Module '%s' calculate_income_tax error: %s",
                             _sanitize_log(mod.module_id), e)
        return None

    def calculate_vat(self, context):
        """Ask modules to override VAT calculation. First non-None wins."""
        for mod in self.modules.values():
            try:
                result = mod.calculate_vat(context)
                if result is not None:
                    return result
            except Exception as e:
                logger.exception("Module '%s' calculate_vat error: %s",
                             _sanitize_log(mod.module_id), e)
        return None

    def get_invoice_actions(self, invoice):
        """Collect invoice action buttons/forms from all active modules"""
        actions = []
        for mod in self.modules.values():
            actions.extend(mod.get_invoice_actions(invoice))
        return actions

    def get_invoice_view_panels(self, invoice):
        """Collect extra view panels from all active modules"""
        panels = []
        for mod in self.modules.values():
            try:
                panels.extend(mod.get_invoice_view_panels(invoice))
            except Exception:
                pass  # module panel rendering should not break the page
        return panels

    def get_create_form_html(self):
        """Collect create-form HTML snippets from all active modules"""
        parts = []
        for mod in self.modules.values():
            html = mod.get_create_form_html()
            if html:
                parts.append(html)
        return parts

    def on_invoice_created(self, invoice, request):
        """Notify all active modules that an invoice was created"""
        for mod in self.modules.values():
            try:
                mod.on_invoice_created(invoice, request)
            except Exception as e:
                logger.exception("Module '%s' on_invoice_created error: %s",
                             _sanitize_log(mod.module_id), e)

    def get_edit_form_html(self, invoice):
        """Collect edit-form HTML snippets from all active modules"""
        parts = []
        for mod in self.modules.values():
            html = mod.get_edit_form_html(invoice)
            if html:
                parts.append(html)
        return parts

    def on_invoice_updated(self, invoice, request):
        """Notify all active modules that an invoice was updated"""
        for mod in self.modules.values():
            try:
                mod.on_invoice_updated(invoice, request)
            except Exception as e:
                logger.exception("Module '%s' on_invoice_updated error: %s",
                             _sanitize_log(mod.module_id), e)

    def on_invoice_issued(self, invoice, request):
        """F2 — fan out the ISSUE transition. Issue-blocking: a raising module
        propagates so the caller can roll back the transition."""
        for mod in self.modules.values():
            mod.on_invoice_issued(invoice, request)

    def on_invoice_rectified(self, new_invoice, original, request):
        """F2 — fan out rectification. Issue-blocking (propagates)."""
        for mod in self.modules.values():
            mod.on_invoice_rectified(new_invoice, original, request)

    def on_invoice_annulled(self, invoice, request):
        """F2 — fan out annulment. Issue-blocking (propagates)."""
        for mod in self.modules.values():
            mod.on_invoice_annulled(invoice, request)

    def on_invoice_deleted(self, invoice):
        """Fan out invoice deletion so modules remove the rows that reference
        it. Blocking: an error propagates and the delete is rolled back."""
        for mod in self.modules.values():
            mod.on_invoice_deleted(invoice)

    def get_invoice_blocks(self):
        """Collect the invoice layout blocks of all active modules (see
        BaseModule.get_invoice_blocks). Each block gets 'module_id'. A module
        whose hook fails, a block without an id or a render callable, and a
        repeated id are left out (logged)."""
        blocks, seen = [], set()
        for mod in self.modules.values():
            try:
                provided = mod.get_invoice_blocks() or []
            except Exception as e:
                logger.exception("Module '%s' get_invoice_blocks error: %s",
                             _sanitize_log(mod.module_id), e)
                continue
            for block in provided:
                bid = block.get('id') if isinstance(block, dict) else None
                if not isinstance(bid, str) or not bid or not callable(block.get('render')):
                    logger.error("Module '%s' returned an invalid invoice block",
                                 _sanitize_log(mod.module_id))
                    continue
                if bid in seen:
                    logger.error("Module '%s' invoice block '%s' is already defined",
                                 _sanitize_log(mod.module_id), _sanitize_log(bid))
                    continue
                seen.add(bid)
                blocks.append(dict(block, module_id=mod.module_id))
        return blocks

    def get_invoice_templates(self):
        """Collect invoice PDF templates from core + all active modules.

        Returns:
            list[dict]: each dict has 'id', 'name', 'module_id' ('core' for
            the files in invoice_templates/) and 'path' or 'render'
        """
        # Core templates from invoice_templates/ directory
        templates = []
        core_dir = os.path.join(self.app.root_path, 'invoice_templates')
        if os.path.isdir(core_dir):
            for fname in sorted(os.listdir(core_dir)):
                if fname.endswith('.py') and not fname.startswith('_'):
                    tid = fname[:-3]  # strip .py
                    # Derive human name: default_template -> Default Template
                    name = tid.replace('_', ' ').title()
                    templates.append({
                        'id': tid,
                        'name': name,
                        'module_id': 'core',
                        'path': os.path.join(core_dir, fname),
                    })

        # Module templates
        for mod in self.modules.values():
            try:
                for tpl in mod.get_invoice_templates():
                    templates.append(dict(tpl, module_id=mod.module_id))
            except Exception as e:
                logger.exception("Module '%s' get_invoice_templates error: %s",
                             _sanitize_log(mod.module_id), e)
        return templates

    def get_field_labels(self):
        """Collect field label overrides from all active modules.
        Later modules overwrite earlier ones."""
        labels = {}
        for mod in self.modules.values():
            try:
                labels.update(mod.get_field_labels())
            except Exception as e:
                logger.exception("Module '%s' get_field_labels error: %s",
                             _sanitize_log(mod.module_id), e)
        return labels
