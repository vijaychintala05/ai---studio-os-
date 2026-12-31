"""Telugu questions and names, the lines inside orders and invoices, and reading stored files. Fictional data only."""
from __future__ import annotations

import pytest
from sqlalchemy import select

from studioos import agent_files, agent_people, agent_screens as screens
from studioos.db import SessionLocal, Task, User
from studioos.name_match import normalize, phonetic
from tests.test_data_workspace import _workspace, world  # noqa: F401  (world is a fixture)


@pytest.mark.parametrize('telugu, latin', [('మగన', 'Magana'), ('రవి కుమార్', 'Ravi Kumar'), ('లక్ష్మి', 'Lakshmi'),
                                           ('విజయ్', 'Vijay'), ('సురేష్', 'Suresh'), ('ప్రియ', 'Priya')])
def test_a_telugu_name_sounds_like_the_name_in_the_app(telugu, latin):
    assert phonetic(telugu) == phonetic(latin) and normalize(telugu)


def test_a_telugu_message_finds_the_person_and_their_task(admin, world):  # noqa: F811
    with SessionLocal() as db:
        task = db.scalar(select(Task).where(Task.title == 'Fictional hidden task'))
        task.assignee = 'Magana'
        db.commit()
        owner = db.scalar(select(User).where(User.role == 'admin'))
        for message in ('మగన పని అయిపోయింది', 'మగనకి ఎన్ని పనులు ఉన్నాయి?', 'magana pani ayipoyindi'):
            found = agent_people.find(db, owner, message)
            assert found and found[0]['name'] == 'Magana', message


# Questions as typed in Telugu, in its script and in English letters.
QUESTIONS = [
    ('టీమ్ లో ఎవరెవరు ఉన్నారు?', 'people'), ('ఈ నెలలో ఎవరు సెలవులో ఉన్నారు?', 'team_leave'),
    ('పండుగ సెలవులు ఎప్పుడు?', 'work_calendar'), ('కొత్త ప్రకటన ఏంటి?', 'announcements'),
    ('నా అప్రూవల్ కోసం ఏమి పెండింగ్ ఉంది?', 'approvals'), ('సైట్ తనిఖీలో ఏమి రాశారు?', 'site'),
    ('స్టాక్ ఎంత ఉంది?', 'stock'), ('పర్చేజ్ ఆర్డర్లు చూపించు', 'purchase_orders'), ('బిల్లు ఎంత బాకీ ఉంది?', 'bills'),
    ('లాభం ఎంత వచ్చింది?', 'profit_loss'), ('stock entha undi', 'stock'), ('site lo workers entha mandi', 'site'),
    ('purchase orders chupinchu', 'purchase_orders'),
]


@pytest.mark.parametrize('question, screen', QUESTIONS)
def test_telugu_questions_offer_the_right_screen(question, screen):
    assert screen in screens.screen_names(question)


def test_telugu_search_and_file_words_are_understood():
    assert screens.asks_to_find('టేకు గురించి వెతుకు') and screens.asks_to_find('teak gurinchi vetuku')
    assert agent_files.asks_about_files('ఆ డ్రాయింగ్ లో ఏముంది?') and not agent_files.asks_about_files('Which tasks are open?')


def test_lines_follow_the_record_they_belong_to(admin, world):  # noqa: F811
    money = ('invoice_lines', 'quote_lines', 'order_lines', 'bill_lines', 'expense_lines', 'supplier_credits', 'order_bills')
    ws = _workspace('site.dw')
    try:
        assert not set(money) & set(ws.tables)
    finally:
        ws.close()
    ws = _workspace('accounts.dw')
    try:
        assert set(money) <= set(ws.tables)
    finally:
        ws.close()


def _add_file(db, name, project_id):
    from studioos.db import Document
    document = Document(project_id=project_id, name=name, relative_path=f'nas/{project_id}/{name}', size_bytes=10)
    db.add(document)
    db.commit()
    return document.id


def test_files_are_read_only_as_the_person_may_download_them(admin, world, monkeypatch):  # noqa: F811
    open_id, hidden_id = world
    with SessionLocal() as db:
        mine = _add_file(db, 'fictional-spec.txt', open_id)
        theirs = _add_file(db, 'fictional-secret.txt', hidden_id)
        site = db.scalar(select(User).where(User.username == 'site.dw'))
        # A file only indexed from the NAS is never opened, even for someone who may see its project.
        assert 'cannot be read' in agent_files.read_files(db, site, {'document_id': mine}, {})['error']
        assert 'cannot open' in agent_files.read_files(db, site, {'document_id': theirs}, {})['error']
        monkeypatch.setattr(agent_files, '_words_of', lambda _db, d: f'Fictional teak railing in {d.name}')
        sink: dict = {}
        out = agent_files.read_files(db, site, {'words': 'teak railing'}, sink)
        assert [f['id'] for f in out['found']] == [mine]
        assert ('project', open_id, '') in sink['sources']


def test_the_words_of_a_pdf_are_read(tmp_path):
    from reportlab.pdfgen import canvas
    path = tmp_path / 'fictional.pdf'
    page = canvas.Canvas(str(path))
    page.drawString(72, 720, 'Fictional teak railing 900 high')
    page.save()
    assert 'teak railing' in agent_files._pdf_words(str(path))
