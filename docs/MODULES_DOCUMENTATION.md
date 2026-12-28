# Core & Modules Documentation

Technical reference for the Autónomos application architecture.

## Table of Contents

1. [Core Components](#core-components)
2. [Module System](#module-system)
3. [CoreServices API](#coreservices-api)
4. [Existing Modules](#existing-modules)
5. [Creating a Module](#creating-a-module)
6. [Authentication Providers](#authentication-providers)

---

## Core Components

### Package Layout

The core is the `contaautonomo` package; plug-in modules stay in `modules/`.

| Import | What it holds |
|---|---|
| `contaautonomo.app` | The Flask app, `db`, `login_required`, `log_activity`, `bootstrap()`; re-exports the models |
| `contaautonomo.models` | The core models: `Invoice`, `InvoiceItem`, `Customer`, `Bank`, `Settings`, `Contractor`, `Expense`, `TaxForm`, `Document`, `SSPayment`, `Message` |
| `contaautonomo.routes.*` | The core routes, one file per area: `invoices` (with the lifecycle: issue, mark paid, annul, rectify), `dashboard`, `customers`, `contractors`, `settings`, `messages`, `system`. Endpoint names are unchanged (`url_for('dashboard')`) |
| `contaautonomo.core.module_manager` | `BaseModule`, `CoreServices`, `ModuleManager`, storage backends, loggers, scheduler |
| `contaautonomo.core.functions` | The function registry: `Function`, `Param`, `FunctionRegistry` |
| `contaautonomo.core.*` | `core_functions`, `message_center`, `invoice_pdf`, `invoice_amounts`, `pdf_text`, `repositories`, `schema_migrations` |
| `contaautonomo.security.*` | `auth` (`AuthProvider`, `AuthResult`), `auth_routes`, `secret_box` (`EncryptedString`), `rate_limit`, `file_validation` |
| `contaautonomo.utils.*` | `constants`, `timeutil`, `db_helpers`, `currency_converter`, `api_errors` (`ApiError`), `settings_forms` |
| `contaautonomo.paths` | `data_dir()`, `instance_dir()`, `MODULES_DIR` |

A module imports `from contaautonomo.core.module_manager import BaseModule`.
The 2.x top-level names (`module_manager`, `app`, `functions`, …) still
import the same module objects, with a `DeprecationWarning` naming the new
one; they go in the next major version.

Runtime data — `instance/` (database, keys, auth config), `logs/`, `backups/`
and the uploaded files — lives in the data folder: the repository root (`/app`
in the image) unless `CONTAAUTONOMO_DATA_DIR` names another folder.
`core.app_path` returns it. The core's templates, static files and invoice
templates are in the package (`contaautonomo/templates/`, `static/`,
`invoice_templates/`).

### Models (`contaautonomo/models.py`)

| Model | Table | Description |
|-------|-------|-------------|
| `Customer` | `customer` | Client information (name, VAT number, structured address, `tax_type`, `timezone`) |
| `Invoice` | `invoice` | Invoice records, including lifecycle fields (`series`, `sequence_number`, `issued_at`, rectificative linkage) and the fiscal snapshot (`snap_vat_rate`, `snap_vat_amount`, `snap_taxable_base`, `snap_customer`) |
| `InvoiceItem` | `invoice_item` | Line items for invoices; optional per-line `vat_rate` (defaults to the header rate at issue) |
| `Bank` | `bank` | Bank account details |
| `Settings` | `settings` | Application configuration (single row) |
| `Contractor` | `contractor` | Contractor/vendor info |
| `Expense` | `expense` | Expense records with VAT breakdown (`net_amount`, `vat_rate`, `vat_amount`, `deductible`, `deductible_pct`) |
| `Message` | `message` | Message center: `source`, `dedupe_key` (unique with `source`), `text`, `level`, `image`, `created_at`, `read_at`, `deleted_at` (see *Message Center*) |

#### Invoice amount columns

The amount columns keep historical names. Their meaning depends on the invoice
currency:

| Column | EUR invoice | Any other currency (USD, GBP, CZK, …) |
|--------|-------------|----------------------------------------|
| `amount_eur` | Entered total | Total converted to EUR — the tax base |
| `amount_usd` | Total converted to USD | Entered total, in the invoice currency |
| `exchange_rate` | USD→EUR rate | USD→EUR for USD invoices; `<currency>`→EUR otherwise |
| `unit_price_usd`, `subtotal_usd` (items) | Invoice currency | Invoice currency |

`app.invoice_amounts()` is the single conversion used by the create and edit
routes and by Recurring Invoices. Currencies other than EUR and USD are
converted through `CurrencyService.convert()` with the configured rate
provider; when no rate is available the invoice is not saved. Renaming the
columns (for example to `amount_original`) is a planned follow-up.

### Invoice Lifecycle

Invoices move through an explicit lifecycle. Issued and paid invoices are
immutable; corrections go through rectificative invoices.

```mermaid
stateDiagram-v2
    [*] --> draft: create
    draft --> issued: Issue (assigns series/sequence,\nfreezes fiscal snapshot)
    issued --> paid: Mark paid / bank reconciliation
    issued --> cancelled: Annul (retained for audit)
    issued --> issued: Rectify (creates a linked\nnew draft, original untouched)
    paid --> cancelled: Annul
```

Key rules:

- **New invoices are always drafts.** The create and edit forms and the REST
  API never set the status directly; it changes only through the lifecycle
  actions (Issue, Mark paid, Annul, Rectify). A posted status other than the
  current one is rejected.
- **Draft** invoices behave like the legacy `pending` status: freely editable
  and deletable. Legacy `pending` invoices keep those semantics unchanged and
  can be marked paid without issuing.
- **Issue** is one-way. A number filled in on the draft is kept; when it is
  `<series>-<n>` or `<series>/<n>` (e.g. `2026-11`), `n` becomes its
  `sequence_number`, unless another invoice of the series already has it. A
  temporary number the app gave the draft (`RECT-…` from Rectify, `REC…` from
  a recurring template) is replaced with the next number of the series,
  `<series>/<NNNN>` (from `MAX(sequence_number)`, collision-safe). Issue also
  freezes the fiscal snapshot, so later edits to the customer or tax settings
  never change the meaning of an issued invoice.
- **Issued, paid and annulled** invoices cannot be edited or deleted —
  enforced in the core routes, in `InvoiceService`, and in the REST API
  (one rule: `constants.invoice_locked`). The only forward transitions are *Mark
  paid* and *Annul*. Legacy invoices cancelled before the lifecycle existed
  (no `issued_at`) stay editable.
- **Legacy settled invoices** — paid or cancelled without ever being issued
  through the app — are left as they are; the invoice page labels them
  (no sequential number, fiscal snapshot or Verifactu record).
- **Rectify** creates a new draft pre-filled from the original, linked via
  `rectifies_invoice_id` + `rectification_type` (`sustitucion` | `diferencias`),
  in a dedicated `R<year>` series. The original invoice is never mutated.
- The lifecycle hooks (`on_invoice_issued`, `on_invoice_rectified`,
  `on_invoice_annulled`) run **inside the transition transaction**: a raising
  module aborts the transition. This is how the Verifactu module guarantees a
  billing record exists for every issued invoice.
- **Invoice PDF**: a PDF the app generated (`invoice.pdf_generated`) is
  discarded when a draft is edited and when it is issued, so the next preview
  or download is rebuilt with the current data — after Issue: the final
  number, the IVA snapshot and the Verifactu QR. A PDF attached by the user is
  never discarded. *Regenerate PDF* on the invoice page rebuilds any unpaid
  invoice's PDF on request.
- **Income rule** (devengo, owner decision 2026-10-03): an invoice counts as
  income in the year of its `invoice_date` whatever its payment status; only
  `cancelled` invoices are excluded. One helper, `constants.counts_as_income()`,
  is used by the dashboard, the Modelo 130/303 drafts, the IRPF Estimator and
  the RETA Advisor, so their figures agree.

### Core Routes

| Route | Description |
|-------|-------------|
| `/` | Dashboard (clickable invoice rows navigate to view) |
| `/invoices` | Invoice list with filters, sorting, pagination (clickable rows) |
| `/create` | Create invoice — always `draft` (calls `module_manager.on_invoice_created` after commit) |
| `/edit/<id>` | Edit invoice — blocked once issued; never changes the status (calls `module_manager.on_invoice_updated` after commit) |
| `/view/<id>` | View invoice (renders `module_manager.get_invoice_actions` + `get_invoice_view_panels`) |
| `/issue/<id>` | POST — issue a draft: sequential number + fiscal snapshot; fires `on_invoice_issued` (blocking) |
| `/mark-paid/<id>` | POST — mark an issued/pending invoice as paid |
| `/rectify/<id>` | POST — create a linked rectificative draft; fires `on_invoice_rectified` (blocking) |
| `/annul/<id>` | POST — annul an issued invoice (kept, excluded from income); fires `on_invoice_annulled` (blocking) |
| `/delete/<id>` | POST — delete invoice (drafts and legacy `pending` only); fires `on_invoice_deleted` first, then removes the PDF file once the delete is committed |
| `/generate-pdf/<id>` | Generate/download invoice PDF |
| `/preview-pdf/<id>` | Preview invoice PDF in browser |
| `/settings` | Settings (all tabs — each saves independently) |
| `/logs` | System activity logs |
| `/scheduler` | Scheduled tasks overview |
| `/customers/*` | Customer CRUD |
| `/contractors/*` | Contractor CRUD |
| `/manifest.webmanifest` | Web app manifest (public): name, icons, `start_url`; with Expenses loaded also the "Capture a receipt" shortcut and the share target `/expenses/capture/share` |
| `/sw.js` | Service worker (public, `contaautonomo/static/js/sw.js`, scope `/`, `Cache-Control: no-cache`). It caches nothing; it only receives shared photos and hands them to the capture page |

### Security

- **CSRF Protection**: Flask-WTF CSRFProtect — auto-injected into all POST forms via meta tag
- **Rate Limiting**: Flask-Limiter (memory storage) — configurable per-route
- **Security Headers**: X-Content-Type-Options, X-Frame-Options, X-XSS-Protection, Referrer-Policy, HSTS (when FORCE_HTTPS=1)
- **Session Security**: HttpOnly cookies, SameSite=Lax, Secure (when HTTPS), 1-hour lifetime
- **Auth Blueprint**: CSRF-protected like every form; login and setup carry the token in the form itself (they do not extend `base.html`)
- **Credentials at rest**: `contaautonomo/security/secret_box.py` encrypts stored service credentials
  (Fernet, prefix `enc:v1:`) with `CREDENTIALS_KEY` or `instance/credentials.key`.
  Columns use the `EncryptedString` type; JSON-stored values (SMTP password) and
  the raw-SQL API token call `encrypt()` / `decrypt()` directly. Backups (raw SQL
  dump) therefore contain ciphertext only. Plaintext values from earlier
  versions are encrypted once at start-up (`encrypt_existing()`), in the core
  and in each module's `on_enable`.

### Activity Logging

Core provides two logger backends:

- `FileActivityLogger` — JSON-lines files, one per day in `logs/` directory
  (`ts`, `action`, `cat`, `details`, `user`, `level`, `src`)
- `DbActivityLogger` — SQLite `activity_log` table (`timestamp`, `action`, `category`,
  `details`, `user`, `level`, `source`; a table made before levels existed gets the
  last two columns at start-up)

Every entry has a level (`info`, `warning`, `error`; `LOG_LEVELS`) and a source (`core`
or the module id). Entries written before levels existed read as `info`. The Logs page
(`/logs`) shows both and filters by level (`?level=warning` for warnings and errors,
`?level=error`). `core.add_activity_listener(callback)` calls `callback(entry)` after
each entry is written; Verifactu uses it for its event records.

### Currency Symbols (`contaautonomo/utils/currency_converter.py`)

Shared registry of 50+ currency code → symbol mappings. All templates and modules should use this instead of local dicts:

```python
from contaautonomo.utils.currency_converter import get_currency_symbol, CURRENCY_SYMBOLS

sym = get_currency_symbol('PLN')   # → 'zł'
sym = get_currency_symbol('EUR')   # → '€'
sym = get_currency_symbol('XOF')   # → 'XOF' (fallback to code)
```

Configurable in Settings → General Settings → System Logs. Modules have two logging mechanisms:

- Activity log (user-visible, System → Logs): `self.log(action, details, category=..., level=...)`,
  which calls the registry function `log.write` with the module as `source`. `action` is a
  snake_case literal (object, then a past-tense verb); `category` one of `LOG_CATEGORIES` (`auth`,
  `settings`, `system`, `invoice`, `expense`, `bank`, `tax`, `report`, `backup`, `documents`, `ai`,
  `messages`, `verifactu`); `details` text or a dict (compact JSON), up to 2,000 characters;
  `level` `info` (default), `warning` or `error`. A warning or error also goes to the server log
  as `module.<source>`, with the action only. `self.log()` never raises. Never log passwords,
  keys, tokens or file contents. Modules do not call `core.log_activity()`; a test checks every
  module's calls (`tests/test_activity_log_levels.py`). Rules and examples: `modules/README.md` →
  *Activity Logging*
- Python logger (console): `self.logger.info(...)` — named `module.<module_id>`, for developer
  diagnostics. Lazy `%s` arguments, `.exception()` in `except` blocks; ruff `G`, `LOG` and
  `TRY400` enforce it

### Task Scheduler

Built-in lightweight scheduler (`TaskScheduler`) runs a daemon thread checking every 30 seconds.

```python
# In module on_enable():
self.core.scheduler.add_job(
    job_id='my_module.daily_task',
    func=self._my_task,
    job_type='daily',       # or 'interval'
    time_str='03:00',       # for daily
    interval=3600,          # for interval (seconds)
    description='My daily task',
)
```

View registered tasks at System → Scheduled Tasks.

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

## Module System

### Lifecycle

```
App startup
  └─ ModuleManager.discover_modules()    # scan modules/ directory
  └─ ModuleManager.load_enabled_modules()
       └─ For each enabled module:
            ├─ register_models(db)       # create DB tables
            ├─ register_routes(app)      # register Blueprint
            ├─ register_template_filters(app)
            └─ on_enable()               # init, migrations, scheduler jobs
  └─ scheduler.start()                   # start background thread
```

### Module States

- Stored in `module_enabled` table
- Toggle in Settings → Modules
- Restart required for full effect

---

## CoreServices API

Every module receives `self.core` — a `CoreServices` instance.

### Properties

| Property | Type | Description |
|----------|------|-------------|
| `core.app` | `Flask` | Flask application |
| `core.db` | `SQLAlchemy` | Database instance |
| `core.app_path` | `str` | The data folder (`instance/`, `logs/`, `backups/`, uploads): the repository root unless `CONTAAUTONOMO_DATA_DIR` is set |
| `core.storage` | `FileStorageBackend` | Active file storage backend |
| `core.activity_logger` | `ActivityLogger` | Active logger instance |
| `core.scheduler` | `TaskScheduler` | Task scheduler |
| `core.module_manager` | `ModuleManager` | Module manager (access other modules' data via contracts) |
| `core.functions` | `FunctionRegistry` | Named functions of the core and the modules — see [Functions](#functions) |
| `core.invoice_service` | `InvoiceService` | Safe API for reading/writing invoices (PAID = read-only) |
| `core.currency_service` | `CurrencyService` | Exchange rate API — get rates, convert amounts, register custom providers |

### Methods

| Method | Description |
|--------|-------------|
| `get_settings()` | Get `Settings` model instance |
| `get_upload_path(subfolder)` | Get/create upload directory, returns absolute path |
| `flash(message, category)` | Flash a message to the user |
| `deployment_key(env_var, purpose, file_name)` | A per-deployment secret that must outlive `SECRET_KEY` rotation: the `env_var` environment variable, else `instance/<file_name>` created on first use (mode `0600`; `<env_var>_FILE` moves it). The module names its key and file — the core keeps no module's key settings. Verifactu (`VERIFACTU_KEY`, `verifactu.key`) and Backup (`BACKUP_KEY`, `backup.key`) use it |
| `deployment_key_path(env_var, file_name)` | Where that key file is |
| `login_required(f)` | Decorator to protect routes |
| `save_file(file_data, subfolder, filename)` | Save file via storage backend |
| `delete_file(storage_key)` | Delete file via storage backend |
| `send_file(storage_key, download_name)` | Send file as download response |
| `file_exists(storage_key)` | Check if file exists |
| `set_storage_backend(backend)` | Replace file storage (used by external_storage module) |
| `log_activity(action, category, details, user, level, source)` | The core's own activity log entries (modules use `self.log()`) |
| `add_activity_listener(callback)`, `remove_activity_listener(callback)` | Call `callback(entry)` after each entry is written |
| `set_activity_logger(logger)` | Replace where entries are stored; a logger whose `log()` has no `level`/`source` still gets the first four arguments |
| `get_activity_log(limit, category, offset)` | Retrieve log entries |

### InvoiceService (`core.invoice_service`)

Safe, controlled API for modules to interact with invoices.

| Method | Description |
|--------|-------------|
| `get(invoice_id)` | Get invoice by ID |
| `get_all(**filters)` | Query invoices with filters |
| `get_by_number(invoice_number)` | Get invoice by number |
| `is_locked(invoice)` | True if the invoice is **issued or paid** (immutable — corrections go through a rectificative) |
| `has_pdf(invoice_or_id)` | True if PDF exists on disk. Accepts Invoice object or int ID. |
| `get_pdf_path(invoice_or_id)` | Filesystem path to PDF or None. Accepts Invoice object or int ID. |
| `update(invoice_id, **fields)` | Update fields (raises `ValueError` if locked) |
| `attach_pdf(invoice_or_id, file_data, filename)` | Save PDF, compute hash. Accepts Invoice object or int ID. Raises `ValueError` if locked + sealed. Logs file size, hash, replaced/new status. |

Prefer passing Invoice objects instead of IDs to avoid unnecessary DB queries.

### CurrencyService (`core.currency_service`)

Exchange rate API for modules. Default provider: ECB (European Central Bank) with exchangerate-api fallback. Modules can register custom rate providers.

#### Rate Operations

| Method | Args | Returns | Description |
|--------|------|---------|-------------|
| `get_rate(from_currency, to_currency, date_str)` | `str`, `str`, `str` | `(float, str)` | Get exchange rate between two currencies. Returns `(rate, actual_date)`. |
| `get_rates(currencies, base, date_str)` | `list`, `str`, `str` | `dict` | Get rates for multiple currencies relative to base. Returns `{code: rate}`. |
| `convert(amount, from_currency, to_currency, date_str)` | `float`, `str`, `str`, `str` | `(float, float, str)` | Convert amount. Returns `(converted_amount, rate, actual_date)`. |

#### Provider Management

| Method | Args | Returns | Description |
|--------|------|---------|-------------|
| `register_provider(name, provider_fn)` | `str`, `callable` | `None` | Register a custom rate provider. `provider_fn(from_cur, to_cur, date_str)` must return `(rate, actual_date)` or `(None, None)`. |
| `unregister_provider(name)` | `str` | `None` | Remove a custom provider. |
| `set_active_provider(name)` | `str` or `None` | `None` | Switch to a custom provider. `None` reverts to default ECB. |
| `active_provider` | — | `str` or `None` | Name of the active provider. |
| `available_providers` | — | `list[str]` | List of registered provider names. |

#### Built-in Providers

The following providers are available in `contaautonomo/utils/currency_converter.py` and can be registered by modules or selected in Settings → General → Exchange Rate Source:

| Provider | Key | API Key | Notes |
|----------|-----|---------|-------|
| ECB (European Central Bank) | `ecb` | No | Default. Historical rates, EUR base. |
| Frankfurter | `frankfurter` | No | Free, ECB data via REST API. |
| Open Exchange Rates | `open_exchange_rates` | Yes | 1000 req/month free, USD base. |
| Fixer.io | `fixer` | Yes | 100 req/month free, EUR base. |

Modules can register additional providers using `register_provider()`. The active provider is persisted in Settings and applied on startup.

#### Usage Example

```python
svc = self.core.currency_service

# Get a single rate
rate, actual_date = svc.get_rate('USD', 'EUR', '2026-03-17')

# Convert amount
eur_amount, rate, actual_date = svc.convert(1000, 'USD', 'EUR', '2026-03-17')

# Get multiple rates at once
rates = svc.get_rates(['USD', 'GBP', 'CZK'], base='EUR', date_str='2026-03-17')

# Register a custom provider (e.g. National Bank of Ukraine)
def nbu_rate(from_cur, to_cur, date_str):
    # fetch from NBU API...
    return rate, date_str

svc.register_provider('nbu', nbu_rate)
svc.set_active_provider('nbu')  # all get_rate() calls now use NBU first
svc.set_active_provider(None)   # revert to default ECB
```

---

## Existing Modules

### Expenses (`expenses`)

Track business expenses with file uploads, categories, contractor linking, and
a full VAT breakdown.

- Routes: `/expenses/`, `/expenses/create`, `/expenses/edit/<id>`, `/expenses/delete/<id>`, download/preview per expense
- Models: `Expense` (extends the core model), `ExpensesConfig` (category
  defaults, home-office share), `ExpenseNoticeDismissal` (dismissed deduction
  notices)
- VAT breakdown: `net_amount`, `vat_rate`, `vat_amount`, `deductible`,
  `deductible_pct`. The form auto-splits gross + rate into net + VAT; category
  defaults apply on selection without overwriting user input. Legacy rows keep
  `NULL` VAT fields ("unknown") and are surfaced with a "no VAT data" hint.
- AI parsing: "Parse receipt with AI" on the create form — one upload prefills
  the form (including VAT fields) and becomes the attached receipt (requires
  a module implementing `ai.parse_document`, the AI Parser). The parsed
  category's defaults apply as if it were chosen by hand (deductible %; the VAT
  rate only when the document gave no VAT data). When the document has Spanish
  VAT but does not show the owner's NIF (Settings → Business Information: VAT Number or NIE Number), or
  shows another tax ID (`buyer_tax_id`), a warning next to "Deductible (IVA
  soportado)" explains that its VAT is normally not deductible; nothing is
  changed automatically. The parsed supplier picks a contractor by VAT number
  first (normalized), then by name (case, accents, punctuation and legal forms
  such as S.L., S.A.U. or GmbH ignored; the same name, else the longest one
  where one name starts with the other). It is chosen only when exactly one
  matches, and a name match is skipped when both VAT numbers are known and
  differ. Otherwise a note next to the field names the supplier, which is also
  added to Notes on its own line
- **Capture page** `/expenses/capture` (G-8; "📷 Capture receipt" on the list,
  shortcut of the installed app): Take photo / Choose photo above the expense
  form. The photo goes through the AI parse above, so the form below is
  prefilled and the photo attached; without `ai.parse_document` it is only attached.
  Nothing is saved until "Create Expense". A photo shared from the phone's
  share menu arrives through the service worker (POST
  `/expenses/capture/share` → redirect → `postMessage`, held in memory only).
  Without an active service worker that POST only redirects back with a
  message (CSRF-exempt because it changes nothing; login required).
  Scripts are external files (`contaautonomo/static/js/pwa.js`, `capture.js`, `sw.js`) so
  they keep working under an enforced Content Security Policy (task C-5).
  Installing needs HTTPS (or `localhost`): Chrome on Android installs from the
  menu and gets the share target; Safari on iOS adds it with "Add to Home
  Screen" but does not support share targets.
- Nav: Expenses (with group support)
- Reports: expense data including the VAT split; receipt files can be attached
  to report ZIPs
- Settings: category VAT/deductibility defaults and the home-office share
  (Expenses tab)
- API: expenses CRUD including the VAT fields
- **Deduction checks** (`deduction_rules.py`, pure, `RULES_VERSION`): a rule
  table, each rule with its legal citation, checked on 2026-11-20:
  - *Home-office supplies* (category Utilities and supply names): deductible
    at 30 % of the share of the home used for the activity (LIRPF art.
    30.2.5ª b). The share is a setting; without it only claims above 30 % are
    flagged.
  - *Dietas* (category Meals, Dietas…): daily total against 26.67 / 53.34 EUR
    in Spain and 48.08 / 91.35 EUR abroad, without / with an overnight stay
    (LIRPF 30.2.5ª c, RIRPF 9.A.3.a). A non-EUR expense counts as abroad.
  - *Vehicle costs* (category Vehicle, Fuel…): above 50 % needs proof of
    exclusive use; below 50 % looks under-claimed (RIRPF 22.4, LIVA
    95.Tres.2ª).
  - *Reverse charge and supplier country* (any category): an expense marked
    reverse charge for another EU country whose supplier is outside the EU,
    the opposite, or either for a supplier in Spain (LIVA arts. 15, 69,
    84.Uno.2º). The supplier's region comes from its country or, without a
    recognised country, its VAT number prefix (`EU…` one-stop-shop numbers
    are outside the EU); unknown means no notice. The rule is Spanish Tax
    Forms' (`modules/tax_es_forms/supplier_region.py`); Expenses asks it
    through `vat.reverse_charge_check`, and without that function the notice
    is not shown. The Modelo 303 draft lists the same mismatches.

  Notices ("Breaks a rule", "Check", "Looks under-claimed") show as badges in
  the list and as notes on the edit form. They never change the expense. A
  notice can be dismissed for one expense (POST
  `/expenses/<id>/notices/<rule_id>/dismiss`); the dismissal is stored in
  `expense_notice_dismissal` (expense, rule, time), logged as
  `expense_notice_dismissed`, and deleted with the expense. New seed
  categories: Meals (10 % VAT) and Vehicle (21 % VAT, 50 % deductible).

### Tax Management (`tax_management`)

Spanish tax forms, Social Security payments, and the filing workflow.

- Routes: `/tax-forms/` (upload, download, delete, SS payment CRUD),
  `/tax-forms/obligations` (filing workflow), `/tax-forms/obligations/record`
- Models: `TaxForm` (now with `status`, `amount`, `filed_date`, `payment_date`),
  `SSPayment`
- Filing workflow: obligations view crosses the fiscal calendar dataset with
  recorded filings — each period shows pending / filed / paid / **overdue**,
  with an inline record action and a link to the evidence PDF. Uploading a
  form for the same period links automatically. Existing rows were backfilled
  to `filed`.
- Dashboard: SS data plus an overdue-unfiled-obligations note on the tax panel
- Reports: SS payments section and a Tax Filings history section
- Settings: `social_security_monthly` in General tab

### Documents (`documents`)

Document management system with categories, tags, multi-file attachments, and change history.

- Routes: `/documents/` (list), `/documents/create`, `/documents/edit/<id>`, `/documents/view/<id>`, `/documents/view/<id>/dublin-core.xml`, `/documents/delete/<id>`, `/documents/duplicate/<id>`, `/documents/bulk`, `/documents/download/<id>`, `/documents/preview/<id>`, `/documents/file/<id>/download`, `/documents/file/<id>/preview`, `/documents/file/<id>/delete`, `/documents/file/<id>/sign`, `/documents/file/<id>/replace`, `/documents/file-version/<id>/download`, `/documents/view/<id>/verify`, `/documents/view/<id>/declare`, `/documents/view/<id>/undeclare`, `/documents/retention`, `/documents/retention/<id>/keep`, `/documents/retention/<id>/dispose`, `/documents/categories/<id>/retention`, `/documents/categories`, `/documents/text/read-now`, `/documents/view/<id>/ai-suggest`, `/documents/view/<id>/ai-apply`, `/documents/view/<id>/ai-discard`, `/documents/view/<id>/ai-status`
- Models: `Document`, `DocumentCategory`, `DocumentFile`, `DocumentFileVersion`, `DocumentText` (with the FTS5 index `document_text_fts`), `DocumentAISuggestion`, `DocumentDisposal`, `DocumentConfig`, `DocumentHistory`
- Nav: All Documents, Categories, Retention (grouped under Documents dropdown)
- Features:
  - Multi-file attachments per document (PDF, JPG, PNG, DOC, XLSX)
  - Records and retention (ISO 15489, `retention.py`): `DocumentCategory.retention_years` (set by the owner; none by default). Declaring a record sets `Document.record_declared_at` and `retain_until` = 31 December of (document date's year, or the declaration's) + years, and takes missing file fingerprints. A record refuses edit, delete, bulk changes, file replace/delete and signing; notes stay allowed. Removing the status needs a reason (history `record_released`). The Retention page lists records past `retain_until` (keep N more years, or dispose: the document and its files are deleted) and those due within 12 months. `DocumentDisposal` logs every delete and disposal (identifier, name, category, record and retention date, reason, files with SHA-256) and is never cleared by the module. The daily job (`documents.expiry_messages`) and the dashboard also post one `info` message per record past its date (key `retention-due:<id>:<date>`)
  - Integrity and versions (`integrity.py`): `DocumentFile.sha256` is taken on upload; *Verify integrity* (`POST /documents/view/<id>/verify`) reads each file and version back, compares, records a missing fingerprint, and logs `integrity_checked`. *Replace* and signing store the new content under a new key and keep the earlier one as a `DocumentFileVersion` (`version`, `reason` replaced/signed, its own fingerprint), downloadable. `DocumentFile.pdfa` holds the PDF/A level the PDF declares in its XMP metadata (shown, not validated). A stored file is deleted only when no file or version still uses it (duplicates share files)
  - Document detail page with full info, files, and change history timeline
  - New fields: reference number, counterparty, status (Active/Pending/Archived/Expired)
  - AI suggestions for fields and tags (`ai_suggest.py`), off by default. Settings → Documents: allow sending, the provider (the AI Agent's choice or one named provider from `ai.list_providers`; when the chosen one is not set up nothing is sent, the module never switches), categories never sent, and the most characters sent per request (1,000–100,000, default 20,000). On the document page the owner ticks the PDFs whose read text may be sent and asks; the request goes through `ai.complete_text` (with `provider` when one is named) and holds only that text, cut to the limit, and the names of the categories and tags to choose from — not the files, their names, notes or other fields. The reply is checked field by field (name, category only if it exists, dates, amount, reference, counterparty, creator, language from the list, description, at most 6 tags) and kept as a `DocumentAISuggestion`; nothing changes until the owner ticks and applies fields (tags are added to the current ones). Records and excluded categories are never sent. Every request is in the activity log (`document_sent_to_ai`: identifier, number of files, characters, provider) and the document history (`ai_suggested`, `ai_suggestion_applied`). The request runs in a background thread: the page answers at once, shows *Asking <provider> since <time>* with a spinner, disables the button (one request per document at a time; a second press is refused), checks `GET /documents/view/<id>/ai-status` every 3 s and reloads when the answer is in; a failed or empty answer is shown on the card. A request still running after 15 minutes (the app restarted) is closed as failed
  - Text of PDFs for search (`text_index.py`): a scheduler job (`documents.read_text`) reads each stored PDF not read yet, existing files included, oldest first. Settings → Documents sets whether it runs, how often (1–1440 minutes, default 5) and how many PDFs per run (1–100, default 10), kept in `DocumentConfig` (`text_job_enabled`, `text_job_interval`, `text_job_batch`, `text_job_last_run`) so every worker process uses the same values: the scheduler ticks every minute and the job runs when the interval has passed since the last run, and stops after 10 minutes of reading. The tab also shows how many PDFs are waiting, searchable, scans and failed, and *Read now* (`POST /documents/text/read-now`) reads one batch at once, for at most a minute. The job reads through `pdf.extract_text` (the core's pypdf default, or a module that replaces it, such as OCR) and keeps the result in `DocumentText`, one row per storage key (duplicated documents share it): status, method, page count, pages without text, the text, attempts. A file that cannot be fetched (e.g. Google Drive unreachable) is tried up to 3 times; a scan (`no_text_layer`) is not retried. The text is indexed in an SQLite FTS5 table, `document_text_fts` (external content, accents folded), kept in step on every write; the list search (`q`) also finds documents whose files contain all the words typed (as prefixes) and shows a snippet with the matches. Without FTS5 the search falls back to a substring match on the text. A badge says how far a document's PDFs have been read — *Text read*, *Text pending* (not read yet, or a fetch to try again), *Partly read*, *Scan: needs OCR*, *Text not readable* — in the File column of the list and in the document details; the document page also shows each PDF's own status. Documents without a PDF get no badge. Deleting a stored file deletes its text; the backup leaves the index out and a restore drops it, so the module rebuilds it on the next start
  - Dublin Core metadata (ISO 15836, `dublin_core.py`): an identifier assigned once (`DOC-<year>-<nnnn>`, unique index; existing documents numbered on enable, oldest first), Creator, Language (ISO 639-1) and Rights. The fifteen elements map from the document's fields (title ← name, subject ← category and tags, contributor ← counterparty, type and format ← the files' media types, identifier ← identifier and reference number, coverage ← date/expiry); empty ones are left out. Exported as `oai_dc` XML from the document page and as `{element: [values]}` from `GET /api/v1/m/documents/documents/<id>/dublin-core`
  - Change history: automatic tracking of all field changes, file additions/removals
  - Categories with custom colors, auto-add on first use
  - Tags: comma-separated, clickable for quick filtering (in list and detail views)
  - Sortable columns: Date, Name, Category, Amount (asc/desc)
  - Pagination: 50 documents per page
  - Bulk actions: select multiple documents → delete, set category, or add tag
  - Duplicate: create a copy of any document with all metadata and file references
  - Expiry tracking: documents with expiry dates shown with color-coded warnings
  - Cross-module integration: "Sign PDF" button uses `pdf_signature` module when enabled
  - Expiry alerts as messages (message center, top-bar bell): a document that expires within 30 days gets a `warning` message, one that expired in the last 30 days a `danger` message, each with a link to the document. Posted through `messages.post` by a daily job (`documents.expiry_messages`, 07:30) and when the dashboard opens, with the key `expiry-soon:<id>:<date>` / `expired:<id>:<date>`, so each alert appears once, also after it was read or deleted; a new expiry date gives a new alert. No dashboard panel
  - Reports: contributes "Documents with Amounts" section to financial reports
  - Dropdown action menu per document (⋮) with view files, edit, duplicate, delete
  - Row coloring by category (toggleable in Categories page)

### Backup & Restore (`backup`)

Full encrypted backups including DB dump (all tables via SQLAlchemy inspector) and uploaded files. SQLite full-text indexes (virtual tables and their shadow tables, e.g. `document_text_fts`) are derived data: left out of the dump and dropped by a restore, so the owning module rebuilds them on the next start.

A restore replaces every table this installation has with the backup's rows (parents first) and brings back the list of enabled modules (`module_enabled`), keeping Backup itself on; the demo data has no such list and leaves the modules as they are. A module's tables are created, and the columns it adds to core tables (e.g. the Tax module's `status`, `amount`, `filed_date`, `payment_date` and `filed_boxes` on `tax_form`), when it loads at start-up, so on a new installation they may not exist at the restore yet. Their data is not dropped: the rows of missing tables, and the values of missing columns keyed by primary key, wait in `instance/restore_pending.json` (owner-only) and are written in the `on_modules_loaded` hook of the next start, once the restored modules have loaded. Data of modules still off keeps waiting; a new restore replaces the file.

- Routes: `/backup/`, create, download, restore, delete, upload-restore, load-demo
- Models: `BackupConfig` (also `auto_backup_enabled` and `daily_backup_retention_count`, columns of the core `Settings` before 2.0.0; copied once from there on upgrade)
- Features: AES-256-CBC encryption (none/app password/custom), custom backup directory, external storage upload, daily auto-backup via scheduler, configurable retention (`daily_backup_retention_count`)
- Settings: backup options in Security tab
- Scheduler: registers `backup.daily` job at 03:00
- All dynamic form buttons include CSRF tokens for security

### Reports (`reports`)

PDF financial reports collecting data dynamically from all enabled modules.

- Routes: `/reports/`, generate
- Nav: Reports
- Settings → Reports: the report template, one of the files in `report_templates/` (table `reports_config`; a column of the core `Settings` before 2.0.0, copied once on upgrade). A template that is not there is never loaded; the default is `official_template`
- Features:
  - User selects which sections to include via checkboxes
  - Income section always available from core; other sections from enabled modules
  - "Include attached files (ZIP archive)" option per section, with a selectable file checklist; files land in a per-section folder in the ZIP (`expenses/`, `documents/`)
  - Expense invoices/receipts (PDF or image) can be attached — **enabled by default**
  - The Documents section is **unselected by default** (its file attachment is also off by default)
  - Section defaults are declared by the module: `selected_default` (section checkbox, default `True`) and `attach_default` (attach checkbox, default `False`)
  - PDF signing checkboxes (when pdf_signature module enabled)
  - Collects data via `module_manager.get_report_sections()`
  - Known section types (`expenses`, `ss_payments`) have dedicated rendering; unknown sections render as generic tables
  - Income and expenses tables include **IVA %** and **IVA (EUR)** columns with totals. The invoice figures come from `vat.invoice_lines` (Spanish Tax Forms): issued invoices use the fiscal snapshot, legacy and draft invoices the derived value; without that function the income IVA cells show `–`. Reverse-charge rows (intra-EU B2B customers, expenses with `reverse_charge`) show `ISP`, and the note "Inversión del sujeto pasivo – Artículo 194 Directiva 2006/112/EC" is printed under the table
  - Modules provide section metadata: `id`, `title`, `description`, `query_fn`, optional `columns`, `total_field`, and for file attachments `has_files`, `files_fn`, `list_fn`

### External Storage (`external_storage`)

Configurable file storage backend. When enabled, replaces the default local storage with the selected provider.

- Supported backends: Local (default), AWS S3, Google Cloud Storage, Google Drive
- Settings: backend selection + provider-specific config (bucket/folder, auth method, credentials)
- Replaces `core.storage` via `set_storage_backend()`
- Auto-migrates DB schema when upgrading from S3-only version
- Google Cloud Storage auth: Application Default Credentials (ADC) or Service Account JSON key file
- Google Drive auth: Service Account JSON key file (share target folder with SA email) or ADC
- Google Drive uses file IDs as storage keys (opaque strings, not paths)

### Invoice Attachments (`invoice_attachments`)

Upload ready-made invoice PDFs instead of generating them.

- Routes: `/invoice-attachments/attach/<id>` (POST)
- Uses `core.invoice_service` for safe PDF attachment with hash tracking
- Injects "📎 Attach Invoice" button on invoice view page via `get_invoice_actions()` (hidden for PAID invoices)
- Injects PDF upload field on create page via `get_create_form_html()`
- Injects PDF upload field on edit page via `get_edit_form_html(invoice)` (shows "Replace PDF" if PDF exists)
- Processes uploads after save via `on_invoice_created()` / `on_invoice_updated()`
- Detailed activity logging: attach/replace/reject/fail events with file name, size, hash

### Invoice Comments (`invoice_comments`)

Internal comments/notes on invoices — not visible on the PDF.

- Routes: `/invoice-comments/add/<id>` (POST), `/invoice-comments/delete/<id>` (POST)
- Models: `InvoiceComment` (invoice_id, text, created_at)
- Features:
  - Comments panel on invoice view page via `get_invoice_view_panels()`
  - Add/delete comments with timestamps
  - Optional initial comment field on create/edit forms
  - Comments are internal only — never appear on invoice PDF
- Hooks: `on_invoice_created()`, `on_invoice_updated()` — saves initial comment from form

### PDF Signature (`pdf_signature`)

Visual and digital signing of invoice PDFs.

- Routes: `/pdf-signature/settings` (POST), `/pdf-signature/upload-file` (POST), `/pdf-signature/preview-signature` (GET), `/pdf-signature/sign/<id>` (POST)
- Models: `PDFSignatureConfig` (signature image path, PFX path, position, margins, enable flags), `PDFSignatureInvoice` (per-invoice signing state)
- Features:
  - Visual signature: image overlay on PDF with configurable position (6 positions), margins, and max width
  - Digital signature: X.509/PFX certificate signing via pyHanko
  - Signature checkboxes on invoice create/edit forms
  - Invoice view badge: verifies actual PDF file for embedded signatures (not just DB)
  - Works with pre-signed PDFs (DocuSign, Adobe Sign, etc.) — auto-detects and updates DB
  - Clickable badge links to signature details page (via pdf_verify module)
  - Badge shows signer email/name extracted from PDF certificate
  - Capabilities: exposes `pdf_sign` (visual, digital) for cross-module use
- Settings: dedicated "PDF Signature" tab with image upload, PFX upload, position controls
- Hooks: `on_invoice_created()`, `on_invoice_updated()` — stores signing intent, triggers signing
- Files stored in `pdf_signature_files/` via `core.storage`

### PDF Verify (`pdf_verify`)

Detect and display digital signature information in PDF files.

- Routes: `/pdf-verify/check` (POST — AJAX), `/pdf-verify/details` (GET — full page)
- No models (stateless — reads signatures directly from PDF files)
- Features:
  - Detects signatures in any PDF regardless of signing tool
  - Extracts signer name, email, issuer, signing time, algorithm, certificate chain
  - Parses PKCS#7/CMS signed data via asn1crypto
  - Finds leaf (end-entity) certificate — not root CA
  - Badge on document files: green pill "✅ Signed — email" or orange "Not signed"
  - Sequential AJAX requests to avoid SSL concurrency issues (Python 3.14 + GDrive)
  - Full signature details page with certificate chain display
- Capabilities:
  - `pdf_verify` — callable that returns signature list from PDF bytes
  - `file_badge` — renders badge placeholder for document files
  - `file_badge_script` — renders JS that loads badges via AJAX
- Used by: `pdf_signature` module (for invoice badge verification), `documents` module (for file badges)

### AI Agent (`ai_agent`)

The bridge between modules and AI vendors: holds the provider choice, API keys
and models, and answers text questions through registry functions. It has no
features of its own; modules that need AI (the Ledger Assistant) call
`ai.complete_text` / `ai.text_status` and never see a key or a vendor.

- Routes: `POST /ai-agent/models/<openai|anthropic|kiro_cli>/refresh` (loads
  the model list; JSON body `api_key` optional), `POST /ai-agent/check` (one
  short question to the saved provider)
- Models: `AIAgentConfig` (`ai_agent_config`: provider, encrypted API keys,
  a model per provider, `models_cache`)
- Functions: `ai.complete_text(system, user, max_tokens?, provider?)` (external),
  `ai.text_status(provider?)` — `{available, provider, reason}` — and
  `ai.list_providers()` — `{data: [{id, name, kind, model, available, reason, selected}]}`,
  for a module that lets the owner choose where its data goes. Without `provider` the one
  selected in Settings → AI Agent answers
- Providers: OpenAI and Anthropic (API key), Claude Code CLI and Kiro CLI
  (programs on the server, run without any tool in an empty temporary
  directory; off unless the server sets `AI_AGENT_ALLOW_CLI=1`;
  `AI_AGENT_CLAUDE_BIN`, `AI_AGENT_KIRO_BIN`, `AI_AGENT_CLI_TIMEOUT`). An unset
  `AI_AGENT_*` variable falls back to the AI Parser's `AI_PARSER_*` one
- On first enable, while it has no settings, it copies the AI Parser's
  provider, models and (still encrypted) keys from `ai_parser_config` by SQL;
  after that the two are configured separately
- Settings: dedicated "AI Agent" tab (provider, keys, models, Refresh list,
  Check connection); fields are prefixed `agent_`
- Details: `modules/ai_agent/README.md`

### AI Parser (`ai_parser`)

Parse invoice and expense-receipt data from PDFs and images using AI providers.
Text questions from other modules go to the AI Agent, not here.

- Routes: `/ai-parser/` (page), `POST /ai-parser/parse` (accepts
  `doc_type=invoice|expense`), `POST /ai-parser/models/<openai|anthropic>/refresh`
  (loads the model list; JSON body `api_key` optional, defaults to the stored key)
- Models: `AIParserConfig` (provider, API keys, models, `models_cache` — the
  last model list per provider as JSON)
- Supported providers: OpenAI, Anthropic (Claude), Google Document AI, and
  the CLI agents Claude Code CLI and Kiro CLI (`cli_agents.py`). The CLI
  agents run a CLI installed and logged in on the server, read-only, in a
  temporary directory holding only the upload; they are off unless the
  server sets `AI_PARSER_ALLOW_CLI=1`, and the Docker image includes neither
  CLI. Details and the exact commands: `modules/ai_parser/README.md`
- Models (`modules/ai_parser/catalog.py`): defaults `gpt-6.1-terra` and
  `claude-sonnet-5-5`; "Refresh list" in the settings tab asks the vendor's
  `GET /v1/models` which models the key can use. Before the first refresh the
  tab shows a short fallback list. Stored settings on a model listed in
  `RETIRED_MODELS` move to the default when the module loads
- Files: PDF, JPEG, PNG, GIF, WebP, detected from the file's bytes, not its
  name (`media.py`). PDFs go to Anthropic as a `document` block and to OpenAI
  as a `file` part; images as image parts. Any other type is rejected with
  422 before a provider is called
- Prompts (`prompts.py`, shared by the prompt-based providers): expense
  parsing extracts the VAT breakdown (`net_amount`, `vat_rate`, `vat_amount`),
  the supplier's `contractor_vat` and `contractor_country`, the buyer's
  `buyer_tax_id` (whom the document is issued to; null on most tickets), and
  `reverse_charge` (`eu` / `non_eu`, only when the document says so) alongside
  date, amount, contractor and a category from the expenses module's list;
  missing data is `null`, VAT is never guessed. A file that is not an invoice
  or receipt returns 422
- The expense create form embeds a parse button (see Expenses) — one upload
  prefills the form (including the reverse-charge select) and doubles as the
  attached receipt
- Settings: dedicated "AI Parser" tab with provider selection, API key, model config

### Invoice Designer (`invoice_designer`)

Visual UI for creating custom invoice PDF templates with configurable block positioning, colors, fonts, and labels.

- Routes: `/invoice-designer/` (list), `/invoice-designer/create`, `/invoice-designer/edit/<id>`, `/invoice-designer/delete/<id>`, `/invoice-designer/duplicate/<id>`, `/invoice-designer/preview/<id>`, `/invoice-designer/import` (POST), `/invoice-designer/export/<id>`
- Models: `InvoiceTemplate` (`invoice_template_config` table — name, config_json, logo_storage_key)
- Nav: Invoice Designer (grouped under Invoices dropdown)
- Features:
  - Grid-based layout: 5 zones (top, header, body, bottom, footer) × 3 columns (left, center, right)
  - Placeable blocks: logo, title, sender_info, recipient_info, invoice_meta, due_date, bank_details, notes, payment_terms
  - Each block assignable to any slot (e.g., `top-left`, `footer-right`, `hidden`)
  - **Blocks from modules**: enabled modules add blocks through `get_invoice_blocks()` (today the
    Verifactu tax QR); the designer reads them through the core function `invoice.list_blocks`. Each is *required* (cannot be hidden) or *suggested* (can be hidden), and
    the module lists the slots it may use and its suggested slot (★ in the form), plus options
    (e.g. QR size). The form offers only those slots; positions go to `block_positions`,
    options to `block_options`. A block never placed in a template, or placed where it is not
    allowed (old or imported JSON), goes to its suggested slot (`sanitize_module_blocks`, on
    save and when rendering). Saving keeps the entries of blocks whose module is disabled.
    The module renders the block, kept as one unit aligned in its column (left, centre or right,
    from the slot), so e.g. the QR label and the QR share the same axis; the designer preview passes `preview=True` so it can show
    sample content (the Verifactu QR shows only on issued invoices)
  - Fine-tune X/Y offsets per block in points
  - 6 layout presets (Standard, Classic Right, Modern Center, Minimal Left, Compact Header, Bottom Bank)
  - Configurable: accent/text/header/page background colors, font, title size, layout style
  - Toggle sections: logo, bank details, notes, payment terms, due date, VAT breakdown, accent line, separator lines
  - Lines per zone (`zone_lines`): vertical lines between a zone's columns (top, header, bottom, footer) and the line below a zone (top, header, subtotal, bottom) can each be turned off; the global *Vertical Lines* / *Horizontal Lines* switches still turn all lines of their kind on or off. A column with a background colour never gets a vertical line next to it
  - Customizable labels for all invoice text (Invoice #, Bill To, Subtotal, etc.)
  - JSON import/export for sharing templates
  - Edit as JSON toggle with live sync to visual editor
  - Preview generates PDF with real settings data (sender, bank, customer from DB)
  - Templates appear in Settings → Invoice PDF Template dropdown with `🎨` prefix
  - Each template entry carries a `render` callable; the core's `invoice.render_pdf` calls it for the new-invoice PDF, the download and the preview, and falls back to the default template when it returns None (template deleted)

### Tax Poland IT (`tax_poland`)

Polish tax rules for IT freelancers (JDG/B2B).

- Models: `TaxPolandConfig` (tax_mode, zus_monthly)
- Settings: Tax Poland section in General tab (tax mode radio, ZUS monthly input)
- Tax hooks:
  - `calculate_income_tax()`: flat 19% PIT or progressive 12%/32% with 30,000 PLN tax-free + health insurance (4.9% flat / 9% progressive)
  - `calculate_vat()`: Polish 23% VAT
  - `get_tax_obligations()`: ZUS annual contribution in dashboard
- `on_enable()`: sets default VAT rate to 23%
- Example of a country-specific tax module — see source for implementation patterns

### AI Communication API (`api`)

REST/JSON API under `/api/v1` so AI agents and external tools can read and write
app data. Full reference: [`modules/api/README.md`](../modules/api/README.md).

- Routes: `/api/v1/` (index), `/api/v1/openapi.json` (manifest), `/api/v1/health`,
  `/api/v1/invoices` (GET list, POST create), `/api/v1/invoices/<id>`
  (GET/PATCH/DELETE), `/api/v1/invoices/<id>/pdf`, `/api/v1/customers`,
  `/api/v1/expenses` (when `expenses` enabled), `/api/v1/dashboard/summary`,
  `/api/v1/rates`, `/api/v1/m/<module_id>/<path>` (module-contributed)
- Auth: static token in the `X-API-Token` header, stored in `settings.api_token`,
  compared with `hmac.compare_digest`. Blueprint is CSRF-exempt (token replaces CSRF).
- Safety: all invoice writes go through `core.invoice_service`, so PAID invoices
  stay read-only (`409 conflict`); amounts are computed server-side via
  `core.currency_service` (never trusted from the client).
- Rate limits: reads 60/min, writes 20/min, heavy (PDF) 10/min — via the existing
  Flask-Limiter instance.
- New hook: `BaseModule.get_api_routes()` lets any module contribute endpoints.
- Settings: API tab (view / rotate token).
- `on_enable()`: adds the idempotent `settings.api_token` column and mints a token.
- Read filters (all optional): `GET /invoices?date_from=&date_to=&client=`
  (invoices also carry `customer_id`), `GET /expenses?date_from=&date_to=&category=`.

### Ledger Assistant (`ledger_assistant`)

Opt-in, read-only questions over the books (`/assistant/`). It names no
module: it reads with the registry functions offered to the assistant and
asks with `ai.complete_text`, provided by the AI Agent ([Functions](#functions)). Depends on
`ledger.list_invoices` (the core).

- The text function plans read-only calls from the question alone; the
  module runs only catalogue calls — the functions whose declaration allows
  the assistant and that the core or an enabled module provides — with every non-`SELECT` statement
  refused and the session rolled back afterwards
- Only each declaration's `assistant_fields` of the returned records go to the
  provider (no e-mails, VAT numbers, addresses, notes, files); the settings
  panel (Assistant tab) says so. The module never sees an API key
- Each answer lists the records it used, with a deterministic total, and says
  "not tax advice"; without a usable text function the page explains what is
  missing
- No tables, no activity-log entries; rate limit 10 questions/minute.
  Details: `modules/ledger_assistant/README.md`

### Calendar (`calendar`)

The dates of every enabled module on one page and as an `.ics` file. Owns no
dates: modules offer them with a `calendar_events` capability (`id`, `name`,
`action(date_from, date_to)` → events; contract in `modules/calendar/events.py`
and `modules/calendar/README.md`).

- Routes: `/calendar/` (month view and agenda, `?month=YYYY-MM`, `?source=`),
  `/calendar/export.ics?date_from=&date_to=&source=` (default a month back to a
  year ahead, at most three years; activity log `calendar_exported`)
- Events: `id`, `title` (no amounts or names of people), `start` (a date, or a
  datetime with `tz`), `end`, `kind`, `level`, `url` (an app path only),
  `details`; `clean_event` drops what does not fit
- Time zones: Settings → Calendar, the owner's zone (default `Europe/Madrid`)
  and up to five more (`calendar_config` key `zones`); a timed event shows in
  each, and the page has a clock per zone. In the `.ics`, timed events are UTC.
  Each customer may have a time zone (core `customer.timezone`, from
  `ledger.list_customers`): a clock per customer zone whose time differs from
  the owner's (at most 8, can be switched off), and an event with
  `customer_id` and a naive time without `tz` is read in that customer's zone
  and shows their local time
- Function: `calendar.events_between(date_from, date_to)`
- Subscription link: `POST /calendar/feed/new` shows a link with a random token
  once (only its SHA-256 is stored, `calendar_config` key `feed`); `GET
  /calendar/feed/<token>.ics` is read **without login** (token compared in
  constant time, plain 404 otherwise, 30 requests a minute, `Cache-Control:
  private`), titles and dates only unless the owner included the details;
  `POST /calendar/feed/off`. Activity log `calendar_feed_created`,
  `calendar_feed_revoked` (category `auth`)
- Sources: Fiscal Calendar (`es.tax_deadlines`: last filing days, VAT advance debits), the
  Calendar itself (`invoices.due`: unpaid issued invoices by due date), Recurring Invoices
  (`recurring.drafts`), Documents (`documents.dates`: expiry, retention end), RETA Advisor
  (`es.reta_payments`: the quota debit on the last weekday of the month, with a quota set)

### Fiscal Calendar (`fiscal_calendar`)

Spanish AEAT filing deadlines as local, versioned data — no external API.

- Data: `calendar_data.py` generates deadline windows for any year for Modelos
  303/130/349/111 (quarterly; Q4 files in January of the following year, 111 by
  the 20th) and 390/100 (annual); weekend deadlines move to Monday; `WINDOW_OVERRIDES` for
  other AEAT changes. Years outside `VERIFIED_YEARS` are marked *(verify)*.
  Yearly checklist: `CONTRIBUTING.md` → *Annual Tax Data Update*.
- Routes: `/fiscal-calendar/` (year view)
- Messages (message center, through `messages.post`; no dashboard panel):
  each filing window of the selected forms that opens within 60 days
  (`LOOKAHEAD_DAYS`) or is open gets one `info` message with both dates and a
  link to the year view (key `window:<form>:<year>:<quarter|annual>`).
  Reminders at T-14/T-7/T-1 before a window closes are messages too, at level
  `info`/`warning`/`danger` (key `reminder:<form>:<year>:<quarter|annual>:<days>`).
  An annual entry's key uses its period (`annual`, or `advance1`..`advance3`).
- Calendar: a `calendar_events` capability (`es.tax_deadlines`, "Tax
  deadlines") gives the Calendar module the last filing day of each selected
  form and the VAT advance debits of a yearly-VAT year
- Filing plans: the `filing_plan` capability of another module changes a
  year's deadlines (`calendar_data.apply_plan`). Spanish Tax Forms replaces
  the quarterly 303 with the yearly VAT return's three advance debits and
  its return in the years the owner files VAT yearly.
  Each key is posted once, so a read or deleted message does not come back.
  Without the function (core older than the message center) nothing is posted
- Settings: "which forms do I file" checkboxes (defaults inferred from
  `TaxForm` history)
- Scheduler: daily job at 08:00 posts the window messages and the
  T-14/T-7/T-1 reminders; reminders are idempotent across restarts, also
  go through the `notify` capability (e.g. email when `invoice_email` is
  enabled) and always write the activity log. Opening the dashboard posts new
  window messages too

### Modelo 303/130/349/390 Drafts (`tax_es_forms`)

Box-level quarterly drafts of Modelo 303 (IVA) and Modelo 130 (IRPF pago
fraccionado), computed from data already in the app. Estimate only — every page
carries a non-dismissible "not tax advice" banner.
Invoice amounts are added in cents (`invoice_amounts.to_cents`, half up), each
invoice rounded first, as the books do; the IRPF Estimator does the same.
Box, casilla and threshold tables are keyed by year (`yearly.resolve`). A
year without its own table uses the latest earlier one and the page warns,
until the owner confirms the table for that year in Tax Data (or enters a new
347 threshold). The tables are declared to Tax Data as `year_table`
capabilities (`table_checks.py`: what each holds, the steps, the official
links, and an automatic comparison of the 303 / 130 / 390 box numbers with the
AEAT record layouts in `aeat_layouts/`). Yearly checklist: `CONTRIBUTING.md`
→ *Annual Tax Data Update*.

- **Yearly VAT return** (from 2027, Real Decreto-ley 43/2026; `vat_yearly.py`,
  pure): the owner opts in in Settings → Tax Forms (table
  `tax_es_forms_config`, key `vat_yearly`: `from`, `until`, each year's
  advance as the AEAT shows it). `/tax-forms-draft/vat-yearly/<year>`: the
  four quarterly drafts added up (boxes 27, 45, 46), the three advances (a
  quarter of the previous year's yearly result, or in the first year of the
  sum of its four 303 results — filed box 71, else the draft) and what is
  left. No box numbers or AEAT file until the form is published. Function
  `vat.yearly_return`; `filing_plan` capability for the Fiscal Calendar;
  Tax Provision uses it for the IVA part.
- Routes: `/tax-forms-draft/` (index), `/tax-forms-draft/303/<year>/<q>`,
  `/tax-forms-draft/130/<year>/<q>` — copy-to-clipboard per box, print/PDF;
  `/tax-forms-draft/390/<year>` — Modelo 390 annual summary, each casilla the
  sum of the four quarterly 303 drafts (casillas per the AEAT 2025
  instructions; out-of-scope items listed on the page);
  `/tax-forms-draft/347/<year>` — Modelo 347 check: customers (key B) and
  suppliers (key A) above 3,005.06 EUR IVA included, quarterly split,
  exclusions with their rule (349 operations, IRPF retention, insurance,
  Social Security, expenses without a supplier)
- **AEAT import files** (`aeat_files.py`, pure): every draft page has
  "⬇ AEAT file (not validated)" —
  `/tax-forms-draft/<303|130|349>/<year>/<q>/aeat-file` and
  `/tax-forms-draft/<390|347>/<year>/aeat-file` (ISO-8859-1 text). 303, 130
  and 390 follow the official page layouts kept as data in
  `aeat_layouts/*.json` (DR303e26v101, DR130e15v12, dr390e2026) for the Sede
  form's *Importar*; 349 and 347 are the 500-character records of
  *Presentación mediante fichero*. No file has passed the AEAT validation
  from the app (it needs the taxpayer's certificate); supported models, what
  to complete in the form and what is out of scope are in
  `modules/tax_es_forms/AEAT_FILES.md`
- Engine (`calculator.py`, pure functions): IVA repercutido prefers the frozen
  fiscal snapshot on issued invoices; IVA soportado uses the expense VAT
  breakdown (`vat_amount` × `deductible_pct`); Modelo 130 is cumulative
  year-to-date with prior-quarter payments estimated
- Box mapping lives in `boxes.py`, versioned (`BOX_TABLE_VERSION`) — verify
  against the current official AEAT models before each fiscal year
- Integrations: dashboard tax panel (display-only) and REST endpoints
  (`/api/v1/m/tax_es_forms/draft/303|130|349/<year>/<q>`,
  `/api/v1/m/tax_es_forms/draft/347/<year>`)

### RETA Advisor (`reta_advisor`)

Projects the RETA contribution bracket from real income/expenses and forecasts
the year-end regularization. Estimate only.

- Routes: `/reta-advisor/` (bracket ladder, projection cards, settings)
- Engine (`engine.py`, pure): YTD income − expenses (net where known) − generic
  deduction (7%/3%), linear annualization, 15-bracket lookup, regularization
  delta vs. actual `SSPayment` totals or the configured quota
- Minimum contribution bases and contribution rate in `brackets.py`, keyed by
  year and versioned; a bracket's monthly quota is base × rate. The
  `year_table` `es.reta` lets the owner confirm them for a new year in Tax Data
  or enter the new rate, bracket limits and quotas; the projection uses them
  for that year
- Tax panel contribution is display-only (`tax_total = 0`) — `tax_management`
  keeps owning the Social Security amount, so nothing is double-counted
- Not modeled: tarifa plana, pluriactividad

### Tax Data (`tax_data`)

The owner checks the yearly tax tables of the other modules in the app and
confirms them for a new year, or enters the new values. On by default.

- Route: `/tax-data/?year=<year>` (Taxes → Tax Data): every `year_table` the
  enabled modules declare, with its state for the year (*table in the app*,
  *uses the <year> table — not confirmed*, *confirmed <date>*), how to check
  it, the automatic check, and a form: *Confirm unchanged* for tables without
  editable values, the values (money, percent; a grid for rows) and *Save*
  otherwise. `POST /tax-data/<table>/<year>` confirms or saves;
  `…/<year>/undo` removes the confirmation.
- Table `tax_data_entry` (`table_id`, `year`, `values_json`, `confirmed_on`):
  one row per confirmed table and year; `values_json` holds only the values
  that differ from the table the app has.
- Functions `taxdata.year_values` and `taxdata.year_notice` (below). Spanish
  Tax Forms and the RETA Advisor call them; without this module their pages
  keep the short warning *"Figures use the <year> table — verify"*.
- A `year_table` capability (contract in `modules/tax_data/index.py`):
  `id`, `name`, `holds`, `steps`, `links`, `after_check`, `action(year)` →
  `{table_year, built_in, fields, auto}`, optional `validate(year, values)`.
  Declared today: `es.boxes_303_130`, `es.casillas_390`, `es.threshold_347`
  (`tax_es_forms`), `es.reta` (`reta_advisor`), `es.irpf_figures`
  (`tax_es_irpf`).
- Not covered yet: the IRPF scales, mínimos and regional deductions
  (`tax_es_irpf/params/`), the filing calendar and the AEAT record layouts.

### IRPF Estimator (`tax_es_irpf`)

Modelo 130 (quarterly) and Modelo 100 (annual) estimates for estimación
directa simplificada, from year-keyed parameters (`params/es_irpf_<year>.json`).
Estimate only.

- **Yearly figures in Tax Data.** The `year_table` `es.irpf_figures` holds the
  gastos de difícil justificación percentage and annual cap and the Modelo
  130 rate. The owner confirms them for a year in Taxes → Tax Data or enters
  new values; the estimates use them for that year (`yearly.py`). A year
  without its own params file uses the latest earlier one, and the overview
  and Modelo 130 pages warn until it is confirmed. 2026: 10 % and 3,000 EUR
  (Real Decreto-ley 43/2026), counted from the fourth-quarter Modelo 130 on;
  the first three quarters keep 5 % and 2,000 EUR
  (`eds.modelo130_earlier_quarters` in the params file).
- **Modelo 130 from 2027** (Real Decreto-ley 43/2026; `engine.modelo130_plan`,
  rules in the params with the year they start). The reference year is two
  years before (the last renta closed before the first 130 window). 19 %
  instead of 20 % when its net turnover was below 250,000 EUR; no Modelo
  130 (`mode` `exempt`, box 07 = 0) when it was below 85,000 EUR and all of
  that year's payments were refunded; or the owner's option for payments the
  AEAT calculates and debits (`mode` `aeat`, box 07 = the amount the AEAT
  shows, if entered). The turnover comes from the invoices of the reference
  year (raised to the year when the activity started in it; 0 when it
  started later) unless the owner enters it. Settings → IRPF (España) holds
  the answers for one tax year (`irpfes_profile.m130_*`); the rates and
  limits are in Tax Data. Not modelled: the option for the average tax rate
  instead of 19 % (LIRPF art. 101.11.a), the 70 % retention exemption of
  professionals (RIRPF art. 109.2), and the fiscal calendar does not drop
  the 130 by itself (Settings → Fiscal Calendar does).

- Routes: `/irpf-es/` (overview), `/irpf-es/modelo130/<year>/<q>`,
  `/irpf-es/modelo100/<year>` (individual vs. joint), `/irpf-es/simulator`
- **What-if simulator** (`simulator.py`, pure; `/irpf-es/simulator`, GET only):
  starts from the year's real figures and lets the user change income,
  deductible expenses (RETA excluded), comunidad autónoma and the RETA monthly
  base. It shows real, scenario and difference for the IRPF of the year
  (cuota líquida), the Modelo 100 result, the Modelo 130 still to pay this
  year, the RETA regularización (from `reta_advisor.projection`, with the
  changes) and net income. With no changes it gives exactly the real
  figures. Nothing is saved: the page reads the profile without creating it
  and writes no row (tested). A RETA base change applies to the months left
  in the year; quota = base × the year's contribution rate
  (`reta_advisor/brackets.py`, `CONTRIBUTION_RATES`: 31.50 % in 2026, 31.60 %
  in 2027).
  Comunidades without a scale in the params use the state supletoria scale,
  with the engine's note. Not modelled: tarifa plana, pluriactividad.

### Tax Provision (`tax_provision`)

Dashboard panel with the tax owed so far: one total and its parts, each read
from the module that calculates it — IVA of the open quarter
(`tax_es_forms.draft_303`, box 71), Modelo 130 of the open quarter
(`tax_es_irpf.modelo130_boxes`, box 07), the renta result for the year to
date (`tax_es_irpf.modelo100_result`, cuota diferencial, which already
credits the year's 130 payments) and the RETA regularización
(`reta_advisor.projection`). No tax rules of its own.

- Pure sum and sign labels in `provision.py`; negative parts (refunds, VAT
  credits) reduce the total
- A part whose module is disabled or fails is left out and named as missing
- Each part links to its page and shows its next filing date from
  `fiscal_calendar.deadline_for`
- No tables, settings, routes or dependencies; "estimate, not tax advice" on
  the panel. Details: `modules/tax_provision/README.md`

### Recurring Invoices (`recurring_invoices`)

Invoice templates with a monthly/quarterly cadence that generate **drafts** on
schedule. Drafts are never auto-issued — issuing stays a deliberate user action.

- Models: `RecurringInvoice` (items as JSON, cadence, `next_run_date`, active),
  `RecurringGeneration` (log of generated drafts)
- Routes: `/recurring-invoices/` (list, create, edit, pause/resume, delete),
  plus a "Make recurring" action on every invoice view (creates the template
  paused for review)
- Scheduler: daily job at 06:00; idempotent (persisted `next_run_date`);
  catch-up capped at 12 periods; generated drafts fire `on_invoice_created`
- Dashboard panel: count of generated drafts awaiting review
- API: `/api/v1/m/recurring_invoices/templates`

### Invoice Email (`invoice_email`)

Send invoice PDFs by SMTP and optionally remind about overdue payments.

- Models: `InvoiceEmailConfig` (SMTP settings as JSON), `EmailLog` (send history)
- Settings tab "Email": host/port/security (STARTTLS/SSL/none), credentials,
  from-address, reminders toggle. Credentials are stored in the local database
  (same posture as the AI provider API keys).
- Invoice view panel: send form with placeholders (`{invoice_number}`,
  `{client_name}`, `{amount}`, `{due_date}`), PDF attached when available,
  per-invoice send history with failure details
- Scheduler: opt-in overdue reminders at due +3 and +10 days, idempotent via
  the send log; skips paid/cancelled/draft invoices
- Declares the `notify` capability (`method='email'`) — other modules
  (e.g. `fiscal_calendar`) send email notifications without any coupling

### Verifactu (`verifactu`)

Tamper-evident, hash-chained billing records for issued and annulled invoices
(RD 1007/2023 compliance assist).

```mermaid
sequenceDiagram
    participant Core as contaautonomo/app.py (lifecycle)
    participant VF as verifactu
    participant DB as verifactu_record (append-only)

    Core->>VF: on_invoice_issued(invoice)  [inside the transaction]
    VF->>DB: build payload → hash(prev_hash + payload) → sign → append
    Note over Core,DB: record failure ⇒ the issue is rolled back
```

- Model: `VerifactuRecord` — append-only; `record_hash = SHA-256(prev_hash +
  canonical payload)`, HMAC-SHA256 signature. No update/delete path exists.
- Hooks: `on_invoice_issued` → *alta*, `on_invoice_annulled` → *anulación*;
  rectificative linkage is embedded in the alta payload. Hooks are
  issue-blocking by design.
- Model: `VerifactuEvent` (`verifactu_event`) — the event log of a NO VERI\*FACTU
  system (Orden HAC/1177/2024 art. 9): events 01–10, chained by the AEAT event hash
  (`events.py`), `prev_huella` unique; `VerifactuConfig` (`verifactu_config`): the
  system's identity from Settings → Verifactu. Recorded at start-up (01/02), by the
  daily check at 03:30 and **Check both chains now** (03–06), on a backup restore
  (07, an activity listener on `backup_restored`), on each export (08, 09), every six
  hours and at shutdown (10). Details: `modules/verifactu/README.md` → *Event log*
- Routes: `/verifactu/` (both chains checked on every view, loud alarm on an
  anomaly, the latest events), `POST /verifactu/check`,
  `/verifactu/export?date_from=&date_to=` (NDJSON of the billing records of a period),
  `/verifactu/events/export?date_from=&date_to=` (ZIP, one XML file per event),
  `/verifactu/qr/<invoice_id>.svg` (AEAT-style QR, rendered with ReportLab)
- Invoice view panel: QR + record trail for issued/annulled invoices
- **Status**: record format, QR payload and signature are a versioned draft
  (`CHAIN_SPEC_VERSION`) pending verification against the official AEAT
  technical annexes. VERI*FACTU real-time submission is scaffolded and gated
  on AEAT test-environment access. See `modules/verifactu/README.md`.
- **Obligation dates** (`obligations.py`, shown on `/verifactu/`): 6 October
  2028 for every obligated taxpayer (Real Decreto-ley 43/2026,
  BOE-A-2026-24701: the end of the 24-month period of RD 238/2026 for
  autónomos). The earlier 1 January 2027 and 1 July 2027 dates (Real
  Decreto-ley 15/2025) are listed as *superseded*. B2B e-invoicing: 6 October
  2027 / 6 October 2028 (RD 238/2026, Orden HAC/1028/2026).

### Bank Import (`bank_import`)

Import bank statements and reconcile movements against invoices and expenses.

- Models: `ImportBatch`, `BankMovement` (unique dedup hash), `BankImportConfig`
  (saved CSV column-mapping profiles)
- Parsers (`parsers.py`, pure): Norma 43 / AEB43 (fixed-width, latin-1) and
  generic CSV with a per-bank column mapping (date/amount/description columns,
  date format, decimal-comma amounts). Bad lines are reported per batch; good
  lines still import.
- Matching (`matching.py`, pure): ranked suggestions — amount + invoice number
  in the description scores highest, then amount + close date. Debit movements
  get expense suggestions (amount, date window, contractor name, expense
  invoice number). Nothing is auto-matched; the user confirms.
- Confirming a match marks the invoice paid through the **normal core
  transition** (`_mark_invoice_paid`), so lifecycle semantics and logging hold.
- Routes: `/bank-import/` (upload, unmatched list with suggestions, batch
  history), confirm/ignore/link-expense actions, batch undo (blocked once any
  movement in the batch is matched)
- Dashboard panel: unmatched movement count; API: `/api/v1/m/bank_import/movements`

### E-Invoice / Facturae (`einvoice`)

Facturae 3.2.2 XML export for issued invoices (Phase 1 of RD 238/2026 support).

- Generator (`facturae.py`, pure): FileHeader/Parties (AddressInSpain vs.
  OverseasAddress, ISO 3166-1 alpha-3 country codes), InvoiceHeader with the
  rectificative `Corrective` block, TaxesOutputs from the frozen fiscal
  snapshot, per-line VAT rates
- Readiness check: per-invoice checklist of missing party data (seller NIF and
  address in Settings, customer VAT and address); shown as an invoice view
  panel until the invoice is export-ready
- Routes: "Facturae XML" action on issued invoices →
  `/einvoice/facturae/<id>.xml`; API: `/api/v1/m/einvoice/facturae/<id>`
- **Known gap**: output is **unsigned** — legally valid Facturae requires an
  XAdES signature and no XAdES library is currently in the dependency set.
  The follow-up plan and Phase 2 design notes (exchange, status messages) are
  in `modules/einvoice/README.md`.

---

## Creating a Module

### Minimal Example

```
modules/my_module/
├── __init__.py
├── index.py
└── templates/
    └── my_page.html
```

```python
# modules/my_module/index.py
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
    def settings_tab(self):
        return 'general'  # or 'security'

    def register_models(self, db):
        self._db = db
        class MyRecord(db.Model):
            __tablename__ = 'mymod_record'
            __table_args__ = {'extend_existing': True}
            id = db.Column(db.Integer, primary_key=True)
            name = db.Column(db.String(200))
        self.MyRecord = MyRecord
        return {'MyRecord': MyRecord}

    def register_routes(self, app):
        bp = Blueprint('my_module', __name__,
                       template_folder='templates',
                       url_prefix='/my-module')
        module = self

        @bp.route('/')
        @self.core.login_required
        def index():
            items = module.MyRecord.query.all()
            return render_template('my_page.html', items=items)

        app.register_blueprint(bp)
```

### BaseModule Properties

| Property | Required | Default | Description |
|----------|----------|---------|-------------|
| `module_id` | Yes | — | Unique identifier matching directory name |
| `name` | Yes | — | Human-readable name |
| `description` | No | `''` | Shown in Modules settings |
| `version` | No | `'1.0.0'` | Semantic version |
| `nav_items` | No | `[]` | Sidebar entries (supports `group` key for placement in a collapsible group) |
| `settings_tab` | No | `'general'` | Which settings tab to place module settings in |

### Navigation Grouping

Navigation is a left sidebar (`contaautonomo/templates/base.html`). Module nav items support a
`group` key to place them inside an existing or a new collapsible group:

```python
@property
def nav_items(self):
    return [
        {'label': 'My Tool', 'endpoint': 'my_mod.index', 'icon': '🔧', 'group': 'Invoices'}
    ]
```

Core groups: `Invoices`, `System`. Any other group name creates a new group, shown with
the first item's `icon`. Items without `group` appear as top-level links with their `icon`;
items inside a group are listed by label only. The full menu is built by
`ModuleManager.get_full_nav()`. Settings, the dark-mode switch and Logout sit at the
bottom of the sidebar, not in the list. The current page is highlighted (exact endpoint
first, else the first entry of the same blueprint), and its group opens.

An optional `order` key (lower first) sorts items within their group or among the
top-level links; items without it keep load order after the ordered ones, and groups keep
the order in which they first appear. Bundled modules use these groups:

| Group | Items (`order`) |
|---|---|
| Invoices | All Invoices, Create Invoice (core); Invoice Designer, Recurring, Verifactu |
| Taxes | Tax Forms (10), Obligations (20), Tax Drafts (30), IRPF Estimator (40), RETA Advisor (50), Fiscal Calendar (60) |
| System | Messages, Logs, Scheduled Tasks (core); Bank Import |

**The Settings page has its own sidebar.** There the main menu is replaced by the settings
sections (General, Business, Customers, Contractors, Bank Accounts, Defaults, Modules,
Security), then every module tab from `settings_tab` (a dict `{'id', 'label'}`) under
*Module settings*, with a *Main menu* link back. The Settings item in the sidebar footer
becomes **Save settings**: it submits the form of the section on screen (Ctrl+S / ⌘S does
the same), so a module tab saves through it without a button of its own; sections that
save item by item (Customers, Banks, Modules, …) disable it. A section with edits not yet
saved is marked *unsaved*, and saving another section first asks before those edits are
lost. After a save the page returns to the saved section (`#<tab>`, or `#mod_<tab>` for a
module tab). On phones and tablets the page keeps its tab row and each form's own Save
button, because the sidebar is a drawer there.

A core template replaces the sidebar the same way: `base.html` has the blocks
`sidebar_nav` (the navigation) and `sidebar_primary_action` (the first footer item).

### Top Bar Widgets

The top bar above every page is reserved for module widgets such as a search box or a
notifications bell. A module returns them from `get_header_widgets()`:

```python
def get_header_widgets(self):
    return [{
        'id': 'notifications',
        'template': 'notify_header_widget.html',   # module-prefixed, in the blueprint's templates/
        'data': {'unread': 3},                     # available to the template as `data`
        'order': 10,                               # lower first
        'position': 'end',                         # 'end' = right (default), 'start' = left
    }]
```

It is called on every page render, so keep it cheap. Templates are rendered with
auto-escaping. A module that raises is logged and skipped; the page still renders.
With no widget the bar is hidden on wide screens; on phones and tablets it always shows
the menu button that opens the sidebar. For a signed-in owner the bar always holds the
core message bell (right), after the modules' right-hand widgets.

### Message Center

The core shows short messages to the owner: a 🔔 bell in the top bar with the number
of unread messages and, when opened, the unread messages (newest first, at most 10)
each with **Mark as read**; and a **Messages** page (System → Messages, `/messages`) with the
whole history, where a message can be marked as read, marked as unread (it shows in
the bell again) or deleted. A module posts through the registry, never by importing
the core:

```python
self.core.functions.call(
    'messages.post', source=self.module_id, level='warning',
    key=f'expiry-soon:{doc.id}:{doc.expiry_date}',
    text=f'📄 "{doc.name}" expires on {doc.expiry_date:%d/%m/%Y} — [open it](/documents/view/{doc.id})')
# -> {'id': 12, 'created': True}
```

| Field | Rule |
|---|---|
| `source` | The module id (lower case, digits, `_`) |
| `text` | Up to 1,000 characters, plain text and emoji. `[label](url)` makes a link: an app path (`/documents/view/12`) or an `http(s)://` URL (opens in a new tab). Nothing else is HTML |
| `level` | `info` (default), `warning`, `danger` — the colour of the message's edge |
| `image` | Optional picture, at most 64×64 (`message_center.IMAGE_MAX_PX`): a `data:image/png\|jpeg\|gif\|webp;base64,` URI of at most 16 KB, checked with Pillow, or a path in the app. External images are refused |
| `key` | Optional deduplication key: one `source` + `key` is posted once, so a message that was read or deleted does not come back. Without a key every call posts a new message |

Each message has its own id. Deleting hides a message and keeps its row, so its key
stays used. Every change writes an activity-log entry in category `messages` —
`message_posted`, `message_read`, `message_unread`, `message_deleted` — with the
message id; System → Logs links the entry to the message on the Messages page
(`/messages#message-<id>`). Rules and rendering: `contaautonomo/core/message_center.py`; routes
`/messages`, `POST /messages/<id>/read|unread|delete`, `POST /messages/read-all` (the
bell's script posts with `Accept: application/json` and updates the count in place).

### BaseModule Methods

| Method | Description |
|--------|-------------|
| `register_models(db)` | Define DB models, return `{'Name': Class}` |
| `register_routes(app)` | Register Flask Blueprint |
| `get_api_routes()` | Contribute REST endpoints to the `/api/v1` API (served by the `api` module) |
| `on_enable()` | Called on load — migrations, scheduler registration |
| `on_disable()` | Called on disable |
| `get_settings_html(settings)` | Return HTML for settings tab |
| `save_settings(settings, form)` | Handle settings form POST |
| `get_dashboard_panels()` | Dashboard widget data |
| `get_header_widgets()` | Widgets for the top bar above every page (search, notifications); see *Top Bar Widgets* |
| `get_report_sections()` | Report section generators |
| `get_invoice_actions(invoice)` | HTML snippets for invoice view actions bar |
| `get_invoice_view_panels(invoice)` | HTML panels rendered below invoice view (e.g. comments) |
| `get_create_form_html()` | HTML to inject into invoice create form |
| `get_edit_form_html(invoice)` | HTML to inject into invoice edit form |
| `on_invoice_created(invoice, request)` | Called after new invoice is committed |
| `on_invoice_updated(invoice, request)` | Called after existing invoice is committed |
| `on_invoice_issued(invoice, request)` | Called when a draft becomes issued, **before commit**. Raising aborts the transition (compliance veto). |
| `on_invoice_rectified(new_invoice, original, request)` | Called when a rectificative draft is created, before commit. Raising aborts. |
| `on_invoice_annulled(invoice, request)` | Called when an issued invoice is annulled, before commit. Raising aborts. |
| `on_invoice_deleted(invoice)` | Called when a draft invoice is deleted, before commit. Delete the module's rows that reference the invoice; raising aborts. |
| `get_invoice_templates()` | Invoice PDF templates provided by this module: `id`, `name` and a template file `path` or a `render(invoice, customer, settings)` callable returning PDF bytes (None: template gone, default used). The core lists them through `invoice.list_pdf_templates` and builds with them in `invoice.render_pdf`; only a listed id is used |
| `get_invoice_blocks()` | Blocks for invoice designer layouts (id, label, help, required, slots, default_slot, options, render). The core collects them from every module and gives them out through `invoice.list_blocks` |
| `get_tax_obligations(context)` | Tax panel contributions |
| `calculate_income_tax(context)` | The dashboard's income tax (first non-None wins). The core has no scale of its own: without a module, the dashboard shows no income tax and says no income tax module is enabled |
| `calculate_vat(context)` | Override VAT collection calculation (first non-None wins) |
| `get_auth_providers()` | Return `AuthProvider` instances for pluggable auth |
| `get_capabilities()` | Declare capabilities for cross-module discovery |
| `get_functions()` | The functions this module declares and provides (`functions.Function`) — see [Functions](#functions) |
| `on_user_authenticated(identity)` | Called after successful login (any provider) |
| `on_user_logout()` | Called when user logs out |

### Built-in Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `self.core` | `CoreServices` | Core services interface |
| `self.logger` | `logging.Logger` | Python logger named `module.<module_id>` for console/debug output |

### Cross-Module Communication

In order of preference: call a registry function ([Functions](#functions)),
use a capability, or look a module up with `provider_of` and use its
`interface` ([Replacing a module](#replacing-a-module)). Never reach into
`module_manager.modules` or call another module's private methods.

### Functions

A **function** is a named operation that the core or a module declares and
implements, and that other code calls by name — so the caller does not know or
care which one runs. A module, also one written outside this repository,
replaces another by declaring the same names, and adds its own by declaring
new ones; nothing in the core has to change.

- **Declaring**: a module returns its functions from `get_functions()` as
  `functions.Function` objects — description and code together, in the
  module's own folder:

  ```python
  from contaautonomo.core.functions import Function, Param

  def get_functions(self):
      return [
          Function('ai.complete_text', self.complete_text,
                   'The AI provider\'s reply to `user` under the `system` instruction.',
                   params=(Param('system', 'str', required=True, max_length=20_000),
                           Param('user', 'str', required=True, max_length=400_000),
                           Param('max_tokens', 'int', minimum=1, maximum=16_000)),
                   returns='str', external=True),
      ]
  ```

  A `Function` has a name (`area.verb_object`), a summary written for people
  and AI tools, parameters (`Param`: kind `str` / `int` / `float` / `date` / `bytes`,
  required, choices, limits), what it returns (plain values — JSON types and
  `date` — never database objects), flags — `read_only`, `external` (sends data out of the
  app), `assistant` (the ledger assistant may call it; needs `read_only`, not
  `external`, plus `record_kind` and the `assistant_fields` it may send) — the
  callable, which must accept every parameter by name, and an optional browser
  `route`. The core declares its own the same way (`contaautonomo/core/core_functions.py`).
- **Who owns a name**: the first provider to register it — the core, then the
  modules in load order (module id order). A later module that declares the
  same name is not used for it; its card in the Modules tab shows
  "⚠ `<name>` is already provided by `<owner>`", and the log says so once.
  When the owner is disabled, the next declaration in load order takes over.
  Declarations that cannot be used (no summary, code that does not take the
  declared parameters, an unsafe assistant flag, …) are ignored and shown on
  the card the same way. A test fails if a bundled module has either.
- **Core defaults**: a core function registered with
  `register_core(fn, default=True)` (today `pdf.extract_text`) is used only
  while no enabled module declares the name. A module that does owns it — no
  conflict; its card says "Replaces the core's default" — and disabling the
  module brings the core's version back. Two modules declaring it still
  conflict with each other as above.
- **Calling**: `self.core.functions.call('ledger.list_invoices', client='acme')`
  checks the arguments against the owner's declaration first
  (`InvalidArguments`, a message that names the parameter, never its value)
  and raises `FunctionUnavailable` when nothing provides it. `available(name)`,
  `provider(name)`, `get(name)`, `route(name)` (the URL a browser form posts
  to) and `find(assistant=True)` answer the other questions;
  `problem_with(name, arguments)` returns the problem as text for a response.
- **Replacing a module** means declaring the same names with parameters the
  callers use. The Modules tab lists each module's functions with their
  parameters (`ai.complete_text(system, user, max_tokens?)`), and the table
  below lists the bundled ones.
- **Dependencies** may name a function: `dependencies = ['ai.complete_text']`
  is met by the core or by any enabled module that declares it, and enabling
  the module enables the first module that does.

Functions today:

| Function | Provided by | Notes |
|---|---|---|
| `ledger.list_invoices` | core | Filters `date_from`, `date_to`, `client`, `status`; paged. `GET /api/v1/invoices` calls it |
| `ledger.list_customers` | core | Each customer with `timezone` (IANA name or `None`). `GET /api/v1/customers` calls it |
| `messages.post` | core | `source`, `text`, `level?`, `image?`, `key?` → `{id, created}`; shows a message in the bell and on the Messages page (*Message Center*). Not read-only |
| `messages.unread_count` | core | Number of unread messages |
| `log.write` | core | `source`, `action`, `details?`, `category?`, `level?` → `None`; an entry in the activity log (System → Logs) through the logger chosen in Settings; `warning` and `error` also in the server log, action only (*Activity Logging*). Not read-only |
| `pdf.extract_text` | core default (`contaautonomo/core/pdf_text.py`, pypdf) | `pdf_bytes`, `max_pages?` (default 200, at most 2000) → `{status, text, pages, page_count, empty_pages, truncated, method}`. `status`: `ok`, `no_text_layer` (a scan: no OCR here), `encrypted`, `unreadable`, `too_large` (over the 50 MB upload limit); never raises for a bad file. A module declaring the name (PyMuPDF, OCR) replaces it. The AI Parser's CLI agents call it |
| `invoice.render_pdf` | core | `invoice_id` → `{pdf, template, fallback}`: the PDF in the template chosen in Settings → General, after every module's `filter_invoice_pdf` (Verifactu QR); the default template when the chosen one is not available (`fallback` true). Builds only, does not store. The new-invoice PDF, `/generate-pdf/<id>` and `/preview-pdf/<id>` call it (`contaautonomo/core/invoice_pdf.py`) |
| `invoice.list_pdf_templates` | core | `{data: [{id, name, module_id}]}`: the core files in `invoice_templates/` (`module_id` `core`) and the templates of enabled modules. The Settings dropdown calls it |
| `invoice.list_blocks` | core | `{data: [block]}`: the layout blocks of all enabled modules (`get_invoice_blocks()`, e.g. the Verifactu QR), each with its `render` callable and `module_id`. The Invoice Designer calls it. For modules only (not offered to the assistant or the API) |
| `ledger.list_expenses` | `expenses` | Filters `date_from`, `date_to`, `category`; paged. `GET /api/v1/expenses` calls it |
| `tax.draft_303`, `tax.draft_130` | `tax_es_forms` | `year`, `quarter`. Tax Provision calls `tax.draft_303` |
| `vat.yearly_return` | `tax_es_forms` | `year` → whether the owner files VAT yearly that year, `result` (the four quarterly drafts), `advance`, `advances`, `to_settle`, `due_so_far`, `advance_dates`. Tax Provision calls it |
| `vat.invoice_lines` | `tax_es_forms` | `date_from`, `date_to` → `{lines: {"<invoice id>": {vat_rate_pct, vat_eur, reverse_charge}}}`: output VAT of each invoice of the period (issue snapshot; drafts at the Settings rate). Reports fills its IVA columns from it; without it they show '–' |
| `vat.reverse_charge_check` | `tax_es_forms` | `mark` (`eu`/`non_eu`), `country?`, `vat_number?`, `supplier?` → `{problem}`: a sentence when the mark does not match where the supplier is, else null. Expenses calls it for its deduction-check notice |
| `tax.filed_boxes` | `tax_management` | `form_type`, `year`, `quarter?`; boxes read from the filed AEAT PDF, `{}` when none. Modelo 303 (VAT credit) and the IRPF Estimator (box 05) call it |
| `ss.payments_total` | `tax_management` | `date_from`, `date_to`; `{total, count}` of the Social Security payments recorded. The IRPF Estimator and the RETA Advisor call it |
| `tax.modelo130_boxes`, `tax.modelo100_result` | `tax_es_irpf` | `{boxes, rate, breakdown}` for a quarter (`breakdown`: box 01 by invoice — amount in its currency, stored rate, EUR in cents, retention; box 02 by expense category with its lines, equipment depreciation, RETA and its source, the difícil justificación (the year's percentage and cap, from Tax Data); box 05 by earlier quarter, filed or estimated — shown on the Modelo 130 draft page; `mode` `file`, `exempt` or `aeat` from 2027 with its `notes`); the renta estimate for a year (`ValueError` for a foral region). The Modelo 130 draft and Tax Provision call them |
| `tax.equipment_rule` | `tax_es_irpf` | `{threshold, categories}` of equipment (bienes de inversión). Modelo 303 boxes 30/31 use it; without it, category "Equipment" from 300 EUR |
| `taxdata.year_values` | `tax_data` | `table`, `year` → `{confirmed, confirmed_on, values}`: whether the owner confirmed a yearly table for the year, and the values entered that differ from the app's table. Spanish Tax Forms and the RETA Advisor call it |
| `taxdata.year_notice` | `tax_data` | `table`, `year`, `table_year` → `{html}`: the warning for a page showing `year` with the `table_year` table (how to check it, the automatic check, a link to confirm it) |
| `reta.projection` | `reta_advisor` | `today?`, `income_delta?`, `expense_delta?`, `monthly_quota?` (`float`); the RETA projection. Tax Provision and the IRPF what-if simulator call it |
| `api.check_token` | `api` | `token`; whether it is the API token (constant-time). Reports' `POST /api/v1/reports/generate` checks `X-API-Token` with it; without a provider the route answers 401 |
| `pdf.sign_invoice` | `pdf_signature` | `invoice_id`; signs the stored PDF with the signatures chosen on the invoice form, `{signed, requested}`. The core calls it after generating an invoice PDF; the document form shows the signing hint when it exists |
| `pdf.signing_certificate` | `pdf_signature` | `{pfx, password}` of the configured certificate, or None. E-invoice (Facturae XAdES) calls it |
| `pdf.extract_signatures` | `pdf_verify` | `pdf_bytes`; the embedded signatures, `[]` when none. PDF Signature's invoice badge calls it |
| `calendar.events_between` | `calendar` | `date_from`, `date_to` → `{data: [event]}`: the events every source offers for the period |
| `calendar.upcoming_deadlines` | `fiscal_calendar` | `limit?`, `today?`; open and upcoming windows of the forms the user files. The dashboard calls it |
| `calendar.deadline_for` | `fiscal_calendar` | `form`, `year`, `quarter?`; one filing window or None. Tax Provision and Modelo 347 call it |
| `calendar.deadlines_for_year`, `calendar.selected_forms` | `fiscal_calendar` | Every window of a year; the forms the user files. Tax obligations call them |
| `ai.text_status`, `ai.complete_text` | `ai_agent` | Text questions with the provider selected in Settings → AI Agent — OpenAI, Anthropic, Claude Code CLI or Kiro CLI — or the one a caller names in `provider?`; the key stays in the module |
| `ai.list_providers` | `ai_agent` | `{data: [{id, name, kind, model, available, reason, selected}]}`; every provider and whether it can answer now, no key |
| `ai.parse_document` | `ai_parser` | Route `/ai-parser/parse`; the expense form posts to the route of whatever provides it |

Callers today: the Ledger Assistant (all but `ai.parse_document`), the
`/api/v1` invoice, customer and expense lists, the expense form, the dashboard,
Tax Provision, Tax Obligations, the tax drafts, the IRPF Estimator, the RETA
Advisor, the invoice PDF route, E-invoice, the document form, PDF Signature
and Reports. A calendar entry is a
dict: `form`, `period`, `period_label`, `year`, `quarter` (1-4 or None),
`window_start`, `window_end` (`date`), `verified`. Without a calendar provider
the dashboard and the obligations page say to enable the Fiscal Calendar, and
the drafts show no filing date.

### Dependencies

A module that cannot work correctly without another declares it:

```python
@property
def dependencies(self):
    return ['expenses', 'tax_management']
```

- **Enabling** a module (Settings → Modules) enables its dependencies first,
  recursively; the message lists what else was switched on.
- **Disabling** a module that an enabled module depends on is refused; the
  message names the modules that need it.
- **At start-up** missing dependencies of enabled modules are enabled
  (`ModuleManager.ensure_dependencies()`), so existing installations become
  consistent when a dependency is declared later.
- The Modules tab shows "Requires" and "Required by" for each module.

Declared today: `tax_es_forms` → `expenses`, `tax.filed_boxes`,
`tax.modelo130_boxes`, `tax.equipment_rule`; `tax_es_irpf` → `expenses`,
`tax.filed_boxes`, `ss.payments_total`; `reta_advisor` → `ss.payments_total`.
A function dependency is met by whatever module declares it, so a replacement
needs no `provides`. Optional integrations (external storage for backups, PDF
signing for documents, email for fiscal reminders, AI receipt parsing) are not
dependencies: they use the capabilities below or check whether the other module
is loaded, and work without it.

### Replacing a module

Any module, bundled or added later, can be replaced by another one. The
dependency names a module id; it is met when that module **or any module that
`provides` its id** is enabled.

```python
@property
def provides(self):
    return ['expenses']        # this module can stand in for 'expenses'
```

- Enabling a module that depends on `expenses` switches on the bundled
  Expenses module only when no replacement is enabled.
- Disabling a provider is refused only when it is the last enabled one.
- Modules find each other with `module_manager.provider_of('<module id>')`,
  never `module_manager.modules.get(...)`: the lookup returns the bundled
  module first, else a replacement. A test fails if a direct lookup comes back.
- A module may list what others use on it in `interface` (method and model
  names). A replacement must have all of them; `provider_of` skips and logs one
  that does not, and a test checks every loaded module has its own interface.
  No bundled module declares one: they call each other through registry
  functions ([Functions](#functions)), which a replacement declares instead.

The tax modules read the core `expense` table (`from contaautonomo.app import Expense`). A
replacement expenses module must
write its records there with these columns filled: `expense_date`, `amount`,
`currency`, `net_amount`, `vat_amount`, `vat_rate`, `deductible`,
`deductible_pct`, `category`, `reverse_charge` (`''`, `'eu'`, `'non_eu'`),
`description`. A test fails if one of these columns disappears.

No module imports another module's code; a test fails if one does. The core
reads its own data for modules: `contaautonomo/core/invoice_amounts.py` gives an invoice's amount
in EUR rounded to the cent and its customer's tax type saved at issue. It holds
no tax rule. A rule one module owns and another needs is a registry function,
not core code: the reverse-charge region check is Spanish Tax Forms'
`vat.reverse_charge_check`, which Expenses calls, and the output VAT of each
invoice is its `vat.invoice_lines`, which Reports calls.
`ApiError` is in the core (`from contaautonomo.utils.api_errors import ApiError`);
`modules.api.index.ApiError` is the same class.

### Capabilities System

For loose coupling, modules declare **capabilities** — what they can do — and other modules discover them by type.
Contract: each capability is a dict with a non-empty string `type` and a callable `action`
(`module_manager.valid_capability`); `find_capabilities` skips and logs entries that break it.
Types in use: `notify` (`action(subject=, body=)`, invoice_email), `pdf_sign` (`action(pdf_bytes)` → bytes,
pdf_signature), `pdf_verify`, `file_badge` (`action(document_file)` → HTML) and `file_badge_script`
(`action()` → HTML) from pdf_verify; `document_view_panel` is read by documents but no module provides it yet.

```python
# In your module — declare what you can do:
def get_capabilities(self):
    return [
        {
            'type': 'pdf_sign',        # capability type
            'method': 'visual',        # sub-type for filtering
            'name': 'Visual Signature',
            'accepts': ['pdf'],
            'action': self._sign_visual,  # callable(pdf_bytes, **kw) -> bytes
        },
    ]

# In another module — find capabilities:
signers = self.core.module_manager.find_capabilities('pdf_sign')
# → [{'type': 'pdf_sign', 'method': 'visual', 'action': callable, 'module': ..., 'module_id': ..., 'module_name': ...}]

# Filter by sub-type:
digital_signers = self.core.module_manager.find_capabilities('pdf_sign', method='digital')

# Use it:
for signer in signers:
    signed_pdf = signer['action'](pdf_bytes)
```

Standard capability types: `pdf_sign`, `pdf_verify`, `file_badge`, `file_badge_script`, `document_view_panel`, `ocr`, `email_send`, `year_table` (a yearly tax table for Tax Data), `filing_plan` (changes to a year's filing deadlines for the Fiscal Calendar), `calendar_events` (dated events for the Calendar module). Modules can define any custom types.

See [modules/README.md](../modules/README.md) for the full development guide with examples.

---

## Authentication Providers

The application supports pluggable authentication via the `AuthProvider` interface. Modules can register external auth providers (Google OAuth, Azure AD, AWS Cognito, SAML, etc.) alongside the built-in password authentication.

### Architecture

```
Login Request
  └─ auth_routes.login()
       └─ auth_service.authenticate(provider_id, request)
            ├─ PasswordAuthProvider.authenticate()    # built-in
            ├─ GoogleAuthProvider.authenticate()      # from module
            └─ AzureADAuthProvider.authenticate()     # from module
                 └─ AuthResult(success, identity, redirect_url)
```

### Key Classes (auth.py)

| Class | Description |
|-------|-------------|
| `AuthProvider` | Abstract interface — implement to add a new auth method |
| `AuthResult` | Result of authentication: success, identity dict, optional redirect URL |
| `PasswordAuthProvider` | Built-in password auth (always registered) |
| `AuthService` | Registry that manages providers and delegates authentication |

### AuthProvider Interface

```python
from contaautonomo.security.auth import AuthProvider, AuthResult

class MyAuthProvider(AuthProvider):

    @property
    def provider_id(self) -> str:
        """Unique ID, e.g. 'google', 'azure_ad', 'cognito'."""
        return 'my_provider'

    @property
    def display_name(self) -> str:
        """Shown on login page button."""
        return 'My Provider'

    @property
    def icon(self) -> str:
        """Emoji or icon for the login button."""
        return '🔵'

    @property
    def is_external(self) -> bool:
        """True for OAuth/SAML that redirect to external IdP."""
        return True

    def is_configured(self) -> bool:
        """Return True if provider is ready (API keys set, etc.)."""
        return True

    def authenticate(self, request) -> AuthResult:
        """Handle authentication from Flask request.

        For OAuth: return AuthResult(False, redirect_url='https://...')
        For callback: return AuthResult(True, identity={...})
        """
        ...

    def get_callback_routes(self):
        """Return OAuth callback routes: [(rule, endpoint, view_func)]."""
        return [('/auth/my-provider/callback', 'my_callback', self._callback)]

    def on_logout(self, session):
        """Clean up provider-specific session data."""
        pass
```

### AuthResult

```python
AuthResult(
    success=True,
    identity={
        'name': 'John Doe',
        'email': '[email]',
        'avatar_url': 'https://...',
        'provider': 'google',
    },
    error=None,          # error message if success=False
    redirect_url=None,   # OAuth redirect URL (initiates external flow)
)
```

### Module Integration

Register auth providers from a module via `get_auth_providers()`:

```python
from contaautonomo.core.module_manager import BaseModule
from contaautonomo.security.auth import AuthProvider, AuthResult

class GoogleAuthProvider(AuthProvider):
    provider_id = 'google'
    display_name = 'Google Account'
    icon = '🔵'
    is_external = True

    def __init__(self, core):
        self._core = core

    def authenticate(self, request):
        # Handle OAuth callback or initiate redirect
        ...

class AuthGoogleModule(BaseModule):

    @property
    def module_id(self):
        return 'auth_google'

    @property
    def name(self):
        return 'Google Authentication'

    def get_auth_providers(self):
        return [GoogleAuthProvider(self.core)]

    def register_models(self, db):
        self._db = db

    def register_routes(self, app):
        # Register OAuth callback routes if needed
        pass
```

### Auth Hooks in BaseModule

| Method | Description |
|--------|-------------|
| `get_auth_providers()` | Return list of `AuthProvider` instances to register |
| `on_user_authenticated(identity)` | Called after successful login (any provider) |
| `on_user_logout()` | Called when user logs out |

### Session Data

After successful authentication, the session contains:

| Key | Type | Description |
|-----|------|-------------|
| `session['authenticated']` | `bool` | Always `True` after login |
| `session['auth_provider']` | `str` | Provider ID that authenticated the user |
| `session['auth_identity']` | `dict` | User identity: name, email, avatar_url, provider |
| `session['_enc_token']` | `str` | Encryption token (password provider only) |

### Login Page

The login page automatically renders:
- Password form (always visible if password provider is configured)
- "Sign in with X" buttons for each external provider (`is_external=True`)

External provider buttons appear below a divider. Each button triggers a POST to `/login` with `auth_provider=<provider_id>`.

### OAuth Flow

1. User clicks "Sign in with Google" → POST to `/login` with `auth_provider=google`
2. Provider returns `AuthResult(False, redirect_url='https://accounts.google.com/...')`
3. User redirected to Google → authenticates → redirected back to callback URL
4. Callback route calls provider again → returns `AuthResult(True, identity={...})`
5. Session populated, user redirected to dashboard
