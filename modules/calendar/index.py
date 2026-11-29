"""Calendar — the dates of every module on one page, and as an iCalendar file.

The calendar owns no dates. Each module that has them offers a
`calendar_events` capability (contract in events.py); the calendar collects
them for the period shown, checks each event, and draws a month view and an
agenda. Settings → Calendar holds the owner's time zone and up to five more;
each customer's own time zone (on the customer) adds a clock, and an event
about a customer shows the customer's local time.

A private subscription link lets Google Calendar, Apple Calendar or Outlook
read the events themselves. The link carries a random token that is shown
once and stored only as its SHA-256; it reads titles and dates only unless
the owner allows the details, and can be renewed or turned off. The same events download as an .ics file that Google Calendar,
Apple Calendar or Outlook import. A source that fails is named on the page
and left out; the others still show.
"""
import hashlib
import hmac
import json
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, Response, redirect, render_template, request, url_for

from contaautonomo.core.module_manager import BaseModule
from contaautonomo.utils.timezones import zone_names

from . import events as ev

CAPABILITY = 'calendar_events'
EXPORT_BACK_DAYS = 30
EXPORT_AHEAD_DAYS = 365
MAX_CUSTOMER_CLOCKS = 8
FEED_LIMIT = '30/minute'            # per address; calendars read every few hours
FEED_CACHE_SECONDS = 900
FEED_READ_EVERY = timedelta(hours=1)  # how often "last read" is written
_TOKEN = re.compile(r'^[A-Za-z0-9_-]{32,64}$')


def _digest(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


class CalendarModule(BaseModule):
    """Month view and iCalendar export of the events modules offer."""

    @property
    def module_id(self):
        return 'calendar'

    @property
    def name(self):
        return 'Calendar'

    @property
    def description(self):
        return ('Tax deadlines, payments and other dates of the enabled modules on one '
                'month view, and as an .ics file for Google Calendar, Apple Calendar or '
                'Outlook.')

    @property
    def version(self):
        return '0.1.0'

    @property
    def nav_items(self):
        return [{'label': 'Calendar', 'endpoint': 'calendar.calendar_index', 'icon': '🗓️'}]

    @property
    def settings_tab(self):
        return {'id': 'calendar', 'label': 'Calendar'}

    def register_models(self, db):
        self._db = db

        class CalendarConfig(db.Model):
            __tablename__ = 'calendar_config'
            __table_args__ = {'extend_existing': True}
            id = db.Column(db.Integer, primary_key=True)
            key = db.Column(db.String(100), unique=True, nullable=False)
            value = db.Column(db.Text)

        self.Config = CalendarConfig
        return {'CalendarConfig': CalendarConfig}

    # --- Time zones (Settings → Calendar) ------------------------------------ #

    def zones(self):
        """{'home': IANA name, 'extra': [IANA names]} — the owner's zone and
        the clients' zones shown next to it."""
        out = {'home': ev.DEFAULT_ZONE, 'extra': [], 'customer_clocks': True}
        try:
            row = self.Config.query.filter_by(key='zones').first()
            data = json.loads(row.value) if row and row.value else {}
        except Exception:  # pragma: no cover - defensive
            self.logger.warning('Reading the calendar time zones failed', exc_info=True)
            data = {}
        if isinstance(data, dict):
            if ev.zone(data.get('home')):
                out['home'] = data['home']
            out['extra'] = [z for z in data.get('extra') or [] if ev.zone(z)
                            and z != out['home']][:ev.MAX_EXTRA_ZONES]
            out['customer_clocks'] = data.get('customer_clocks', True) is not False
        return out

    def customers(self):
        """{customer id: {'name', 'timezone'}} of the customers with a time
        zone, through `ledger.list_customers`; {} without it."""
        functions = self.core.functions
        if not functions.available('ledger.list_customers'):
            return {}
        try:
            rows = functions.call('ledger.list_customers').get('data', [])
        except Exception:
            self.logger.warning('Reading the customers failed', exc_info=True)
            return {}
        return {c['id']: {'name': c.get('name') or '', 'timezone': c['timezone']}
                for c in rows if ev.zone(c.get('timezone'))}

    def customer_clocks(self, now, zones, customers):
        """[(city, time, offset, [customer names])] for each customer zone that
        is not already the owner's or an extra one and whose time now differs
        from the owner's, at most MAX_CUSTOMER_CLOCKS."""
        if not zones['customer_clocks']:
            return []
        shown = {zones['home'], *zones['extra']}
        home_offset = now.astimezone(ev.zone(zones['home']) or timezone.utc).utcoffset()
        by_zone = {}
        for c in customers.values():
            if c['timezone'] in shown \
                    or now.astimezone(ev.zone(c['timezone'])).utcoffset() == home_offset:
                continue
            by_zone.setdefault(c['timezone'], []).append(c['name'])
        out = []
        for name in sorted(by_zone)[:MAX_CUSTOMER_CLOCKS]:
            moment = now.astimezone(ev.zone(name))
            out.append((ev.city(name), moment.strftime('%a %H:%M'), moment.strftime('UTC%z'),
                        sorted(by_zone[name])))
        return out

    def _home(self):
        return ev.zone(self.zones()['home']) or timezone.utc

    def get_settings_html(self, settings):
        return self.render_settings_template('calendar_settings_panel.html', zones=self.zones(),
                                             names=zone_names(), max_extra=ev.MAX_EXTRA_ZONES)

    def save_settings(self, settings, form):
        if 'calendar_submitted' not in form:
            return  # another tab was saved
        home = (form.get('calendar_home_zone') or '').strip()
        extra = []
        for name in form.getlist('calendar_extra_zone'):
            name = name.strip()
            if ev.zone(name) and name != home and name not in extra:
                extra.append(name)
        data = {'home': home if ev.zone(home) else ev.DEFAULT_ZONE,
                'extra': extra[:ev.MAX_EXTRA_ZONES],
                'customer_clocks': form.get('calendar_customer_clocks') == '1'}
        row = self.Config.query.filter_by(key='zones').first()
        if not row:
            row = self.Config(key='zones')
            self._db.session.add(row)
        row.value = json.dumps(data)
        self._db.session.commit()
        self.log('calendar_zones_saved', f"{data['home']}; also {', '.join(data['extra']) or '—'}",
                 category='settings')

    # --- Subscription link -------------------------------------------------- #

    def _get(self, key):
        row = self.Config.query.filter_by(key=key).first()
        try:
            return json.loads(row.value) if row and row.value else None
        except ValueError:  # pragma: no cover - defensive
            return None

    def _put(self, key, value):
        row = self.Config.query.filter_by(key=key).first()
        if value is None:
            if row:
                self._db.session.delete(row)
        else:
            if not row:
                row = self.Config(key=key)
                self._db.session.add(row)
            row.value = json.dumps(value)
        self._db.session.commit()

    def feed(self):
        """{'created', 'details', 'sources', 'last_read'} or None when off.
        The token itself is never stored."""
        data = self._get('feed')
        return data if isinstance(data, dict) and data.get('hash') else None

    def new_feed(self, details, sources):
        """A new token (any earlier link stops working); returns the token,
        which the caller shows once."""
        token = secrets.token_urlsafe(32)
        self._put('feed', {'hash': _digest(token), 'created': date.today().isoformat(),
                           'details': bool(details), 'sources': sorted(sources) or None,
                           'last_read': None})
        self.log('calendar_feed_created', 'A new subscription link; any earlier one stops '
                 'working' + (' (with details)' if details else ''), category='auth',
                 level='warning')
        return token

    def end_feed(self):
        if self.feed():
            self._put('feed', None)
            self.log('calendar_feed_revoked', 'The subscription link was turned off',
                     category='auth')

    def feed_for(self, token):
        """The feed settings when `token` is the current one, else None
        (compared in constant time)."""
        feed = self.feed()
        if not feed or not isinstance(token, str) or not _TOKEN.match(token):
            return None
        return feed if hmac.compare_digest(_digest(token), feed['hash']) else None

    def _mark_read(self, feed):
        now = datetime.now(timezone.utc)
        last = feed.get('last_read')
        if last and now - datetime.fromisoformat(last) < FEED_READ_EVERY:
            return
        feed['last_read'] = now.replace(microsecond=0).isoformat()
        self._put('feed', feed)

    # --- Collecting events ------------------------------------------------- #

    def sources(self):
        """The enabled `calendar_events` providers: [{'id', 'name', 'module_id'}]."""
        out = []
        for cap in self.core.module_manager.find_capabilities(CAPABILITY):
            source_id = cap.get('id') or cap.get('module_id')
            out.append({'id': source_id, 'name': cap.get('name') or cap.get('module_name'),
                        'module_id': cap.get('module_id'), 'action': cap['action']})
        return out

    def collect(self, first, last, only=None):
        """(events between `first` and `last`, names of the sources that failed),
        sorted by day. `only` limits it to some source ids."""
        events, failed = [], []
        home = self._home()
        customers = self.customers()
        for source in self.sources():
            if only and source['id'] not in only:
                continue
            try:
                raw = source['action'](date_from=first, date_to=last) or []
            except Exception:
                self.logger.exception('Calendar source %s failed', source['id'])
                failed.append(source['name'])
                continue
            for item in raw:
                customer = customers.get(item.get('customer_id')) if isinstance(item, dict) \
                    else None
                if customer and not item.get('tz'):
                    # A time without a zone, about a customer: the customer's time.
                    item = dict(item, tz=customer['timezone'], zone_label=customer['name'])
                event = ev.clean_event(item, source['id'], source['name'], home)
                if event is None:
                    self.logger.warning('Calendar source %s gave an event that cannot be '
                                        'used', source['id'])
                elif ev.overlaps(event, first, last):
                    events.append(event)
        events.sort(key=ev.sort_key)
        return events, failed

    def events_between(self, date_from, date_to):
        """Registry function: the events of a period, as plain values."""
        events, _failed = self.collect(date_from, date_to)
        def plain(e):
            return dict(e, start=e['start'].isoformat(), end=e['end'].isoformat(),
                        start_at=e['start_at'].isoformat() if e['start_at'] else None,
                        end_at=e['end_at'].isoformat() if e['end_at'] else None)
        return {'data': [plain(e) for e in events]}

    # --- Its own source: invoices due (core data) ----------------------------- #

    def get_capabilities(self):
        return [{'type': CAPABILITY, 'id': 'invoices.due', 'name': 'Invoices due',
                 'action': self.invoices_due}]

    def invoices_due(self, date_from, date_to, today=None):
        """The due date of each issued invoice not paid yet: overdue in red,
        due within a week in amber. The title names the invoice number only."""
        today = today or date.today()
        out = []
        for status in ('issued', 'pending'):
            for inv in self.core.invoice_service.get_all(status=status):
                due = inv.due_date
                if not due or not date_from <= due <= date_to:
                    continue
                level = ('danger' if due < today
                         else 'warning' if (due - today).days <= 7 else 'info')
                out.append({'id': f'invoice:{inv.id}', 'title': f'Invoice {inv.invoice_number} due',
                            'start': due, 'kind': 'due', 'level': level,
                            'customer_id': inv.customer_id,
                            'url': f'/view/{inv.id}',
                            'details': 'Overdue: not marked paid.' if due < today
                            else 'Not marked paid yet.'})
        return out

    def get_functions(self):
        from contaautonomo.core.functions import Function, Param
        return [Function(
            'calendar.events_between', self.events_between,
            'Dated events of the enabled modules (tax deadlines, payments, renewals) '
            'between two days.',
            params=(Param('date_from', 'date', 'First day', required=True),
                    Param('date_to', 'date', 'Last day', required=True)),
            returns='{"data": [event]}; event: uid, source, source_name, title, start, end '
                    '(dates in the owner\'s time zone), start_at, end_at (ISO 8601 with offset, '
                    'or None all day), zone, kind, level, url, details')]

    # --- Routes ------------------------------------------------------------- #

    @staticmethod
    def _month_arg(value, today):
        try:
            year, month = (int(part) for part in (value or '').split('-'))
        except ValueError:
            return today.year, today.month
        if 2000 <= year <= 2100 and 1 <= month <= 12:
            return year, month
        return today.year, today.month

    def _chosen_sources(self, sources):
        """The source ids ticked in the filter; all when none is."""
        ids = {s['id'] for s in sources}
        chosen = {s for s in request.args.getlist('source') if s in ids}
        return chosen or ids

    def register_routes(self, app):
        bp = Blueprint('calendar', __name__, template_folder='templates',
                       url_prefix='/calendar')
        login_required = self.core.login_required
        module = self

        @bp.route('/')
        @login_required
        def calendar_index():
            zones = module.zones()
            home = module._home()
            now = datetime.now(timezone.utc)
            today = now.astimezone(home).date()
            year, month = module._month_arg(request.args.get('month'), today)
            weeks = ev.month_weeks(year, month)
            sources = module.sources()
            chosen = module._chosen_sources(sources)
            events, failed = module.collect(weeks[0][0], weeks[-1][-1], only=chosen)
            days = [d for week in weeks for d in week]
            in_month = [e for e in events
                        if ev.overlaps(e, date(year, month, 1),
                                       date(*ev.shift_month(year, month, 1), 1)
                                       - timedelta(days=1))]
            return render_template(
                'calendar_index.html', year=year, month=month, today=today,
                month_name=date(year, month, 1).strftime('%B %Y'), weeks=weeks,
                by_day=ev.by_day(events, days), events=in_month, sources=sources,
                chosen=chosen, all_chosen=len(chosen) == len(sources), failed=failed,
                clocks=ev.clocks(now, home, zones['extra']),
                customer_clocks=module.customer_clocks(now, zones, module.customers()),
                times={e['uid']: ev.times(e, home, zones['extra']) for e in events},
                prev='%04d-%02d' % ev.shift_month(year, month, -1),
                next='%04d-%02d' % ev.shift_month(year, month, 1),
                export_from=today - timedelta(days=EXPORT_BACK_DAYS),
                export_to=today + timedelta(days=EXPORT_AHEAD_DAYS),
                feed=module.feed())

        @bp.route('/export.ics')
        @login_required
        def calendar_export():
            """The events of a period (default: a month back to a year ahead)
            as an .ics file to import into another calendar."""
            today = date.today()
            try:
                first = date.fromisoformat(request.args.get('date_from') or '')
            except ValueError:
                first = today - timedelta(days=EXPORT_BACK_DAYS)
            try:
                last = date.fromisoformat(request.args.get('date_to') or '')
            except ValueError:
                last = today + timedelta(days=EXPORT_AHEAD_DAYS)
            if last < first or (last - first).days > 3 * 366:
                return Response('Choose a period of at most three years.', status=400,
                                mimetype='text/plain')
            sources = module.sources()
            events, _failed = module.collect(first, last, only=module._chosen_sources(sources))
            body = ev.to_ics(events, 'ContaAutonomo', base_url=request.url_root,
                             home_zone=module.zones()['home'])
            module.log('calendar_exported', f'{len(events)} events, {first} to {last}',
                       category='system')
            return Response(body, mimetype='text/calendar',
                            headers={'Content-Disposition':
                                     f'attachment; filename=contaautonomo_{first:%Y%m%d}_'
                                     f'{last:%Y%m%d}.ics'})

        @bp.route('/feed/new', methods=['POST'])
        @login_required
        def calendar_feed_new():
            """Make (or renew) the subscription link and show it once."""
            sources = module.sources()
            ids = {s['id'] for s in sources}
            chosen = [s for s in request.form.getlist('source') if s in ids]
            token = module.new_feed(request.form.get('details') == '1', chosen)
            link = url_for('calendar.calendar_feed', token=token, _external=True)
            response = Response(render_template('calendar_feed_created.html', link=link,
                                                details=request.form.get('details') == '1'))
            response.headers['Cache-Control'] = 'no-store'
            return response

        @bp.route('/feed/off', methods=['POST'])
        @login_required
        def calendar_feed_off():
            module.end_feed()
            return redirect(url_for('calendar.calendar_index') + '#subscribe')

        def _feed(token):
            """The events a calendar reads through the subscription link: no
            login (the token is the key), titles and dates unless the owner
            allowed the details. Unknown tokens get 404."""
            feed = module.feed_for(token)
            if feed is None:   # a plain 404: the app's handler would redirect to a login
                return Response('Not found', status=404, mimetype='text/plain')
            today = date.today()
            first = today - timedelta(days=EXPORT_BACK_DAYS)
            last = today + timedelta(days=EXPORT_AHEAD_DAYS)
            events, _failed = module.collect(first, last, only=set(feed.get('sources') or []))
            body = ev.to_ics(events, 'ContaAutonomo', base_url=request.url_root,
                             with_details=bool(feed.get('details')),
                             home_zone=module.zones()['home'])
            module._mark_read(feed)
            response = Response(body, mimetype='text/calendar')
            response.headers['Cache-Control'] = f'private, max-age={FEED_CACHE_SECONDS}'
            response.headers['X-Robots-Tag'] = 'noindex, nofollow'
            response.headers['Referrer-Policy'] = 'no-referrer'
            return response

        from contaautonomo.app import limiter
        feed_view = limiter.limit(FEED_LIMIT)(_feed) if limiter else _feed
        bp.add_url_rule('/feed/<token>.ics', 'calendar_feed', feed_view)

        app.register_blueprint(bp)
