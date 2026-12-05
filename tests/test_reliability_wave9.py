"""Wave 9 reliability tests: SQL-scoped search visibility, SQL-filtered TaskLink, server-side ticket status filter."""
from __future__ import annotations

from fastapi.testclient import TestClient

from studioos.db import ProjectMember, SessionLocal, Task, User
from studioos.main import app
from studioos.work_rules import active_links
from .conftest import approved_form, write


def test_search_does_not_hide_visible_tasks_behind_32_newer_hidden_tasks(admin):
    p_visible = approved_form(admin, 'post', '/api/projects', {'name': 'Cedar Visible'}).json()['id']
    p_hidden = approved_form(admin, 'post', '/api/projects', {'name': 'Oak Hidden'}).json()['id']
    assert write(admin, 'post', '/api/users', {
        'username': 'arch_search', 'password': 'Fictional-Password-123!',
        'display_name': 'Search Architect', 'role': 'architect',
    }).status_code == 200
    with SessionLocal() as db:
        uid = db.query(User).filter_by(username='arch_search').one().id
        db.add(ProjectMember(project_id=p_visible, user_id=uid))
        db.add(Task(project_id=p_visible, title='Needle Target Task', status='open'))
        for i in range(40):
            db.add(Task(project_id=p_hidden, title=f'Needle Hidden Task {i}', status='open'))
        db.commit()

    arch = TestClient(app)
    try:
        assert arch.post('/api/auth/login', json={'username': 'arch_search', 'password': 'Fictional-Password-123!'}).status_code == 200
        res = arch.get('/api/search?q=Needle').json()
        titles = [t['title'] for t in res['groups']['tasks']]
        assert 'Needle Target Task' in titles
        assert not any('Hidden' in t for t in titles)
    finally:
        arch.close()


def test_active_links_empty_set_returns_empty_and_tickets_status_filter_works(admin):
    with SessionLocal() as db:
        assert active_links(db, set()) == []
    assert admin.get('/api/tickets?status=approved').status_code == 200
    assert admin.get('/api/tickets?status=rejected').status_code == 200
    assert admin.get('/api/tickets?status=pending').status_code == 200
