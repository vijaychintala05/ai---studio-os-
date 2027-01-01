"""Fictional custom record source retention, exercising the existing history policy."""
import pytest
from sqlalchemy import delete, select
from studioos import chat_sources, data_workspace as dw
from studioos.context_manager import context_for_model
from studioos.db import ChatMessage, FlexibleRecord, ProjectMember, SessionLocal
from tests.test_chat_sources import _chat, _history, NOTICE
from tests.test_data_workspace import _workspace, world
from tests.test_data_workspace_ontology import _add_type

@pytest.mark.parametrize("aggregate", [False,True])
def test_custom_record_history_rechecks_membership(world, monkeypatch, aggregate):
    monkeypatch.setenv("STUDIOOS_CHAT_V2","true")
    mine, other = world
    with SessionLocal() as db:
        _add_type(db, "fict_check", [{"name":"topic","type":"text","required":False}])
        db.add(FlexibleRecord(record_type="fict_check",project_id=mine,data={"topic":"Fictional allowed check"}))
        db.add(FlexibleRecord(record_type="fict_check",project_id=other,data={"topic":"Fictional unrelated check"}))
        db.commit()
    ws = _workspace("site.dw")
    sql = "SELECT COUNT(*) FROM record_fict_check" if aggregate else "SELECT project_id, topic FROM record_fict_check"
    try:
        got = dw.query(ws,sql)
        assert got["rows"] == ([[1]] if aggregate else [[mine,"Fictional allowed check"]])
        sink={}
        chat_sources.note_tool(sink,ws,"query",{"sql":sql},got)
    finally:
        ws.close()
    with SessionLocal() as db:
        user, session, rows = _chat(db,"site.dw",set())
        scope = chat_sources.current_scope(db,user)
        chat_sources.record_sources(db,rows["a"],sink.get("sources",set()),scope)
        db.commit()
        assert _history(db,user,session.id)[rows["a"]]["content"] == "Fictional answer using sources."
        assert rows["a"] in {m["id"] for m in context_for_model(db,session,user.id,"scope-x")["recent_messages"]}
        db.execute(delete(ProjectMember).where(ProjectMember.user_id==user.id))
        db.commit()
        assert _history(db,user,session.id)[rows["a"]]["content"] == NOTICE
        assert rows["a"] not in {m["id"] for m in context_for_model(db,session,user.id,"scope-x")["recent_messages"]}
        assert db.get(ChatMessage,rows["a"]).content == "Fictional answer using sources."
        assert _history(db,user,session.id)[rows["old"]]["content"] == "Fictional old answer, no sources recorded."
        assert sink["sources"] == ({("project",0,"scope")} if aggregate else {("project",mine,"")})
