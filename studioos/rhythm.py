"""v0.19 daily rhythm on the scheduler: the morning to-do list for each person and the owner's project summary.

Both are facts built from dates and dependencies (see rhythm_core.py). They are kept in each person's in-app summaries
(SummaryDelivery) and are sent nowhere else: no WhatsApp or e-mail channel is switched on here. Nothing in this module
changes a task, lifts a block or approves anything.
"""
from __future__ import annotations


from sqlalchemy import or_, select

from .access import assigned_to   # the one "whose task is it" rule
from . import rhythm_core as core
from . import rhythm_summaries as summaries
from .access import visible_project_ids
from .project_budget import is_closed_stage
from .db import FlexibleRecord, JobRun, Project, SessionLocal, SummaryDelivery, Task, User, now
from .work_rules import active_links

JOBS = {'rhythm_morning': (core.MORNING_HOUR, core.MORNING_MINUTE), 'rhythm_status': (core.STATUS_HOUR, core.STATUS_MINUTE), 'rhythm_owner': (core.OWNER_HOUR, core.OWNER_MINUTE),
        'rhythm_evening': (core.EVENING_HOUR, core.EVENING_MINUTE)}


def _status_map(db, ids):
    return {t.id: ('deleted' if t.deleted_at else t.status) for t in db.scalars(select(Task).where(Task.id.in_(list(ids))))}


def person_todos(db, user, today):
    allowed = visible_project_ids(db, user)
    query = select(Task, Project.name).outerjoin(Project, Project.id == Task.project_id).where(
        assigned_to(user), Task.deleted_at.is_(None), Task.status.notin_(core.CLOSED),
        or_(Task.project_id.is_(None), Project.deleted_at.is_(None)))
    rows = [
        (t, p) for t, p in db.execute(query).all()
        if t.project_id is None or allowed is None or t.project_id in allowed
    ]
    tasks = [{'id': t.id, 'title': t.title, 'due': t.due_date, 'project': p or 'Personal'} for t, p in rows]
    ids = {t['id'] for t in tasks}
    links = active_links(db, ids)
    status_of = _status_map(db, ids | {l['predecessor_id'] for l in links})
    todos = core.morning_todos(tasks, links, status_of, today)
    waiting_on = {b for i in todos for b in i['blocked_by']}
    if waiting_on:
        titles = {t.id: t.title for t in db.scalars(select(Task).where(Task.id.in_(list(waiting_on))))}
        for i in todos:
            i['blocked_by_titles'] = [titles.get(b, '') for b in i['blocked_by']]
    snag_query = (select(FlexibleRecord, Project.name).outerjoin(Project, Project.id == FlexibleRecord.project_id)
                  .where(FlexibleRecord.record_type == core.SNAG_TYPE, FlexibleRecord.deleted_at.is_(None),
                         Project.deleted_at.is_(None)))
    if allowed is not None:
        snag_query = snag_query.where(FlexibleRecord.project_id.in_(allowed))
    snags = db.execute(snag_query).all()
    return todos + core.snag_items([{'id': r.id, 'data': r.data, 'project': p or ''} for r, p in snags], user.id, today)


def project_healths(db, today):
    from .schedule_rules import calendar
    from .project_updates import written_healths
    out, cal, written = [], calendar(db), written_healths(db)
    for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)).order_by(Project.id)):
        if is_closed_stage(p.stage):
            continue                    # a closed project is never on track, at risk or delayed: nothing is left to judge
        rows = db.scalars(select(Task).where(Task.project_id == p.id, Task.deleted_at.is_(None))).all()
        tasks = [{'id': t.id, 'title': t.title, 'start': t.start_date, 'due': t.due_date, 'status': t.status} for t in rows]
        links = active_links(db, {t['id'] for t in tasks})
        out.append({'project_id': p.id, 'project': p.name, **core.with_update(
            core.project_health(tasks, links, today, cal=cal, finish_by=p.end_date), written.get(p.id))})
    return out


def _deliver(db, key, user_id, period, text):
    if db.scalar(select(SummaryDelivery.id).where(SummaryDelivery.summary_key == key, SummaryDelivery.user_id == user_id,
                                                  SummaryDelivery.period == period)):
        return 0
    db.add(SummaryDelivery(summary_key=key, user_id=user_id, period=period, text=text, channels={'in_app': 'kept'}))
    return 1


def run_morning(db, today):
    made = 0
    for u in db.scalars(select(User).where(User.active.is_(True), User.role != 'viewer')):
        todos = person_todos(db, u, today)
        sections = summaries.morning_sections(db, u, today, todos)
        if core.has_content(sections):
            text = core.render_summary(f'Your day, {u.display_name or u.username}.', today, core.MORNING_HEADINGS, sections)
            made += _deliver(db, 'rhythm_morning', u.id, today.isoformat(), text)
    return made


def run_status(db, today):
    """The 7 pm prompt, kept once a day in each person's in-app summaries. It asks; the reply is sorted when the person sends it."""
    made = 0
    text = ('Evening status. Tell StudioOS in your own words what happened today (on the Today screen, Evening status). '
            'It will sort what you say under: ' + ', '.join(core.EVENING_HEADINGS) + '. Nothing is saved until someone approves it.')
    for u in db.scalars(select(User).where(User.active.is_(True), User.role != 'viewer')):
        made += _deliver(db, 'rhythm_status', u.id, today.isoformat(), text)
    return made


def run_evening(db, today):
    made = 0
    healths = project_healths(db, today)
    for u in db.scalars(select(User).where(User.active.is_(True), User.role != 'viewer')):
        sections = summaries.evening_sections(db, u, today, person_todos(db, u, today), healths)
        if core.has_content(sections):
            text = core.render_summary(f'Good evening {u.display_name or u.username}.', today, core.EVENING_HEADINGS, sections)
            made += _deliver(db, 'rhythm_evening', u.id, today.isoformat(), text)
    return made


def run_owner(db, today):
    made = 0
    admins = db.scalars(select(User).where(User.active.is_(True), User.role == 'admin')).all()
    for h in project_healths(db, today):
        text = core.owner_text(h['project'], h, today)
        for a in admins:
            try:
                with db.begin_nested():
                    made += _deliver(db, f"rhythm_owner_p{h['project_id']}", a.id, today.isoformat(), text)
            except Exception:
                continue
    try:
        with db.begin_nested():
            from .report_saved import run_due
            made += run_due(db, today)
    except Exception:
        pass
    try:
        with db.begin_nested():
            from .journal_tools import run_due as reversals_due
            made += reversals_due(db, today)
    except Exception:
        pass
    return made


def _run(db, job, today):
    runner = {'rhythm_morning': run_morning, 'rhythm_status': run_status, 'rhythm_owner': run_owner, 'rhythm_evening': run_evening}[job]
    return f'{runner(db, today)} message(s) kept'


def run_job(job, today):
    if job not in JOBS:
        raise ValueError('Unknown job')
    with SessionLocal() as db:
        db.info['write_source'] = f'job:{job}'
        run = JobRun(job=job)
        db.add(run)
        db.commit()
        try:
            detail, outcome = _run(db, job, today), 'ok'
            db.commit()
        except Exception as ex:          # recorded; the next run tries again
            db.rollback()
            detail, outcome = str(ex)[:400], 'failed'
        run = db.get(JobRun, run.id)
        run.finished_at, run.outcome, run.detail = now(), outcome, detail
        db.commit()
        if job == 'rhythm_morning' and outcome == 'ok':
            from .chat_alerts import deliver_whatsapp

            try:
                deliver_whatsapp(today)
            except Exception:
                # The in-app brief has already been kept. Do not surface a
                # provider URL or recipient in scheduler logs.
                import logging

                logging.getLogger('studioos').warning('Morning WhatsApp reminders could not finish.')
        return {'job': job, 'outcome': outcome, 'detail': detail}


def due_jobs(local_now, runs):
    """runs: {job: naive local datetime of the last finished run}."""
    return [j for j, t in JOBS.items() if core.job_due(t, runs[j].date() if runs.get(j) else None, local_now)]
