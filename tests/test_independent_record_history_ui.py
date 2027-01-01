"""Fictional access revocation through actual chat history UI; simulated AI only."""
import pytest
from sqlalchemy import delete, select
from playwright.sync_api import expect
from .check_screens_smoke import Screen, browser
from .test_chat_v2_pilot_flows import _ask, _call, _text, _login, _sources, _result_told, model, drafts
from .test_data_workspace import world, _workspace
from .test_data_workspace_ontology import _add_type
from studioos.db import FlexibleRecord
from studioos.db import SessionLocal, ProjectMember, User

@pytest.mark.parametrize("width", [360,390])
def test_custom_record_answer_hidden_after_membership_revocation(width, world, model, drafts, browser, monkeypatch):
    monkeypatch.setenv("STUDIOOS_CHAT_V2","true")
    monkeypatch.setenv("STUDIOOS_TURN_WORKER","inline")
    project, other = world
    with SessionLocal() as db:
        _add_type(db,'fict_site_note',[{'name':'topic','type':'text','required':False,'meaning':'Topic of the note'}])
        db.add(FlexibleRecord(record_type='fict_site_note', project_id=project,data={'topic':'Fictional ceiling inspection'}))
        db.add(FlexibleRecord(record_type='fict_site_note', project_id=other,data={'topic':'Fictional unrelated inspection'}))
        db.commit()
    replies, bodies = model
    replies.append(_call("query",{"sql":"SELECT project_id, topic FROM record_fict_site_note"}))
    answer="Fictional ceiling inspection is the site note."
    replies.append(_text(answer))
    site=_login("site.dw")
    try:
        out=_ask(site,"What site notes are there for my project?")
        assert answer in out["reply"],out
        assert "Fictional ceiling inspection" in _result_told(bodies[1]), _result_told(bodies[1])
        assert "Fictional unrelated inspection" not in _result_told(bodies[1])
        sid=out["session_id"]
        print("recorded sources",_sources(sid))
        options=dict(viewport={"width":width,"height":844},is_mobile=True,has_touch=True,service_workers="block")
        def show_history(ctx):
            screen=Screen(ctx,site,timeout=20000,wait_until="domcontentloaded")
            p=screen.page; screen.open_view("assistant")
            p.get_by_role("button",name="Past conversations",exact=True).tap()
            p.locator('[data-action="cx-open-session"][data-id="'+sid+'"]').tap()
            return screen,p
        with browser.new_context(**options) as ctx:
            s,p=show_history(ctx)
            expect(p.locator("#chatMessages")).to_contain_text(answer)
            assert not s.errors,s.errors
        with SessionLocal() as db:
            user=db.scalar(select(User).where(User.username=="site.dw"))
            db.execute(delete(ProjectMember).where(ProjectMember.user_id==user.id))
            db.commit()
        ws = _workspace("site.dw")
        try:
            from studioos import data_workspace as dw
            if "record_fict_site_note" in ws.tables:
                assert dw.query(ws,"SELECT topic FROM record_fict_site_note")["rows"] == []
        finally:
            ws.close()
        with browser.new_context(**options) as ctx:
            s,p=show_history(ctx)
            expect(p.locator("#chatMessages")).to_contain_text("Part of this answer used records you can no longer see, so it is hidden.")
            expect(p.locator("#chatMessages")).not_to_contain_text(answer)
            assert not s.errors,s.errors
        print(width,"actual chat history hides formerly authorized fictional custom record answer")
    finally:
        site.close()
