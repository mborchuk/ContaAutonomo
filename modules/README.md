# Module Development Guide

Complete guide for creating modules for ContaAutónomo.

## Table of Contents

1. [Architecture](#architecture)
2. [Quick Start](#quick-start)
3. [Module Structure](#module-structure)
4. [BaseModule API Reference](#basemodule-api-reference)
5. [CoreServices API Reference](#coreservices-api-reference)
6. [InvoiceService API Reference](#invoiceservice-api-reference)
7. [Invoice Actions Integration](#invoice-actions-integration)
8. [Invoice Form Integration](#invoice-form-integration)
9. [Database Models](#database-models)
10. [Routes & Templates](#routes--templates)
11. [Navigation Menu](#navigation-menu)
12. [Settings Integration](#settings-integration)
13. [Task Scheduler Integration](#task-scheduler-integration)
14. [Activity Logging](#activity-logging)
15. [Dashboard Integration](#dashboard-integration)
16. [Report Integration](#report-integration)
17. [Module Lifecycle](#module-lifecycle)
18. [Examples](#examples)
19. [Best Practices](#best-practices)
20. [Troubleshooting](#troubleshooting)

---

## Architecture

```
┌──────────────────────────────────────────────────────┐
│          Core (contaautonomo/app.py)                  │
│  Models: Invoice, Customer, Bank, Settings, etc.      │
│  Routes: Dashboard, Invoices, Settings, Auth, Logs    │
│  Services: DB, Auth, Currency                         │
├──────────────────────────────────────────────────────┤
│ ModuleManager (contaautonomo/core/module_manager.py)  │
│  CoreServices: DB, Storage, Logger, Scheduler         │
│  discover_modules() → load_enabled_modules()          │
├────────────┬────────────┬────────────┬───────────────┤
│  expenses  │  backup    │ your_mod   │    ...        │
│  module    │  module    │ module     │               │
└────────────┴────────────┴────────────┴───────────────┘
```

### How it works

1. On app startup, `ModuleManager` scans `modules/` directory
2. Each subfolder with `index.py` containing a `BaseModule` subclass is discovered
3. Module states (enabled/disabled) are stored in `module_enabled` DB table
4. Enabled modules get loaded: models registered, routes added, nav items injected
5. Users toggle modules in Settings → Modules tab

---

## Quick Start

Create a minimal module in 3 steps:

### Step 1: Create directory

```
modules/
└── my_module/
    ├── __init__.py          # Empty or "# My Module"
    ├── index.py             # Module definition (required)
    └── templates/           # Jinja2 templates (optional)
        └── my_page.html
```

### Step 2: Define module class in `index.py`

```python
from contaautonomo.core.module_manager import BaseModule
from flask import Blueprint, render_template

class MyModule(BaseModule):

    @property
    def module_id(self):
        return 'my_module'

    @property
    def name(self):
        return 'My Module'

    @property
    def description(self):
        return 'What this module does'

    @property
    def nav_items(self):
        return [
            {'label': 'My Module', 'endpoint': 'my_module.index', 'icon': '🔧'}
        ]

    def register_routes(self, app):
        bp = Blueprint('my_module', __name__,
                       template_folder='templates',
                       url_prefix='/my-module')

        @bp.route('/')
        @self.core.login_required
        def index():
            return render_template('my_page.html')

        app.register_blueprint(bp)
```

### Step 3: Enable

Restart the app → Settings → Modules → Enable → Restart again.

---

## Module Structure

```
modules/
└── my_module/
    ├── __init__.py              # Required (can be empty)
    ├── index.py                 # Required: contains BaseModule subclass
    ├── templates/               # Optional: Jinja2 templates
    │   ├── my_list.html
    │   └── my_form.html
    └── static/                  # Optional: CSS, JS, images
        └── style.css
```

### Rules

- Directory name = module identifier used internally
- `index.py` must contain exactly ONE class that inherits from `BaseModule`
- Templates must extend `base.html` for consistent layout
- `__init__.py` is required (Python package requirement)

---

## BaseModule API Reference

Every module must inherit from `BaseModule` and implement required properties.

### Required Properties

| Property | Type | Description |
|----------|------|-------------|
| `module_id` | `str` | Unique identifier. Must match directory name. Example: `'expenses'` |
| `name` | `str` | Human-readable name shown in UI. Example: `'Expense Tracker'` |

### Optional Properties

| Property | Type | Default | Description |
|----------|------|---------|-------------|
| `description` | `str` | `''` | Shown in Settings → Modules |
| `version` | `str` | `'1.0.0'` | Semantic version |
| `nav_items` | `list[dict]` | `[]` | Navigation menu entries |
| `settings_tab` | `str` | `'general'` | Which settings tab to place module settings in (`'general'` or `'security'`) |
| `settings_panels` | `list[dict]` | `[]` | Settings tab panels |
| `dependencies` | `list[str]` | `[]` | Module ids this module cannot work without; enabled with it, and it cannot be disabled while this one is enabled |
| `provides` | `list[str]` | `[]` | Module ids this module can replace (see [Replacing a module](#replacing-a-module)) |
| `interface` | `list[str]` | `[]` | Method and model names other modules use on this module; a replacement must have all of them |

### Optional Methods

| Method | Args | Returns | Description |
|--------|------|---------|-------------|
| `register_models(db)` | SQLAlchemy db | `dict` | Define DB models, return `{'Name': Class}` |
| `register_routes(app)` | Flask app | `None` | Register Blueprint with routes |
| `get_api_routes()` | — | `list[dict]` | Contribute REST endpoints to the `/api/v1` API (served by the `api` module) |
| `register_template_filters(app)` | Flask app | `None` | Add Jinja2 filters |
| `on_enable()` | — | `None` | Called when module is enabled |
| `on_disable()` | — | `None` | Called when module is disabled |
| `on_modules_loaded()` | — | `None` | Called once per start, after every enabled module has loaded (its tables created, its `on_enable` run), before the scheduler starts |
| `get_dashboard_panels()` | — | `list[dict]` | Dashboard widget data |
| `get_report_sections()` | — | `list[dict]` | Report section generators |
| `get_invoice_actions(invoice)` | `Invoice` | `list[str]` | HTML snippets for invoice view actions bar |
| `get_create_form_html()` | — | `str` or `None` | HTML to inject into invoice create form |
| `get_edit_form_html(invoice)` | `Invoice` | `str` or `None` | HTML to inject into invoice edit form |
| `on_invoice_created(invoice, request)` | `Invoice`, `Request` | `None` | Called after new invoice is committed |
| `on_invoice_updated(invoice, request)` | `Invoice`, `Request` | `None` | Called after existing invoice is committed |
| `on_invoice_issued(invoice, request)` | `Invoice`, `Request` | `None` | Called when a draft becomes issued, **before commit** — raising aborts the transition |
| `on_invoice_rectified(new_invoice, original, request)` | `Invoice`, `Invoice`, `Request` | `None` | Called when a rectificative draft is created, before commit — raising aborts |
| `on_invoice_annulled(invoice, request)` | `Invoice`, `Request` | `None` | Called when an issued invoice is annulled, before commit — raising aborts |
| `on_invoice_deleted(invoice)` | `Invoice` | `None` | Called when a draft invoice is deleted, before commit — delete this module's rows that reference the invoice (foreign keys are enforced); raising aborts the delete |
| `get_invoice_templates()` | — | `list[dict]` | Invoice PDF templates provided by this module |
| `get_invoice_blocks()` | — | `list[dict]` | Blocks the invoice designer places in its layouts — see [Invoice layout blocks](#invoice-layout-blocks) |
| `get_tax_obligations(context)` | `dict` | `dict` or `None` | Tax obligation data for dashboard |
| `get_capabilities()` | — | `list[dict]` | What other modules may call: each `{'type': str, 'action': callable, ...}`; invalid entries are skipped and logged |
| `get_settings_html(settings)` | `Settings` | `str` or `None` | HTML to inject into settings tab |
| `save_settings(settings, form)` | `Settings`, form | `None` | Handle saving module settings |

### Built-in Instance Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `self.core` | `CoreServices` | Core services interface (DB, storage, logger, scheduler, etc.) |
| `self.logger` | `logging.Logger` | Python logger named `module.<module_id>` (e.g. `module.invoice_attachments`). Use for console/file logging. |
| `self.log(action, details, category, level)` | method | Write an activity log entry (System → Logs) through `log.write`; see [Activity Logging](#activity-logging) |

---

## CoreServices API Reference

Every module receives a `CoreServices` instance as `self.core`. This is the standardized
interface for interacting with the application core.

### Properties

| Property | Type | Description |
|----------|------|-------------|
| `core.app` | `Flask` | Flask application instance |
| `core.db` | `SQLAlchemy` | Database instance |
| `core.app_path` | `str` | Application root directory path |
| `core.storage` | `FileStorageBackend` | Active file storage backend |
| `core.activity_logger` | `ActivityLogger` | Active activity logger |
| `core.scheduler` | `TaskScheduler` | Task scheduler for periodic jobs |
| `core.module_manager` | `ModuleManager` | Module manager: `provider_of(module_id)` for another module, `find_capabilities(type)` for a capability |
| `core.invoice_service` | `InvoiceService` | Safe API for reading/writing invoices (PAID = read-only) |

### Methods

| Method | Args | Returns | Description |
|--------|------|---------|-------------|
| `core.get_settings()` | — | `Settings` or `None` | Get app settings object |
| `core.get_upload_path(subfolder)` | `str` | `str` | Get/create upload directory. Returns absolute path. |
| `core.flash(message, category)` | `str`, `str` | `None` | Flash a message. Categories: `'success'`, `'danger'`, `'info'` |
| `core.login_required(f)` | function | function | Decorator to protect routes |
| `core.save_file(file_data, subfolder, filename)` | — | `str` | Save file via storage backend, returns storage key |
| `core.delete_file(storage_key)` | `str` | `None` | Delete file via storage backend |
| `core.send_file(storage_key, download_name)` | `str`, `str` | Response | Send file as download |
| `core.file_exists(storage_key)` | `str` | `bool` | Check if file exists |
| `core.log_activity(action, category, details, user, level, source)` | `str`, ... | `None` | The core's own activity log entries; modules use `self.log()` |
| `core.add_activity_listener(callback)` / `remove_activity_listener` | callable | `None` | Called with each entry after it is written |
| `core.set_storage_backend(backend)` | backend | `None` | Replace file storage backend |
| `core.set_activity_logger(logger)` | logger | `None` | Replace where entries are stored (core only) |

### Usage Examples

```python
# Get settings
settings = self.core.get_settings()
base_currency = settings.base_currency if settings else 'EUR'

# Create upload directory
upload_dir = self.core.get_upload_path('my_module_files')
# Returns: /path/to/app/my_module_files/ (created if missing)

# Protect a route
@bp.route('/secret')
@self.core.login_required
def secret_page():
    return 'Protected content'
```

---

## InvoiceService API Reference

Modules can safely interact with invoices via `self.core.invoice_service`.
This service enforces business rules (PAID invoices are read-only) and logs all mutations.

### Read Operations

| Method | Args | Returns | Description |
|--------|------|---------|-------------|
| `get(invoice_id)` | `int` | `Invoice` or `None` | Get invoice by ID |
| `get_all(**filters)` | keyword args | `list[Invoice]` | Query invoices with filters (e.g. `status='paid'`) |
| `get_by_number(invoice_number)` | `str` | `Invoice` or `None` | Get invoice by number |
| `is_locked(invoice)` | `Invoice` | `bool` | True if invoice status is `'paid'` |
| `has_pdf(invoice_or_id)` | `Invoice` or `int` | `bool` | True if PDF file exists on disk |
| `get_pdf_path(invoice_or_id)` | `Invoice` or `int` | `str` or `None` | Filesystem path to PDF, or None |

### Write Operations

| Method | Args | Returns | Description |
|--------|------|---------|-------------|
| `update(invoice_id, **fields)` | `int`, kwargs | `Invoice` | Update fields. Raises `ValueError` if the invoice is locked (issued or paid). |
| `attach_pdf(invoice_or_id, file_data, original_filename)` | `Invoice` or `int`, file, `str` | `str` (path) | Save PDF to `invoices_pdf/`, compute SHA-256 hash. Raises `ValueError` if locked + a sealed PDF exists. |

### Protection Rules

- **Issued and paid invoices are locked** — `is_locked()` returns `True` and
  `update()` raises `ValueError`. Corrections to an issued invoice go through
  a rectificative (`/rectify/<id>`); the only forward transitions are
  *mark paid* and *annul*.
- **Locked invoices with an existing PDF + hash cannot have the PDF replaced** — `attach_pdf()` raises `ValueError`
- Draft and legacy `pending` invoices remain freely editable
- All write operations are logged via `core.activity_logger` with detailed info (file size, hash, replaced/new)
- Fields `id` and `pdf_hash` cannot be set via `update()`

### Usage Example

```python
svc = self.core.invoice_service

# Read
invoice = svc.get(42)
all_paid = svc.get_all(status='paid')
has_file = svc.has_pdf(invoice)       # pass object — avoids extra DB query
has_file = svc.has_pdf(42)            # or pass ID

# Write (raises ValueError if the invoice is locked — issued or paid)
svc.update(42, description='Updated description')

# Attach PDF — pass object when you already have it
svc.attach_pdf(invoice, uploaded_file, 'invoice.pdf')
svc.attach_pdf(42, uploaded_file, 'invoice.pdf')  # or by ID
```

---

## Invoice Actions Integration

Modules can inject action buttons into the invoice view page by implementing
`get_invoice_actions()`. The core collects HTML snippets from all enabled modules
and renders them in the actions bar on `view.html`.

### How it works

1. Core renders `view.html` and calls `module_manager.get_invoice_actions(invoice)`
2. Each enabled module's `get_invoice_actions(invoice)` returns a list of HTML strings
3. HTML snippets are rendered with `|safe` filter in the actions bar

### Implementing invoice actions

```python
def get_invoice_actions(self, invoice):
    """Return action buttons for the invoice view page.

    Args:
        invoice: Invoice model instance (has .id, .status, .invoice_number, etc.)

    Returns:
        list[str]: rendered HTML snippets (forms, buttons, links)
    """
    is_locked = self.core.invoice_service.is_locked(invoice)
    html = render_template(
        'my_action_button.html',
        invoice=invoice,
        is_locked=is_locked,
    )
    return [html]
```

### Template example

```html
<!-- modules/my_module/templates/my_action_button.html -->
{% if not is_locked %}
<form method="POST" action="{{ url_for('my_module.do_action', id=invoice.id) }}"
      style="display: inline-flex;">
    <button type="submit" class="btn btn-primary">🔧 My Action</button>
</form>
{% endif %}
```

### Guidelines

- Always check `is_locked` before showing write actions on PAID invoices
- Use inline styles or scoped CSS — the actions bar uses `display: flex; gap: 8px`
- Return an empty list `[]` if the module has no actions for this invoice
- Templates are found via the blueprint's `template_folder` registration

---

## Invoice Form Integration

Modules can inject custom fields into the invoice create and edit forms, and
process those fields after the invoice is saved.

### How it works

1. Core renders `create.html` / `edit.html` and calls `module_manager.get_create_form_html()` / `module_manager.get_edit_form_html(invoice)`
2. Each enabled module returns an HTML string (or `None`) to inject before the submit button
3. After the invoice is committed, core calls `module_manager.on_invoice_created(invoice, request)` / `module_manager.on_invoice_updated(invoice, request)`
4. Modules process their custom fields from `request.form` or `request.files`

### Create form injection

```python
def get_create_form_html(self):
    """Return HTML to inject into the create invoice form."""
    return '''
    <div class="form-group">
        <label for="my_field">My Custom Field</label>
        <input type="text" id="my_field" name="my_field">
    </div>
    '''

def on_invoice_created(self, invoice, request):
    """Process custom fields after invoice creation."""
    value = request.form.get('my_field')
    if value:
        self.logger.info('Custom field value: %s for invoice #%s', value, invoice.invoice_number)
```

### Edit form injection

```python
def get_edit_form_html(self, invoice):
    """Return HTML to inject into the edit invoice form.
    Has access to the invoice being edited for context-aware rendering.
    """
    current_value = self._get_stored_value(invoice.id)
    return f'''
    <div class="form-group">
        <label for="my_field">My Custom Field</label>
        <input type="text" id="my_field" name="my_field" value="{current_value or ''}">
    </div>
    '''

def on_invoice_updated(self, invoice, request):
    """Process custom fields after invoice update."""
    value = request.form.get('my_field')
    if value:
        self.logger.info('Updated custom field: %s for invoice #%s', value, invoice.invoice_number)
```

### File uploads

If your module injects `<input type="file">` fields, the core form already has
`enctype="multipart/form-data"` on both create and edit pages. Access files via
`request.files.get('field_name')`.

```python
def get_create_form_html(self):
    return '''
    <div class="form-group">
        <label for="my_file">📎 Upload File</label>
        <input type="file" id="my_file" name="my_file" accept=".pdf">
    </div>
    '''

def on_invoice_created(self, invoice, request):
    file = request.files.get('my_file')
    if file and file.filename:
        file.seek(0)  # Always seek(0) before reading
        content = file.read()
        # process content...
```

---

## Database Models

### Defining New Models

Models are defined inside `register_models()` and returned as a dict.
The ModuleManager will create tables automatically (`checkfirst=True`).

```python
def register_models(self, db):
    self._db = db

    class MyRecord(db.Model):
        __tablename__ = 'my_module_record'    # Use unique prefix!
        __table_args__ = {'extend_existing': True}
        id = db.Column(db.Integer, primary_key=True)
        title = db.Column(db.String(200), nullable=False)
        amount = db.Column(db.Float, default=0.0)
        created_at = db.Column(db.DateTime, default=datetime.utcnow)

    self.MyRecord = MyRecord
    return {'MyRecord': MyRecord}  # Tables will be auto-created
```

### Using Core Models

To query models defined in core (`contaautonomo/models.py`), use `extend_existing=True`
and define only the columns you need:

```python
class Expense(db.Model):
    __tablename__ = 'expense'
    __table_args__ = {'extend_existing': True}
    id = db.Column(db.Integer, primary_key=True)
    amount = db.Column(db.Float, nullable=False)
    # ... only columns you need to query

self.Expense = Expense
return {}  # Return empty — table already exists in core
```

### Important Rules

- Always use `__table_args__ = {'extend_existing': True}`
- Use a unique `__tablename__` prefix for new tables (e.g., `mymod_`)
- Store `self._db = db` for later use in business logic
- All DB operations go through `self._db.session`

### CRUD Example

```python
# Create
record = self.MyRecord(title='Test', amount=100.0)
self._db.session.add(record)
self._db.session.commit()

# Read
all_records = self.MyRecord.query.all()
one_record = self.MyRecord.query.get_or_404(id)
filtered = self.MyRecord.query.filter_by(title='Test').first()

# Update
record.amount = 200.0
self._db.session.commit()

# Delete
self._db.session.delete(record)
self._db.session.commit()
```

---

## Routes & Templates

### Registering Routes

Always use Flask Blueprints with a unique `url_prefix`:

```python
def register_routes(self, app):
    bp = Blueprint(
        'my_module',              # Blueprint name (unique)
        __name__,
        template_folder='templates',  # Relative to index.py
        url_prefix='/my-module'       # URL prefix (unique)
    )

    login_required = self.core.login_required
    module = self  # Capture self for closures

    @bp.route('/')
    @login_required
    def index():
        items = module.MyRecord.query.all()
        return render_template('my_list.html', items=items)

    @bp.route('/create', methods=['GET', 'POST'])
    @login_required
    def create():
        if request.method == 'POST':
            # handle form
            return redirect(url_for('my_module.index'))
        return render_template('my_form.html')

    app.register_blueprint(bp)
```

### Template Rules

Templates must extend `base.html`:

```html
{% extends "base.html" %}

{% block title %}My Page{% endblock %}

{% block content %}
<h1>My Module Page</h1>

<!-- Use blueprint-prefixed url_for -->
<a href="{{ url_for('my_module.create') }}">Create New</a>

<!-- Link to core routes (no prefix) -->
<a href="{{ url_for('settings') }}">Settings</a>
<a href="{{ url_for('dashboard') }}">Dashboard</a>

{% endblock %}
```

### URL Generation

Always use blueprint prefix in `url_for()`:

```python
# In Python
url_for('my_module.index')        # → /my-module/
url_for('my_module.create')       # → /my-module/create
url_for('my_module.edit', id=5)   # → /my-module/edit/5

# In Jinja2 templates
{{ url_for('my_module.index') }}
```

For core routes, no prefix needed:
```python
url_for('dashboard')    # → /dashboard
url_for('settings')     # → /settings
```

---

## Navigation Menu

Add items to the main navigation bar:

```python
@property
def nav_items(self):
    return [
        {
            'label': 'My Page',                    # Menu text
            'endpoint': 'my_module.index',          # Blueprint endpoint
            'icon': '📊'                            # Optional emoji icon
        },
        # Multiple items supported
        {
            'label': 'Reports',
            'endpoint': 'my_module.reports',
            'icon': '📈'
        }
    ]
```

### Grouping into Dropdowns

Use the `group` key to place items inside an existing or new dropdown menu.
Core dropdowns (`Invoices`, `System`) are defined in `ModuleManager.get_full_nav()`.
Module items with a matching `group` are appended to that dropdown automatically.

```python
@property
def nav_items(self):
    return [
        {
            'label': 'Invoice Designer',
            'endpoint': 'invoice_designer.designer_index',
            'icon': '🎨',
            'group': 'Invoices'    # Appears inside the Invoices dropdown
        }
    ]
```

Available core groups: `Invoices`, `System`. Using any other group name creates a new dropdown.
Items without `group` appear as top-level links.

### Dynamic Navigation (`get_full_nav`)

The navigation is fully dynamic. `ModuleManager.get_full_nav()` builds the complete menu structure:

1. Core dropdowns (Invoices, System) with their hardcoded items
2. Module items with matching `group` are injected into core dropdowns
3. Ungrouped module items become top-level links
4. Module items with new group names create new dropdowns
5. Settings link at the end

The template (`base.html`) iterates `get_full_nav()` and renders links and dropdowns uniformly.

---

## Settings Integration

Modules inject settings HTML into a specific tab via `get_settings_html()` and `settings_tab`.
Build the panel from a Jinja template in the module's `templates/` folder with
`self.render_settings_template()` — never with f-strings. The template is
auto-escaped, so stored values cannot inject markup, and it works for modules
without a blueprint.

```python
from contaautonomo.core.module_manager import BaseModule
from contaautonomo.utils.settings_forms import secret_from_form

@property
def settings_tab(self):
    return 'general'  # 'general' (default) or 'security'

def get_settings_html(self, settings):
    cfg = self._get_config()
    return self.render_settings_template('my_module_settings_panel.html', cfg=cfg)

def save_settings(self, settings, form):
    if 'my_option' not in form:
        return  # guard: another tab was saved
    cfg = self._get_config()
    cfg.my_option = form.get('my_option', '')
    # Secrets: an empty field keeps the stored value; `<name>__clear` removes it.
    cfg.api_key = secret_from_form(form, 'my_api_key', cfg.api_key)
```

`templates/my_module_settings_panel.html`:

```jinja
{% from "_secret_field.html" import secret_input %}
<h3>My Module Settings</h3>
<div class="form-group">
    <label for="my_option">My Option</label>
    <input type="text" id="my_option" name="my_option" value="{{ cfg.my_option or '' }}">
</div>
<div class="form-group">
    <label for="my_api_key">API key</label>
    {{ secret_input('my_api_key', cfg.api_key) }}
</div>
```

Rules:

- **Never send a stored secret to the browser** (password, API key, token).
  `secret_input` renders an empty password field with "Stored — leave blank to
  keep" and a "Clear the stored value" checkbox.
- Prefix template file names with the module id to avoid clashes.
- Pass data, not pre-built HTML strings, to the template.

---

## Task Scheduler Integration

Register periodic tasks in `on_enable()`:

```python
def on_enable(self):
    self.core.scheduler.add_job(
        job_id='my_module.cleanup',
        func=self._cleanup,
        job_type='daily',       # or 'interval'
        time_str='04:00',       # for daily type
        interval=3600,          # for interval type (seconds)
        description='Daily cleanup',
    )

def on_disable(self):
    self.core.scheduler.remove_job('my_module.cleanup')

def _cleanup(self):
    # runs inside app_context automatically
    pass
```

View all registered tasks at System → Scheduled Tasks.

A job that wakes often and decides itself when to work (an interval kept in a
setting, read from the database so every worker sees it) passes
`schedule=callable`: the callable returns `{'label', 'last_run', 'next_run'}`
(each optional, times as datetimes), and Scheduled Tasks shows those instead
of the wake-up interval and the runs of the process serving the page.
Documents does so for its text reading (`text_job_schedule`).

Each finished run (time, duration, error) is stored in the table
`scheduler_run`, the last 10 per job, so the page shows the same last run on
every worker and after a restart; a job's own `schedule` values still win.

---

## Activity Logging

Modules have two logs: the **activity log**, which the owner reads on System → Logs,
and the **server log** (`self.logger`), for whoever runs the app.

### Activity log (System → Logs)

Write with `self.log()`. It calls the core function `log.write` with your module as
the source:

```python
self.log('expense_created', f'#{exp.id}', category='expense')
self.log('bank_statement_imported', {'file': name, 'imported': 12, 'bad_lines': 1},
         category='bank', level='warning')
```

| Argument | Rule |
|---|---|
| `action` | What happened: snake_case, the object then a past-tense verb (`invoice_issued`, `backup_restored`, `ai_parse_failed`). Always a literal, so entries can be searched |
| `details` | Optional. Text, or a dict that is stored as compact JSON. Cut to 2,000 characters |
| `category` | The area the Logs page filters by, one of `LOG_CATEGORIES`: `auth`, `settings`, `system`, `invoice`, `expense`, `bank`, `tax`, `report`, `backup`, `documents`, `ai`, `messages`, `verifactu`. Default: the module id |
| `level` | `info` (default) for something done; `warning` for something refused or worth a look (a rejected file, a restore that replaced data); `error` for something that failed. Warnings and errors also go to the server log as `module.<id>`, with the action only |

Each entry also stores its source (`core` or the module id). The Logs page shows the
level and the source and filters by level (*Warnings and errors*, *Errors*).
`self.log()` never raises: a problem writing the entry is reported in the server log
and your code goes on. Modules never call `core.log_activity()` or
`core.set_activity_logger()` themselves; a test checks it, and that every call names a
literal action, a category from the list and a known level.

**What to log.** Every change the owner makes or the app makes for them (created,
updated, deleted, issued, sent, imported, restored), everything sent out of the app
(e-mail, AI provider, AEAT), security events (tokens, logins) and failures. Not page
views or reads.

**What never to log.** Passwords, API keys, tokens, encryption keys, file contents or
whole documents. Keep personal data to what identifies the record: an invoice number,
not the customer's address. The log is kept for the retention days set in Settings.

### Reacting to entries

`self.core.add_activity_listener(callback)` calls `callback(entry)` after each entry
is written (`entry`: `action`, `category`, `details`, `level`, `source`); remove it with
`remove_activity_listener` in `on_disable`. A listener that raises is logged and
skipped. Verifactu uses it to turn `backup_restored` into its own event record.

### Server log (`self.logger`)

Every module gets `self.logger`, a Python `logging.Logger` named `module.<module_id>`:

```python
self.logger.debug('Processing item %d', item_id)
self.logger.warning('Non-PDF file rejected: %s', filename)
try:
    ...
except OSError:
    self.logger.exception('Could not save the receipt for expense %d', exp.id)
```

Pass values as arguments (`'%s', value`), never an f-string: the line is only built
when it is written. In an `except` block use `.exception()`, which keeps the
traceback. Lint enforces both (ruff `G`, `LOG`, `TRY400`). Lines carry the request id,
so a server-log line can be matched with the request that wrote it.

---

## Dashboard Integration

Provide data for dashboard panels:

```python
def get_dashboard_panels(self):
    # Query your data
    total = self.MyRecord.query.count()

    return [{
        'id': 'my_dashboard_widget',
        'data': {
            'total_records': total,
            'status': 'active'
        },
        'order': 20  # Lower = appears first
    }]
```

Dashboard panels are accessible in the core dashboard template via `module_manager.get_dashboard_panels()`.

---

## Invoice Template Integration

Modules can provide custom invoice PDF templates. The core auto-discovers templates
from `invoice_templates/` and collects additional templates from enabled modules.
All templates appear in Settings → General → Invoice PDF Template dropdown.

### Registering a template

```python
def get_invoice_templates(self):
    """Return invoice PDF templates provided by this module."""
    return [{
        'id': 'my_custom_invoice',           # unique ID (used in Settings.invoice_template)
        'name': 'My Custom Invoice Layout',  # shown in dropdown
        'path': os.path.join(os.path.dirname(__file__), 'templates', 'my_custom_invoice.py'),
    }]
```

A module that builds the PDF itself (the Invoice Designer does) gives a
`render` callable instead of `path`: `render(invoice, customer, settings)`
returns the PDF bytes, or None when the template no longer exists, and the core
then uses the default template. The core never imports the module.

### Building an invoice PDF

One place builds every invoice PDF (`contaautonomo/core/invoice_pdf.py`), and callers use it
through two core registry functions:

- `invoice.render_pdf(invoice_id)` → `{"pdf": bytes, "template": str,
  "fallback": bool}`: the PDF in the template chosen in Settings, after every
  module's `filter_invoice_pdf`. Only a listed template is used; a chosen id
  that is not listed, a `render` that returns None or a missing file gives the
  default template, with `fallback` true. It does not store the PDF: use
  `core.invoice_service.attach_pdf` for that.
- `invoice.list_pdf_templates()` → `{"data": [{"id", "name", "module_id"}]}`:
  what the Settings dropdown shows (`module_id` is `core` for the files in
  `invoice_templates/`).
- `invoice.list_blocks()` → `{"data": [block]}`: the blocks of all enabled
  modules (see *Invoice layout blocks*), each with its `render` callable and
  `module_id`. The Invoice Designer reads them this way; it is for modules
  only, not for the ledger assistant or the API.

```python
result = self.core.functions.call('invoice.render_pdf', invoice_id=invoice.id)
pdf_bytes = result['pdf']
```

### Template file contract

The template `.py` file must define a `generate_invoice_pdf` function:

```python
def generate_invoice_pdf(invoice, customer, settings):
    """
    Args:
        invoice: Invoice object (.invoice_number, .invoice_date, .amount_usd, .amount_eur,
                 .currency, .items, .notes, .bank, .customer, .status, .pdf_hash)
        customer: Customer object or None (.name, .vat_number, .address, .city, .country, .tax_type)
        settings: Settings object (.business_name, .owner_name, .vat_number, .nie_number, .address, etc.)

    Returns:
        io.BytesIO buffer containing the generated PDF
    """
```

Optionally accept a `Bank` parameter for querying the default bank:

```python
def generate_invoice_pdf(invoice, customer, settings, Bank):
```

The core detects the signature via `inspect.signature` and passes `Bank` only if the parameter exists.

### Invoice layout blocks

A module that needs something on every invoice (a tax QR, a legal notice) does
not need its own template: it declares a **block**, and the invoice designer
places it in its layouts. The core collects the blocks of all enabled modules
and gives them out through the registry function `invoice.list_blocks`; the
designer lists them under *Blocks from modules*, offers only the slots the
module allows, and calls the module to draw the block when it builds a PDF.

`get_invoice_blocks()` and `filter_invoice_pdf()` stay module methods, not
registry functions: every module may contribute (a block each, a change to the
PDF each), while a registry function has one owner.

```python
def get_invoice_blocks(self):
    return [{
        'id': 'verifactu_qr',                 # unique; stored in the template config
        'label': 'Verifactu QR',
        'help': 'AEAT rules: top of page 1, centred or towards the left, 30–40 mm.',
        'required': True,                     # False = suggested (the user may hide it)
        'slots': ['top-center', 'top-left'],  # allowed designer slots
        'default_slot': 'top-center',         # suggested slot (★ in the form)
        'options': [{'id': 'size_mm', 'label': 'Size', 'default': 30,
                     'choices': [[30, '30 × 30 mm'], [35, '35 × 35 mm'], [40, '40 × 40 mm']]}],
        'render': self._render_qr_block,      # (invoice, ctx) -> list of ReportLab flowables
    }]
```

`ctx` gives `slot`, `align` (`left`, `center` or `right`), `options` (the chosen
values), `font`, `font_bold` and `preview` (True in the designer preview, where
`invoice` is sample data). Return `[]` to draw nothing (e.g. a draft). A block
that is never placed in a template, or placed where it is not allowed, goes to
its `default_slot`; a required block cannot be hidden. An exception in `render`
is logged and the block is left out. Templates that are not designer templates
do not show blocks; a module that must reach every PDF also uses
`filter_invoice_pdf` (Verifactu does, and skips PDFs that already show its QR).

---

## Report Integration

The Reports module collects data from **any** enabled module that implements
`get_report_sections()`. There is **no direct dependency** between Reports and
any specific data module (e.g. Expenses). The coupling is purely through a
data contract — the format of dicts returned by `query_fn`.

### How it works

1. Reports module calls `core.module_manager.get_report_sections()`
2. Every enabled module that overrides `get_report_sections()` contributes sections
3. Reports matches sections by `id` and calls `query_fn(start_date, end_date)`
4. The returned data is passed to the report template for PDF rendering

This means you can replace the built-in Expenses module with your own — as long
as it returns sections with the same `id` and data format, Reports will use it
automatically.

### Registering a report section

```python
def get_report_sections(self):
    return [{
        'id': 'expenses',           # Section identifier (see known IDs below)
        'title': 'Expenses',        # Human-readable title
        'query_fn': self._get_data  # callable(start_date, end_date) -> list[dict]
    }]
```

### Known section IDs and their data contracts

#### `expenses`

Used by report type `expenses` and `combined`. `query_fn` must return:

```python
[{
    'expense_date': '15/03/2026',       # str, DD/MM/YYYY
    'invoice_number': 'INV-001',        # str
    'contractor_name': 'Acme Corp',     # str
    'category': 'Software',            # str
    'description': 'Monthly license',   # str
    'amount_eur': 99.00,                # float, amount in EUR
    # Optional (report IVA columns; '–' when missing):
    'vat_rate_pct': 21.0,               # float | None, IVA rate in %
    'vat_eur': 17.18,                   # float | None, IVA amount in EUR
    'reverse_charge': False,            # bool, row shown as 'ISP' + Art. 194 note
}]
```

#### `ss_payments`

Social Security payments. `query_fn` must return:

```python
[{
    'payment_date': '01/03/2026',       # str, DD/MM/YYYY
    'description': 'Monthly SS quota',  # str
    'amount': 300.00                    # float, EUR
}]
```

### Adding a custom section

Any module can add its own section to the report. The report template
renders unknown sections as generic tables automatically.

```python
def get_report_sections(self):
    return [{
        'id': 'adjusted_income',
        'title': 'Adjusted Income (Module X)',
        'query_fn': self._calc_adjusted_income,
        # Optional: explicit column definitions
        'columns': [
            {'key': 'period', 'label': 'Period', 'width': 4},
            {'key': 'original', 'label': 'Original (EUR)', 'width': 4},
            {'key': 'adjusted', 'label': 'Adjusted (EUR)', 'width': 4},
            {'key': 'difference', 'label': 'Difference (EUR)', 'width': 4},
        ],
        # Optional: which field to sum for a TOTAL row
        'total_field': 'adjusted',
    }]

def _calc_adjusted_income(self, start_date, end_date):
    return [
        {'period': 'Q1', 'original': 5000.0, 'adjusted': 4500.0, 'difference': -500.0},
        {'period': 'Q2', 'original': 6000.0, 'adjusted': 5800.0, 'difference': -200.0},
    ]
```

If `columns` is omitted, the template auto-detects columns from dict keys.
If `total_field` is provided, a TOTAL row is appended with the sum of that field.

---

## Module Lifecycle

```
1. App starts
   └── ModuleManager.discover_modules()
       └── Scans modules/ directory
       └── Imports index.py, finds BaseModule subclass

2. ModuleManager.load_enabled_modules()
   └── ensure_dependencies(): enables missing dependencies of enabled modules
   └── For each enabled module:
       ├── Instantiate: module = ModuleClass(core_services)
       ├── register_models(db) → creates DB tables
       ├── register_routes(app) → registers Blueprint
       ├── register_template_filters(app)
       └── on_enable()

3. App running
   └── Module routes handle requests
   └── Module nav items shown in menu
   └── Module dashboard/report integrations active

4. Module disabled (via Settings)
   └── on_disable() called
   └── Module removed from active modules
   └── Nav items disappear
   └── Routes still registered (need restart to fully remove)
```

### Enable/Disable Flow

- Enabling: takes effect immediately (module loaded at runtime); its dependencies are enabled first, unless a module that `provides` them is already enabled
- Disabling a module that an enabled module depends on is refused, unless another enabled module provides it
- Disabling: nav items removed immediately, full cleanup on restart
- DB tables are never dropped on disable (data preserved)

---

## Examples

### Example 1: Simple Notes Module

```python
# modules/notes/index.py
from contaautonomo.core.module_manager import BaseModule
from flask import Blueprint, render_template, request, redirect, url_for, flash
from datetime import datetime

class NotesModule(BaseModule):

    @property
    def module_id(self):
        return 'notes'

    @property
    def name(self):
        return 'Notes'

    @property
    def description(self):
        return 'Simple note-taking module'

    @property
    def nav_items(self):
        return [{'label': 'Notes', 'endpoint': 'notes.notes_list'}]

    def register_models(self, db):
        self._db = db

        class Note(db.Model):
            __tablename__ = 'notes_note'
            __table_args__ = {'extend_existing': True}
            id = db.Column(db.Integer, primary_key=True)
            title = db.Column(db.String(200), nullable=False)
            content = db.Column(db.Text)
            created_at = db.Column(db.DateTime, default=datetime.utcnow)

        self.Note = Note
        return {'Note': Note}

    def register_routes(self, app):
        bp = Blueprint('notes', __name__,
                       template_folder='templates',
                       url_prefix='/notes')
        login_required = self.core.login_required
        module = self

        @bp.route('/')
        @login_required
        def notes_list():
            notes = module.Note.query.order_by(
                module.Note.created_at.desc()
            ).all()
            return render_template('notes_list.html', notes=notes)

        @bp.route('/add', methods=['POST'])
        @login_required
        def notes_add():
            note = module.Note(
                title=request.form['title'],
                content=request.form.get('content', '')
            )
            module._db.session.add(note)
            module._db.session.commit()
            flash('Note added!', 'success')
            return redirect(url_for('notes.notes_list'))

        @bp.route('/delete/<int:id>', methods=['POST'])
        @login_required
        def notes_delete(id):
            note = module.Note.query.get_or_404(id)
            module._db.session.delete(note)
            module._db.session.commit()
            flash('Note deleted!', 'success')
            return redirect(url_for('notes.notes_list'))

        app.register_blueprint(bp)
```

### Example 2: Module with File Uploads

```python
def _upload_file(self):
    file = request.files.get('file')
    if file and file.filename:
        upload_dir = self.core.get_upload_path('my_module_files')
        from werkzeug.utils import secure_filename
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        safe_name = f"{timestamp}_{filename}"
        file.save(os.path.join(upload_dir, safe_name))
        return safe_name
    return None
```

---

## Best Practices

1. **Table naming**: Prefix table names with module id: `mymod_records`, `mymod_settings`
2. **Blueprint naming**: Use `module_id` as blueprint name
3. **URL prefix**: Use kebab-case: `/my-module/`
4. **Always use `extend_existing=True`** on all model definitions
5. **Capture `self` as `module`** in route closures (Python scoping)
6. **Use `self.core.login_required`** — don't import from app directly
7. **Handle errors gracefully**: wrap DB operations in try/except, rollback on failure
8. **Don't modify core models**: only read from them via `extend_existing`
9. **Templates extend `base.html`**: ensures consistent navigation and styling
10. **Use `url_for('blueprint.endpoint')`**: never hardcode URLs
11. **Never `from contaautonomo.app import ...`** in modules — use `self.core` for all core access. Direct imports from `app` cause circular import issues where values may be `None`.
12. **No ORM relationships across modules**: models defined with `extend_existing=True` don't inherit relationships from core. Use explicit queries (e.g. `Contractor.query.get(expense.contractor_id)`) instead of `expense.contractor`.
13. **Use `self.core.db` for DB session** — never import `db` from `app`. Use `self.core.db.session.commit()` in service code. Importing `db` from `app` can cause "Flask app not registered with this SQLAlchemy instance" errors.
14. **Always `file.seek(0)` before reading** uploaded files — the stream position may be at the end if Flask or another handler already read it.
15. **Use `self.log()`** for the activity log (System → Logs) and `self.logger` for the server log; see *Activity Logging* for actions, categories, levels and what never to log.
16. **Pass invoice objects, not IDs** to `InvoiceService` methods when you already have the object — avoids unnecessary DB queries and SQLAlchemy context issues.
17. **Module HTML must be safe** (sanitization contract). Hooks like `get_settings_html`, `get_invoice_view_panels`, `get_create_form_html` are injected into pages via `{{ html | safe }}`. Never concatenate raw user/DB values into that HTML — render via `render_template_string()` (Jinja auto-escapes) or escape with `markupsafe.escape()` first. New `| safe` usage in core templates should be flagged in review.
18. **Validate uploaded file content, not just the extension** — use `file_validation.validate_filestorage(file, ext)` (magic-byte sniff) so a renamed file is rejected.
19. **Use another module through registry functions** — `self.core.functions.call('<area.name>', ...)`, after `available(name)` when the function is optional (see `docs/MODULES_DOCUMENTATION.md` → "Functions"). Declare what you offer in `get_functions()`. Never import another module's code (a test fails on it) and never reach into `module_manager.modules`; when a module itself is needed, use `provider_of('<module id>')`.

### Replacing a module

A module that declares the same registry functions replaces another for those functions; a dependency that names a function is met by it, with no `provides`. To stand in for a whole module (its pages, its dependants that name the module id), declare the replaced module's id:

```python
@property
def provides(self):
    return ['expenses']
```

The replacement must have every name in the replaced module's `interface` (no bundled module declares one), otherwise `provider_of` skips it and logs a warning. The `expense` table columns a replacement expenses module must fill are listed in `docs/MODULES_DOCUMENTATION.md` → "Replacing a module".

---

## Troubleshooting

### Module not appearing in Settings → Modules

- Check `modules/<name>/index.py` exists
- Verify class inherits from `BaseModule`
- Check console for `[ModuleManager] Error discovering module` messages
- Ensure `__init__.py` exists in module directory

### "Could not build url for endpoint"

- Use blueprint prefix: `url_for('my_module.my_route')` not `url_for('my_route')`
- Check blueprint name matches in `Blueprint('my_module', ...)` and `url_for('my_module.xxx')`

### Template not found

- Ensure `template_folder='templates'` in Blueprint constructor
- Template file must be in `modules/<name>/templates/`
- If core has a template with same name, delete the core one

### Database table not created

- Return model dict from `register_models()`: `return {'MyModel': MyModel}`
- Check `__tablename__` is set
- Check console for errors during module loading

### Module enabled but routes not working

- Restart the application after enabling
- Check console for `[ModuleManager] Loaded module: ...` message
- Verify Blueprint `url_prefix` doesn't conflict with existing routes

### "Flask app is not registered with this SQLAlchemy instance"

- Do NOT import `db` from `app` in module code or services
- Use `self.core.db` (or `self._core.db` in services) for all DB session operations
- Pass invoice/model objects directly to service methods instead of IDs when possible
- This error typically occurs when `from contaautonomo.app import db` creates a reference to a different SQLAlchemy context

### File upload returns empty content

- Always call `file.seek(0)` before `file.read()` — the stream position may already be at the end
- Check that the form has `enctype="multipart/form-data"` (automatic for create/edit when modules inject form HTML)
