"""Sensy knows who a message names and what is still open for them. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos import agent_drafts, agent_people
from studioos.db import Project, SessionLocal, Task, User
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)
from tests.test_v018_time_app import staff


def _person(admin, username, display_name, role='site_engineer'):
    staff(admin, username, role)
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == username)).display_name = display_name
        db.commit()


def _task(title, assignee, **more):
    with SessionLocal() as db:
        project = db.scalar(select(Project).where(Project.name == 'Fictional Lake House'))
        task = Task(project_id=project.id, title=title, assignee=assignee, **{'status': 'open', **more})
        db.add(task)
        db.commit()
        return task.id, task.assignee_id


def _find(username, message):
    with SessionLocal() as db:
        return agent_people.find(db, db.scalar(select(User).where(User.username == username)), message)


def test_a_task_points_at_the_account_its_assignee_names(admin, world):  # noqa: F811
    _person(admin, 'magana.fx', 'Magana Fictkumar')
    with SessionLocal() as db:
        ident = db.scalar(select(User.id).where(User.username == 'magana.fx'))
    task_id, linked = _task('Fictional shutters', ' magana fictkumar ')
    assert linked == ident
    with SessionLocal() as db:
        db.get(Task, task_id).assignee = 'Somebody Else'
        db.commit()
        assert db.get(Task, task_id).assignee_id is None


def test_a_first_name_finds_the_employee_and_only_open_tasks(admin, world):  # noqa: F811
    _person(admin, 'magana.fx', 'Magana Fictkumar')
    _task('Fictional shutters', 'Magana Fictkumar')
    _task('Fictional old job', 'Magana Fictkumar', status='done')
    for message in ('Magana task is done', "Magana's task is complete", 'magana bhai ka task ho gaya'):
        found = _find('admin', message)
        assert [p['name'] for p in found] == ['Magana Fictkumar'], message
        assert found[0]['employee'] is True and found[0]['role'] == 'site engineer'
        assert [t['title'] for t in found[0]['open_tasks']] == ['Fictional shutters']


def test_two_people_with_the_same_first_name_are_both_given(admin, world):  # noqa: F811
    _person(admin, 'magana.one', 'Magana Fictone')
    _person(admin, 'magana.two', 'Magana Fictwo')
    assert len(_find('admin', 'Magana task is done')) == 2


def test_another_role_is_not_told_the_account_or_hidden_tasks(admin, world):  # noqa: F811
    _person(admin, 'magana.fx', 'Magana Fictkumar')
    with SessionLocal() as db:
        hidden = db.scalar(select(Project).where(Project.name == 'Fictional Hill Office'))
        db.add(Task(project_id=hidden.id, title='Fictional hidden job', assignee='Magana Fictkumar', status='open'))
        db.commit()
    _task('Fictional shutters', 'Magana Fictkumar')
    found = _find('site.dw', 'Magana task is done')
    assert [t['title'] for t in found[0]['open_tasks']] == ['Fictional shutters']
    assert 'role' not in found[0] and 'employee' not in found[0]


def test_everyday_words_are_not_read_as_names(admin, world):  # noqa: F811
    assert _find('admin', 'The task is done') == []


def test_saying_a_task_is_done_opens_the_task_form():
    for message in ('Magana task is done', 'Magana ka task ho gaya'):
        assert agent_drafts.forms_asked_for(message) == ['timer_and_work_propose'], message
