# Fiscal Calendar (`fiscal_calendar`)

Spanish AEAT filing deadlines as a dashboard panel with configurable reminders.
The calendar is local, versioned data — AEAT publishes no machine-readable
calendar, so deadlines ship inside the module and are updated once a year.

## Contents

1. [Features](#features)
2. [Deadline data](#deadline-data)
3. [Reminders](#reminders)
4. [Integration with the filing workflow](#integration-with-the-filing-workflow)

## Features

- **Dashboard panel**: upcoming and currently-open filing windows
  (about 60 days ahead) for the forms the user actually files
- **Calendar page**: `/fiscal-calendar/` — full year view with window status
  (upcoming / open / closed)
- **Settings → Fiscal Calendar**: checkboxes for the forms you file; defaults
  are inferred from your uploaded tax-form history
- **Reminders**: daily scheduler job (08:00) fires at T-14, T-7 and T-1 before
  a filing window closes
- **Calendar module**: offers the last filing day of each form you file (and
  the VAT advance debits of a yearly-VAT year) as `calendar_events`
  (`es.tax_deadlines`), so they show on `/calendar/` and in its `.ics` file

## Deadline data

`calendar_data.py` generates deadline windows for any fiscal year from these
rules, stamped with `CALENDAR_VERSION`:

| Forms | Period | Filing window |
|-------|--------|---------------|
| 303, 130, 349, 111 | Q1–Q3 | Days 1–20 of the month after the quarter ends |
| 303, 130, 349 | Q4 | 1–30 January of the following year |
| 111 | Q4 | 1–20 January of the following year |
| 390 | Annual | 1–30 January of the following year |
| 347 | Annual | 1 February – last day of February of the following year |
| 100 (Renta) | Annual | 1 April – 30 June of the following year; the real first day is in `WINDOW_OVERRIDES` once the AEAT sets it (8 April 2026, 6 April 2027) |

- A window that ends on a Saturday or Sunday moves to the following Monday.
- **Filing plans.** A module can change a year's deadlines with a
  `filing_plan` capability: `action(year)` → `None` or `{'drop': [(form,
  quarter)], 'add': [{form, period, period_label, quarter, window_start,
  window_end, verified}]}`. Spanish Tax Forms uses it for the yearly VAT
  return (from 2027): the four quarterly 303 give way to three advance
  debits (20 April, 20 July, 20 October) and the yearly return (1–30
  January). Added dates are not shifted and are marked to verify.
- Dates AEAT moves for other reasons (national holidays, the start of the Renta) go into
  `WINDOW_OVERRIDES`, keyed by `(year, form, period)`.
- Years in `VERIFIED_YEARS` were checked against the AEAT calendar. Other
  years are generated from the rules and marked *(verify)* in the calendar and
  the dashboard panel.

The annual check is described in `CONTRIBUTING.md` → *Annual Tax Data Update*.
This dataset is a convenience, not an authoritative source.

## Reminders

- Idempotent: reminder state is persisted, so restarts never double-send.
- Delivery: always written to the activity log, and additionally sent through
  any registered `notify` capability — for example, email when the
  `invoice_email` module is enabled. No direct coupling between the modules.

## Integration with the filing workflow

Other code reads the calendar through registry functions, so another calendar
module can replace this one by declaring the same names:

| Function | Returns | Called by |
|---|---|---|
| `calendar.upcoming_deadlines(limit?, today?)` | Open and upcoming windows of the selected forms | Dashboard |
| `calendar.deadline_for(form, year, quarter?)` | One window, or None | Tax Provision, Modelo 347 draft |
| `calendar.deadlines_for_year(year)` | Every window of the year, all forms | Tax Obligations |
| `calendar.selected_forms()` | The forms ticked in Settings → Fiscal Calendar | Tax Obligations |

Each deadline entry carries `form`, `year` and `quarter`, which is exactly the
key the Tax Management obligations view uses to match recorded filings — a
recorded filing resolves the corresponding calendar obligation.
