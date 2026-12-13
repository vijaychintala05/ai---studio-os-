"""The AI's map of the business comes from the taxonomy and ontology sources, never from copies typed by hand.
Fictional data only."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import select

from studioos import data_workspace as dw
from studioos.db import FlexibleRecord, Project, RecordType, SessionLocal, User
from tests.test_data_workspace import world  # noqa: F401  (fixture and fictional data)


def _workspace(username):
    with SessionLocal() as db:
        return dw.build(db, db.scalar(select(User).where(User.username == username)))


def _described(ws):
    return {entry['table']: entry for entry in dw.describe(ws)}


def _column(entry, name):
    return next(c for c in entry['columns'] if c['name'] == name)


def _values(entry, name):
    return {v['value'] for v in _column(entry, name)['values']}


def test_governed_values_equal_their_source_constants(world):  # noqa: F811
    from studioos.roles import ALL_ROLES
    from studioos.task_panel import ACCEPTED_PRIORITIES, VALID_STATUSES
    from studioos.time_rules_core import ENTRY_STATUSES
    from studioos.work_mgmt_routes import LEAVE_KINDS
    ws = _workspace('admin')
    try:
        d = _described(ws)
        assert _values(d['tasks'], 'status') == set(VALID_STATUSES)
        assert _values(d['tasks'], 'priority') == set(ACCEPTED_PRIORITIES)
        assert _values(d['time_entries'], 'status') == set(ENTRY_STATUSES)
        assert _values(d['work_leave'], 'kind') == set(LEAVE_KINDS)
        assert _values(d['staff'], 'role') == set(ALL_ROLES)
        labels = {v['value']: v['label'] for v in _column(d['tasks'], 'status')['values']}
        assert labels['in_progress'] == 'In progress'
    finally:
        ws.close()


def test_finished_means_what_the_rule_in_code_says_and_no_status_list_is_typed_in_a_meaning(world):  # noqa: F811
    from studioos.work_rules_core import CLOSED_TASK_STATUSES
    ws = _workspace('admin')
    try:
        facts = ' '.join(_described(ws)['tasks']['facts'])
        assert all(status in facts for status in CLOSED_TASK_STATUSES)
    finally:
        ws.close()
    for spec in dw.TABLES:
        assert 'draft, submitted' not in spec.meaning and 'done, closed' not in spec.meaning, spec.name


def test_vocabulary_equals_the_ontology_context_for_that_person(world):  # noqa: F811
    from studioos.access import visible_project_ids
    from studioos.ontology_context import build_ai_context
    for username in ('admin', 'site.dw'):
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == username))
            context = build_ai_context(db, user, visible_project_ids(db, user))
            ws = dw.build(db, user)
        try:
            expected = {k: list(context[k]) for k in dw.VOCABULARY_KEYS if context.get(k)}
            assert {k: v for k, v in ws.vocabulary.items() if k != 'custom_form_fields'} == expected, username
            assert ws.vocabulary['file_categories'], username
        finally:
            ws.close()
    site = _workspace('site.dw')
    try:
        assert 'expense_categories' not in site.vocabulary     # expense categories are for money roles
    finally:
        site.close()


def _add_type(db, key, fields, **options):
    db.add(RecordType(key=key, title=key.replace('_', ' '), status='active', design={'runtime_fields': fields, **options}))


def _project_id(db, name):
    return db.scalar(select(Project.id).where(Project.name == name))


def test_custom_record_types_are_tables_with_the_screens_access_rules(world):  # noqa: F811
    fields = [{'name': 'topic', 'type': 'text', 'required': False, 'meaning': 'Topic of the note'},
              {'name': 'quoted_amount', 'type': 'money', 'required': False, 'meaning': 'Quoted amount'},
              {'name': 'kind', 'type': 'enum', 'options': ['plumbing', 'tiles'], 'required': False, 'meaning': 'Kind'}]
    with SessionLocal() as db:
        _add_type(db, 'fict_site_note', fields)
        open_id, hidden_id = _project_id(db, 'Fictional Lake House'), _project_id(db, 'Fictional Hill Office')
        for project_id, topic in ((open_id, 'visible note'), (hidden_id, 'hidden note'), (None, 'company note')):
            db.add(FlexibleRecord(record_type='fict_site_note', project_id=project_id,
                                  data={'topic': topic, 'quoted_amount': '1200.00', 'kind': 'tiles'}))
        db.commit()
    site = _workspace('site.dw')
    try:
        assert 'record_fict_site_note' in site.tables
        rows = dw.query(site, 'SELECT topic FROM record_fict_site_note')['rows']
        assert rows == [['visible note']]                       # not the hidden project, not company-wide
        assert 'quoted_amount' not in site.tables['record_fict_site_note']      # money is for finance roles
        entry = _described(site)['record_fict_site_note']
        assert _values(entry, 'kind') == {'plumbing', 'tiles'}
    finally:
        site.close()
    admin_ws = _workspace('admin')
    try:
        topics = {r[0] for r in dw.query(admin_ws, 'SELECT topic FROM record_fict_site_note')['rows']}
        assert topics == {'visible note', 'hidden note', 'company note'}
        assert 'quoted_amount' in admin_ws.tables['record_fict_site_note']
    finally:
        admin_ws.close()


def test_unsafe_record_names_are_skipped_and_sql_keywords_are_quoted(world):  # noqa: F811
    with SessionLocal() as db:
        _add_type(db, 'fict_keywords', [{'name': 'order', 'type': 'text', 'meaning': 'Order'},
                                        {'name': 'group', 'type': 'text', 'meaning': 'Group'},
                                        {'name': 'bad name', 'type': 'text', 'meaning': 'Never copied'},
                                        {'name': 'x"; DROP TABLE tasks; --', 'type': 'text', 'meaning': 'Never copied'},
                                        {'name': 'id', 'type': 'text', 'meaning': 'Clashes with the record number'}])
        _add_type(db, 'Bad-Key;drop', [{'name': 'topic', 'type': 'text', 'meaning': 'Topic'}])
        db.add(FlexibleRecord(record_type='fict_keywords', project_id=None, data={'order': 'o1', 'group': 'g1'}))
        db.commit()
    ws = _workspace('admin')
    try:
        assert ws.tables['record_fict_keywords'] == ('id', 'project_id', 'created_at', 'order', 'group')
        assert dw.query(ws, 'SELECT "order", "group" FROM record_fict_keywords')['rows'] == [['o1', 'g1']]
        assert not [t for t in ws.tables if 'bad' in t.casefold()]
        assert 'tasks' in ws.tables                                  # nothing was dropped
    finally:
        ws.close()


def test_describe_data_gives_the_agent_tables_and_the_vocabulary(world):  # noqa: F811
    from studioos import agent_tools
    from studioos.privacy_mask import Masker
    ws = _workspace('admin')
    try:
        run = agent_tools.executor(ws, Masker([]))
        names = json.loads(run('describe_data', {}))['untrusted_records']
        assert set(names['table_names']) >= {'tasks', 'projects'}
        result = json.loads(run('describe_data', {'tables': ['tasks', 'projects']}))['untrusted_records']
        assert {t['table'] for t in result['tables']} == {'tasks', 'projects'}
        assert result['vocabulary']['file_categories']
        unknown = json.loads(run('describe_data', {'tables': ['tasks', 'no_such_table']}))['untrusted_records']
        assert unknown['not_available'] == ['no_such_table']
        too_many = json.loads(run('describe_data', {'tables': ['a', 'b', 'c', 'd', 'e']}))
        assert 'error' in too_many
    finally:
        ws.close()


def test_every_workspace_table_is_documented_in_the_ontology():
    text = Path(__file__).resolve().parents[1].joinpath('ONTOLOGY.md').read_text(encoding='utf-8')
    section = text.partition('## 3c.')[2].partition('\n## ')[0]
    assert section, 'ONTOLOGY.md needs a section 3c for what the AI analyst may read'
    for spec in dw.TABLES:
        assert f'`{spec.name}`' in section, spec.name
    assert '`record_<key>`' in section


def test_retired_options_are_listed_but_marked_so_old_records_still_count(world):  # noqa: F811
    fields = [{'name': 'trade', 'type': 'enum', 'options': ['plumbing', 'tiles'], 'retired_options': ['brickwork'],
               'required': False, 'meaning': 'Trade'}]
    with SessionLocal() as db:
        _add_type(db, 'fict_trades', fields)
        db.add(FlexibleRecord(record_type='fict_trades', project_id=None, data={'trade': 'brickwork'}))
        db.commit()
    ws = _workspace('admin')
    try:
        values = {v['value']: v['retired'] for v in _column(_described(ws)['record_fict_trades'], 'trade')['values']}
        assert values == {'plumbing': False, 'tiles': False, 'brickwork': True}
        assert dw.query(ws, "SELECT COUNT(*) FROM record_fict_trades WHERE trade = 'brickwork'")['rows'] == [[1]]
    finally:
        ws.close()
