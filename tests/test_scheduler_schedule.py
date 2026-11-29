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
