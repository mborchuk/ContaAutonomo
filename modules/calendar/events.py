"""Calendar events — pure functions, no Flask, no DB.

A module offers events with a `calendar_events` capability:

    {'type': 'calendar_events', 'id': 'es.tax_deadlines', 'name': 'Tax deadlines',
     'action': callable(date_from, date_to) -> [event, ...]}

Each event is a dict:

    id       str, stable for the same event (it becomes the iCalendar UID)
    title    str, what happens; never an amount or a person's name, since
             the title goes to other calendars (at most 120 characters)
    start    date for an all-day event, or a datetime for an event at a time:
             aware, or naive with `tz` (else read in the owner's zone)
    end      optional: the last day of an all-day event over several days,
             or the end time of a timed one
    tz       optional IANA time zone of a naive start/end, e.g. a client's
             'America/New_York'
    kind     'deadline', 'payment', 'due', 'renewal' or 'other' (default)
    level    'info' (default), 'warning' or 'danger'
    url      optional path in the app ('/fiscal-calendar/')
    details  optional text shown in the app and in a downloaded file

`clean_event` checks one and drops what does not fit; nothing a provider
returns reaches a page or a file without it.
"""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

KINDS = ('deadline', 'payment', 'due', 'renewal', 'other')
LEVELS = ('info', 'warning', 'danger')
MAX_TITLE = 120
MAX_DETAILS = 500
MAX_SPAN_DAYS = 366
PRODID = '-//ContaAutonomo//Calendar//EN'
DEFAULT_ZONE = 'Europe/Madrid'
MAX_EXTRA_ZONES = 5


def zone(name):
    """The ZoneInfo for an IANA name, or None when it is not one."""
    if not isinstance(name, str) or not name or name.startswith(('/', '.')) or '..' in name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def zone_names():
    """Every IANA zone name the host knows, sorted (empty without tzdata)."""
    try:
        return sorted(n for n in available_timezones() if '/' in n and not n.startswith('Etc/'))
    except Exception:   # no time zone database on the host
        return []


def city(name):
    """'America/New_York' -> 'New York'."""
    return name.rsplit('/', 1)[-1].replace('_', ' ')


def _day(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    text = ' '.join(value.split())          # one line, no control characters
    return text[:limit]


def _url(value):
    """A path in the app, never another site: '/x' but not '//x'."""
    if isinstance(value, str) and value.startswith('/') and not value.startswith('//') \
            and '\\' not in value and not any(c.isspace() for c in value):
        return value
    return None


def _moment(value, own_zone, home):
    """An aware datetime for a timed start or end, else None."""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=own_zone or home)
    return value


def clean_event(raw, source_id, source_name, home=None):
    """The event as the calendar uses it, or None when it cannot be used.
    `home` is the owner's time zone: a timed event is placed on its day there."""
    if not isinstance(raw, dict):
        return None
    home = home or zone(DEFAULT_ZONE) or timezone.utc
    own_zone = zone(raw.get('tz'))
    start_at = _moment(raw.get('start'), own_zone, home)
    end_at = _moment(raw.get('end'), own_zone, home) if start_at else None
    if start_at and (end_at is None or end_at < start_at
                     or (end_at - start_at).days > MAX_SPAN_DAYS):
        end_at = None
    start = start_at.astimezone(home).date() if start_at else _day(raw.get('start'))
    title = _text(raw.get('title'), MAX_TITLE)
    event_id = raw.get('id')
    if start is None or not title or not isinstance(event_id, str) or not event_id.strip():
        return None
    if start_at:
        end = (end_at or start_at).astimezone(home).date()
    else:
        end = _day(raw.get('end')) or start
    if end < start or (end - start).days > MAX_SPAN_DAYS:
        end = start
    kind = raw.get('kind') if raw.get('kind') in KINDS else 'other'
    level = raw.get('level') if raw.get('level') in LEVELS else 'info'
    return {'uid': f'{source_id}:{event_id.strip()[:200]}', 'source': source_id,
            'source_name': _text(source_name, 60) or source_id,
            'title': title, 'start': start, 'end': end, 'kind': kind, 'level': level,
            'url': _url(raw.get('url')), 'details': _text(raw.get('details'), MAX_DETAILS),
            'start_at': start_at, 'end_at': end_at,
            'zone': raw.get('tz') if own_zone else None}


def times(event, home, extra=()):
    """For a timed event: [(label, 'HH:MM')] in the owner's zone, the
    event's own zone when it differs, and each extra zone. [] when all day."""
    if not event.get('start_at'):
        return []
    out, seen = [], set()
    names = [getattr(home, 'key', 'UTC')] + ([event['zone']] if event.get('zone') else []) \
        + list(extra)
    for index, name in enumerate(names):
        tz = zone(name) if index else home
        if tz is None or name in seen:
            continue
        seen.add(name)
        moment = event['start_at'].astimezone(tz)
        label = 'You' if index == 0 else city(name)
        day = '' if moment.date() == event['start_at'].astimezone(home).date() \
            else moment.strftime(' %a')
        out.append((label, moment.strftime('%H:%M') + day))
    return out


def clocks(now, home, extra=()):
    """[(label, 'HH:MM', utc offset)] for the owner's zone and each extra one."""
    out = []
    for index, name in enumerate([getattr(home, 'key', 'UTC')] + list(extra)):
        tz = home if index == 0 else zone(name)
        if tz is None:
            continue
        moment = now.astimezone(tz)
        out.append((city(name), moment.strftime('%a %H:%M'), moment.strftime('UTC%z')))
    return out


def overlaps(event, first, last):
    return event['start'] <= last and event['end'] >= first


def sort_key(event):
    timed = event.get('start_at')
    return (event['start'], 1 if timed else 0,
            timed.timestamp() if timed else 0, LEVELS.index(event['level']) * -1, event['title'])


# --- Month view -------------------------------------------------------------------- #

def month_weeks(year, month):
    """The weeks (Monday first) that show `month`, each a list of 7 dates."""
    first = date(year, month, 1)
    start = first - timedelta(days=first.weekday())
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    end = last + timedelta(days=6 - last.weekday())
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [days[i:i + 7] for i in range(0, len(days), 7)]


def by_day(events, days):
    """{day: [events on that day]} for the given days; an event over several
    days is on each of them."""
    out = {d: [] for d in days}
    for event in events:
        for day in days:
            if event['start'] <= day <= event['end']:
                out[day].append(event)
    return out


def shift_month(year, month, delta):
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


# --- iCalendar (RFC 5545) ---------------------------------------------------------- #

def _escape(text):
    return (text.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n'))


def _fold(line):
    """Lines longer than 75 octets go on continuation lines that start with a
    space; a UTF-8 character is never split."""
    out, current = [], ''
    for char in line:
        if len((current + char).encode('utf-8')) > (75 if not out else 74):
            out.append(current)
            current = char
        else:
            current += char
    out.append(current)
    return '\r\n '.join(out)


def _utc(moment):
    return moment.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def to_ics(events, name, base_url='', with_details=True, now=None, home_zone=None):
    """An iCalendar file. All-day events are dates; timed events are in UTC,
    so every calendar shows them in its own viewer's time zone. `base_url`
    makes the app links absolute; `with_details` False leaves the details
    out (a subscription others may see)."""
    stamp = (now or datetime.now(timezone.utc)).strftime('%Y%m%dT%H%M%SZ')
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', f'PRODID:{PRODID}', 'CALSCALE:GREGORIAN',
             'METHOD:PUBLISH', f'X-WR-CALNAME:{_escape(name)}']
    if home_zone:
        lines.append(f'X-WR-TIMEZONE:{_escape(home_zone)}')
    for event in events:
        lines += ['BEGIN:VEVENT',
                  f"UID:{_escape(event['uid'])}@contaautonomo",
                  f'DTSTAMP:{stamp}',
                  *((f"DTSTART:{_utc(event['start_at'])}",
                     f"DTEND:{_utc(event.get('end_at') or event['start_at'])}")
                    if event.get('start_at') else
                    (f"DTSTART;VALUE=DATE:{event['start']:%Y%m%d}",
                     f"DTEND;VALUE=DATE:{event['end'] + timedelta(days=1):%Y%m%d}")),
                  f"SUMMARY:{_escape(event['title'])}",
                  f"CATEGORIES:{_escape(event['source_name'])}",
                  'TRANSP:TRANSPARENT']
        if with_details and event.get('details'):
            lines.append(f"DESCRIPTION:{_escape(event['details'])}")
        if event.get('url') and base_url:
            lines.append(f"URL:{base_url.rstrip('/')}{event['url']}")
        lines.append('END:VEVENT')
    lines.append('END:VCALENDAR')
    return '\r\n'.join(_fold(line) for line in lines) + '\r\n'
