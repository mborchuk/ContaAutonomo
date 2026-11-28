"""IANA time zones: check a name, list the names, the time now in a zone.

Reads the host's time zone database through `zoneinfo` (the Docker image
installs `tzdata`). No Flask, no database.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones


def zone(name):
    """The ZoneInfo for an IANA name, or None when it is not one. Path-like
    names are refused before the database is read."""
    if not isinstance(name, str) or not name or name.startswith(('/', '.')) or '..' in name \
            or len(name) > 64:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def clean_zone(name):
    """The name when it is a time zone (spaces trimmed), else None."""
    name = (name or '').strip() if isinstance(name, str) else ''
    return name if zone(name) else None


def zone_names():
    """Every region/city zone name the host knows, sorted; empty without a
    time zone database."""
    try:
        return sorted(n for n in available_timezones() if '/' in n and not n.startswith('Etc/'))
    except Exception:   # no time zone database on the host
        return []


def city(name):
    """'America/New_York' -> 'New York'."""
    return name.rsplit('/', 1)[-1].replace('_', ' ')


def local_now(name, now=None):
    """(time 'Mon 09:12', offset 'UTC-05:00') in the zone, or None."""
    tz = zone(name)
    if tz is None:
        return None
    moment = (now or datetime.now(timezone.utc)).astimezone(tz)
    offset = moment.strftime('%z')
    return moment.strftime('%a %H:%M'), f'UTC{offset[:3]}:{offset[3:]}'
