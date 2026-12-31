"""The wider data copy keeps the screens' access rules. Fictional data only."""
from __future__ import annotations

from sqlalchemy import select

from studioos.agent_prompt import tables_note
from studioos.attendance_models import CheckIn
from studioos.db import Party, Project, SessionLocal, Task, TaskComment, User, now
from studioos.projectchat import ProjectChatMessage
from tests.test_data_workspace import _rows, _workspace, world  # noqa: F401  (fixture and fictional data)


def _column(ws, table, name):
    return [row[list(ws.tables[table]).index(name)] for row in _rows(ws, table)]


def _add(db):
    projects = {p.name: p for p in db.scalars(select(Project))}
    writer = db.scalar(select(User).where(User.username == 'manager.dw'))
    lake, hill = projects['Fictional Lake House'], projects['Fictional Hill Office']
    lake.location, hill.location = 'Fictional Lane', 'Fictional Ridge'
    lake.contract_value_paise = 5_000_00
    for project in (lake, hill):
        task = db.scalar(select(Task).where(Task.project_id == project.id))
        task.checklist = [{'text': f'{project.name} item'}]
        db.add(TaskComment(task_id=task.id, author_name='Fict Author', body=f'{project.name} comment'))
        db.add(ProjectChatMessage(project_id=project.id, user_id=writer.id, author='Fict Author', body=f'{project.name} chat'))
    for user in db.scalars(select(User).where(User.username.in_(['site.dw', 'manager.dw']))):
        db.add(CheckIn(user_id=user.id, work_date='2026-11-18', request_key=f'fict-{user.id}', tapped_at=now(),
                       in_office=True))
    db.scalar(select(Party).where(Party.name == 'Fictional Client Mehta')).phone = '9000000000'
    db.commit()


def test_a_site_engineer_gets_only_their_own_project_and_check_ins(world):  # noqa: F811
    with SessionLocal() as db:
        _add(db)
    ws = _workspace('site.dw')
    try:
        assert _column(ws, 'projects', 'location') == ['Fictional Lane']
        assert _column(ws, 'task_comments', 'comment') == ['Fictional Lake House comment']
        assert _column(ws, 'project_chat', 'message') == ['Fictional Lake House chat']
        assert _column(ws, 'attendance', 'state') == ['waiting']
        assert 'contract_value_paise' not in ws.tables['projects']
        assert 'phone' not in ws.tables['parties']
        for money in ('quotations', 'purchase_orders', 'credit_notes', 'expenses', 'client_messages'):
            assert money not in ws.tables
    finally:
        ws.close()


def test_a_manager_sees_money_contacts_and_everyone_who_checked_in(world):  # noqa: F811
    with SessionLocal() as db:
        _add(db)
    ws = _workspace('manager.dw')
    try:
        assert 500000 in _column(ws, 'projects', 'contract_value_paise')
        assert '9000000000' in _column(ws, 'parties', 'phone')
        assert len(_rows(ws, 'attendance')) == 2
        for table in ('quotations', 'purchase_orders', 'credit_notes', 'client_advances', 'write_offs', 'expenses'):
            assert table in ws.tables
    finally:
        ws.close()


def test_the_extra_columns_are_named_only_when_asked_about(world):  # noqa: F811
    ws = _workspace('manager.dw')
    try:
        plain = tables_note(ws, 'Which tasks are open?')
        assert 'quotations' not in plain and 'checklist' not in plain and 'tasks' in plain
        asked = tables_note(ws, 'Which quotations are waiting, and what is the site location?')
        assert 'quotations' in asked and 'location' in asked
        assert 'client_messages' in tables_note(ws, 'What did the client say about the kitchen?')
        # A request that only mentions a client stays as small as any other.
        assert tables_note(ws, 'Lake House client wants a teak railing.') == plain
    finally:
        ws.close()


def test_messages_of_a_deleted_project_are_hidden_from_everyone(world):  # noqa: F811
    """Their screens answer "not found" for a deleted project, also to the Admin."""
    from studioos.client_portal_models import ClientChatMessage
    with SessionLocal() as db:
        _add(db)
        for project in db.scalars(select(Project)):
            db.add(ClientChatMessage(project_id=project.id, sender_kind='client', author='Fict Client', body=f'{project.name} asks'))
        db.commit()
    ws = _workspace('admin')
    try:
        assert set(_column(ws, 'project_chat', 'message')) == {'Fictional Lake House chat', 'Fictional Hill Office chat'}
        assert 'Fictional Hill Office asks' in _column(ws, 'client_messages', 'message')
        assert set(_column(ws, 'client_messages', 'from_side')) == {'client'}
    finally:
        ws.close()
    with SessionLocal() as db:
        db.scalar(select(Project).where(Project.name == 'Fictional Hill Office')).deleted_at = now()
        db.commit()
    ws = _workspace('admin')
    try:
        assert _column(ws, 'project_chat', 'message') == ['Fictional Lake House chat']
        assert 'Fictional Hill Office asks' not in _column(ws, 'client_messages', 'message')
    finally:
        ws.close()
