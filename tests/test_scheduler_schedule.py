"""A job that wakes often and decides itself when to work reports its real
schedule to Scheduled Tasks (TaskScheduler.add_job(schedule=...))."""
from datetime import datetime

from contaautonomo.core.module_manager import TaskScheduler


def _job(sched, job_id='t.job'):
    return next(j for j in sched.get_jobs() if j['id'] == job_id)


def test_a_job_without_schedule_shows_the_scheduler_values(app, tmp_path):
    sched = TaskScheduler(app, str(tmp_path / 'lock'))
    sched.add_job('t.job', lambda: None, interval=60)
    job = _job(sched)
    assert job['schedule_label'] is None and job['last_run'] is None
    assert job['next_run']


def test_the_schedule_replaces_label_and_times(app, tmp_path):
    sched = TaskScheduler(app, str(tmp_path / 'lock'))
    last, nxt = datetime(2026, 11, 29, 15, 0), datetime(2026, 11, 29, 16, 0)
    sched.add_job('t.job', lambda: None, interval=60,
                  schedule=lambda: {'label': 'Every 60 min', 'last_run': last, 'next_run': nxt})
    job = _job(sched)
    assert job['schedule_label'] == 'Every 60 min'
    assert job['last_run'] == last.isoformat() and job['next_run'] == nxt.isoformat()


def test_a_schedule_may_give_only_some_values(app, tmp_path):
    sched = TaskScheduler(app, str(tmp_path / 'lock'))
    sched.add_job('t.job', lambda: None, interval=60,
                  schedule=lambda: {'label': 'Off', 'next_run': None})
    job = _job(sched)
    assert job['schedule_label'] == 'Off' and job['next_run'] is None
    assert job['last_run'] is None                      # left as the scheduler had it


def test_a_failing_schedule_leaves_the_scheduler_values(app, tmp_path):
    def broken():
        raise RuntimeError('no database')

    sched = TaskScheduler(app, str(tmp_path / 'lock'))
    sched.add_job('t.job', lambda: None, interval=60, schedule=broken)
    job = _job(sched)
    assert job['schedule_label'] is None and job['next_run']


def test_the_page_shows_the_label(loaded_modules, client):
    sched = loaded_modules.core.scheduler
    sched.add_job('t.job', lambda: None, interval=60,
                  schedule=lambda: {'label': 'Every 60 min, 2 PDFs per run'})
    sched.add_job('t.plain', lambda: None, interval=3600)
    with client.session_transaction() as sess:
        sess['authenticated'] = True
    try:
        html = client.get('/scheduler').get_data(as_text=True)
    finally:
        sched.remove_job('t.job')
        sched.remove_job('t.plain')
    assert 'Every 60 min, 2 PDFs per run' in html
    assert 'Every 1h 0m' in html


# --- Runs stored in the database (table scheduler_run) ---------------------- #

def _stored_scheduler(app, tmp_path, name='lock'):
    from contaautonomo.web import db
    return TaskScheduler(app, str(tmp_path / name), db=db)


def _clear_runs(app):
    from sqlalchemy import text

    from contaautonomo.web import db
    with app.app_context(), db.engine.begin() as conn:
        conn.execute(text('DROP TABLE IF EXISTS scheduler_run'))


def test_another_worker_sees_the_last_run(app, tmp_path):
    _clear_runs(app)
    leader = _stored_scheduler(app, tmp_path)
    leader.add_job('t.daily', lambda: None, job_type='daily', time_str='03:00')
    leader._run_job('t.daily', leader._jobs['t.daily'])
    other = _stored_scheduler(app, tmp_path)          # a worker that runs nothing
    other.add_job('t.daily', lambda: None, job_type='daily', time_str='03:00')
    job = _job(other, 't.daily')
    assert job['last_run'] == _job(leader, 't.daily')['last_run']
    assert job['last_error'] is None and len(job['history']) == 1


def test_a_failed_run_is_stored_with_its_error(app, tmp_path):
    _clear_runs(app)

    def fails():
        raise RuntimeError('disk full')

    leader = _stored_scheduler(app, tmp_path)
    leader.add_job('t.fails', fails, interval=3600)
    leader._run_job('t.fails', leader._jobs['t.fails'])
    other = _stored_scheduler(app, tmp_path)
    other.add_job('t.fails', fails, interval=3600)
    job = _job(other, 't.fails')
    assert job['last_error'] == 'disk full'
    from datetime import datetime, timedelta
    assert job['next_run'] == (datetime.fromisoformat(job['last_run'])
                               + timedelta(seconds=3600)).isoformat()


def test_only_the_last_runs_are_kept(app, tmp_path):
    _clear_runs(app)
    sched = _stored_scheduler(app, tmp_path)
    sched.add_job('t.often', lambda: None, interval=60)
    for _ in range(TaskScheduler.RUNS_KEPT + 3):
        sched._run_job('t.often', sched._jobs['t.often'])
    other = _stored_scheduler(app, tmp_path)
    other.add_job('t.often', lambda: None, interval=60)
    assert len(_job(other, 't.often')['history']) == TaskScheduler.RUNS_KEPT


def test_a_run_is_kept_when_storing_fails(app, tmp_path, monkeypatch):
    sched = _stored_scheduler(app, tmp_path)
    monkeypatch.setattr(TaskScheduler, '_runs_table', staticmethod(
        lambda conn: (_ for _ in ()).throw(RuntimeError('locked'))))
    sched.add_job('t.job', lambda: None, interval=60)
    sched._run_job('t.job', sched._jobs['t.job'])      # does not raise
    with app.app_context():
        job = _job(sched, 't.job')
    assert job['last_run'] and len(job['history']) == 1


def test_the_page_says_not_run_yet(loaded_modules, client):
    _clear_runs(loaded_modules.core.app)
    sched = loaded_modules.core.scheduler
    sched.add_job('t.never', lambda: None, job_type='daily', time_str='03:00')
    with client.session_transaction() as sess:
        sess['authenticated'] = True
    try:
        html = client.get('/scheduler').get_data(as_text=True)
    finally:
        sched.remove_job('t.never')
    row = html[html.index('t.never'):]
    row = row[:row.index('</tr>')]
    assert 'Not run yet' in row and '✓ OK' not in row
