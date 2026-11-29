# Calendar (`calendar`)

The dates of every enabled module on one page — tax deadlines, payments,
renewals — and as an `.ics` file for Google Calendar, Apple Calendar or
Outlook. The calendar owns no dates: each module that has them offers them.

## Contents

1. [Page](#page)
2. [Time zones](#time-zones)
3. [Adding events from a module](#adding-events-from-a-module)
4. [Export to another calendar](#export-to-another-calendar)
5. [Subscription link](#subscription-link)

## Page

`/calendar/` (top-level menu **Calendar**):

- **Month view**, Monday first, with ← / Today / → (`?month=YYYY-MM`). Each
  day shows up to three events and "+n more"; an event with a link opens its
  page. On a phone the agenda below replaces the grid.
- **This month**: the month's events in order, with their source and details.
- **Sources**: a checkbox per module that offers events (`?source=` ids);
  none ticked means all.
- A source that fails is named on the page and left out; the server log has
  the traceback.

## Time zones

Settings → **Calendar** holds your time zone (default `Europe/Madrid`) and up
to five more, e.g. the zones of clients elsewhere (`America/New_York`).

- The page shows a clock for each zone, with its UTC offset.
- An all-day event (a deadline, a renewal) is a date and shows on that day.
- An event at a time is placed on its day in your zone, shows its time in
  your zone and, next to it, in the event's own zone and each extra zone
  (`22:00 · New York 16:00 · Tokyo 06:00 Tue`).
- A name that is not an IANA time zone is not saved.

**Customers' time zones.** A customer can have a time zone (customer form →
*Time zone*; the customer page shows their time now). The calendar reads them
through `ledger.list_customers`:

- a clock for each customer zone, marked 👤 with the customers' names on hover,
  when its time now differs from yours and it is not one of your zones (at most
  8; Settings → Calendar can switch them off);
- an event with a `customer_id` and a time without `tz` is read in that
  customer's zone and shows their local time with the customer's name
  (`10:00 · Example Corp 04:00`). An event's own `tz` wins.

The zones come from the host's time zone database (`zoneinfo`); the Docker
image installs `tzdata`.

## Adding events from a module

Return a `calendar_events` capability from `get_capabilities()`:

```python
def get_capabilities(self):
    return [{'type': 'calendar_events', 'id': 'my.renewals', 'name': 'Renewals',
             'action': self.calendar_events}]

def calendar_events(self, date_from, date_to):
    return [{'id': f'renewal:{r.id}', 'title': 'Domain renewal', 'start': r.renews_on,
             'kind': 'renewal', 'level': 'warning', 'url': f'/my-module/{r.id}'}]
```

| Field | Rule |
|---|---|
| `id` | Required, stable for the same event: it becomes the iCalendar UID (`<source id>:<id>`) |
| `title` | Required, at most 120 characters. **No amounts and no names of people**: the title goes to other calendars |
| `start` | Required. A `date` for an all-day event; a `datetime` for an event at a time (aware, or naive with `tz`; naive without `tz` is read in the owner's zone) |
| `end` | Optional: the last day of an all-day event over several days, or the end time of a timed one |
| `tz` | Optional IANA zone of a naive `start`/`end`, e.g. a client's |
| `customer_id` | Optional: the customer the event is about. Without `tz`, a naive time is read in that customer's zone |
| `kind` | `deadline`, `payment`, `due`, `renewal` or `other` (default) |
| `level` | `info` (default), `warning`, `danger`: the colour of the event |
| `url` | Optional path in the app (`/x`); anything else is dropped |
| `details` | Optional, at most 500 characters: shown in the app and in a downloaded file |

`events.clean_event` checks every event; one that does not fit is dropped and
logged. Return only the events between `date_from` and `date_to`.

Sources today:

| Source (`id`) | Module | Events |
|---|---|---|
| Tax deadlines (`es.tax_deadlines`) | Fiscal Calendar | The last filing day of each form you file; the VAT advance debits of a yearly-VAT year |
| Invoices due (`invoices.due`) | Calendar (core invoices) | The due date of each issued or pending invoice not paid: overdue red, due within 7 days amber. Title: the invoice number; `customer_id` set |
| Recurring invoices (`recurring.drafts`) | Recurring Invoices | Each day an active template makes a draft in the period, by its cadence; the template name in the details |
| Documents (`documents.dates`) | Documents | Expiry dates (amber within 30 days, red when passed) and the day a declared record's retention ends. Title: the identifier (`DOC-2031-0001`); the name in the details |
| Social Security (RETA) (`es.reta_payments`) | RETA Advisor | The monthly quota debit, the last weekday of each month, only when Settings → General has a monthly quota. No amount |

The registry function `calendar.events_between(date_from, date_to)` returns
the same events as plain values.

## Export to another calendar

**Download .ics** (`/calendar/export.ics?date_from=&date_to=&source=`) gives
the events of a period (default: a month back to a year ahead; at most three
years) of the ticked sources. Import it into Google Calendar (Settings →
Import & export), Apple Calendar or Outlook. All-day events are dates; events
at a time are in UTC, so each calendar shows them in its viewer's zone. A
downloaded file does not change later. Each download is in the activity log
(`calendar_exported`).

## Subscription link

A link Google Calendar, Apple Calendar or Outlook subscribe to, so the dates
stay up to date there (Calendar page → *Subscribe from another calendar*).

- **Make a subscription link** (`POST /calendar/feed/new`) creates a random
  token (`secrets.token_urlsafe(32)`) and shows the link **once**, with how to
  add it to each calendar. The app keeps only its SHA-256
  (`calendar_config` key `feed`), so the link cannot be shown again: make a new
  one, and the old one stops working.
- The link holds the sources ticked on the page, a month back to a year
  ahead, **titles and dates only** unless *Include the details* was ticked.
- `GET /calendar/feed/<token>.ics` needs no login: the token is the key. It is
  compared in constant time, answers a plain 404 for any other token, is
  limited to 30 requests a minute per address, and is sent `Cache-Control:
  private, max-age=900`, `X-Robots-Tag: noindex`, `Referrer-Policy:
  no-referrer`. The page shows when a calendar last read it (written at most
  once an hour).
- **Turn the link off** (`POST /calendar/feed/off`). Making, renewing and
  turning off are in the activity log (`calendar_feed_created`,
  `calendar_feed_revoked`, category `auth`).
- Google reads the link from its own servers: the app must be reachable over
  the internet with HTTPS. Calendars read it every few hours.
