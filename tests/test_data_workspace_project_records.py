"""The AI's private copy holds a project's milestones, drawings, RFIs and quantities, for that project's people only. Fictional data."""
from studioos import data_workspace as dw
from studioos.db import SessionLocal
from studioos.work_mgmt_models import BoqItem, DrawingRevision, ProjectMilestone, ProjectRfi
from tests.test_data_workspace import _rows, _workspace, world  # noqa: F401  (fixture)

NAMES = ('milestones', 'drawings', 'rfis', 'boq_items')


def _add():
    ws = _workspace('site.dw')
    try:
        mine = [r[0] for r in dw.query(ws, 'SELECT id FROM projects')['rows']]
    finally:
        ws.close()
    ws = _workspace('admin')
    try:
        every = [r[0] for r in dw.query(ws, 'SELECT id FROM projects')['rows']]
    finally:
        ws.close()
    other = [p for p in every if p not in mine][0]
    with SessionLocal() as db:
        for pid in (mine[0], other):
            db.add_all([ProjectMilestone(project_id=pid, title='Fictional handover', target_date='2030-02-01'),
                        DrawingRevision(project_id=pid, drawing_no='FIC-101', title='Fictional ceiling plan'),
                        ProjectRfi(project_id=pid, rfi_no='RFI-FIC-1', title='Fictional laminate shade'),
                        BoqItem(project_id=pid, item_code='FIC-1', description='Fictional flooring', planned_qty=100,
                                completed_qty=40, rate_paise=12300)])
        db.commit()
    return mine[0], other


def test_project_records_are_copied_only_for_the_persons_projects(world):  # noqa: F811
    mine, other = _add()
    for username, projects in (('admin', {mine, other}), ('site.dw', {mine})):
        ws = _workspace(username)
        try:
            for name in NAMES:
                found = {r[0] for r in dw.query(ws, f'SELECT project_id FROM {name}')['rows']}
                assert found == projects, (username, name)
        finally:
            ws.close()


def test_the_boq_rate_is_only_for_rate_roles(world):  # noqa: F811
    _add()
    ws = _workspace('site.dw')
    try:
        assert 'rate_paise' not in str(next(t for t in dw.describe(ws) if t['table'] == 'boq_items'))
    finally:
        ws.close()


def test_an_answer_from_these_records_is_tied_to_its_project(world):  # noqa: F811
    """So a person who leaves the project can no longer read the answer in their old chat."""
    from studioos import chat_sources
    mine, _other = _add()
    ws = _workspace('site.dw')
    try:
        for name in NAMES:
            sql, sink = f'SELECT project_id FROM {name}', {}
            chat_sources.note_tool(sink, ws, 'query', {'sql': sql}, dw.query(ws, sql))
            assert ('project', mine) in {(kind, ident) for kind, ident, _ in sink.get('sources', ())}, name
    finally:
        ws.close()
