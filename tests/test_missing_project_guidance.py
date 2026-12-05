"""When chat names a project that does not exist, the question says how to create it first."""
from studioos.db import SessionLocal
from studioos.main import ask_missing


def test_unknown_project_name_is_explained(admin):
    with SessionLocal() as db:
        field, text = ask_missing('create_task', {'project': 'Fictional Nowhere Villa', 'title': 'x'}, db)
        assert field == 'project'
        assert 'create a project called Fictional Nowhere Villa' in text
        assert ask_missing('create_task', {}, db) == ('project', 'Which existing project is this task for?')
