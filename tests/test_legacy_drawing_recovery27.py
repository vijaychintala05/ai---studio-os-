"""Fictional reproduction of old v0.30 evidence names in the current backup mirror."""
import base64, hashlib
from studioos import main, safekeeping as sk
from tests.conftest import approved_form, write
from tests.test_pilot_checklist_fixes import PNG_BYTES

def test_legacy_and_current_drawing_recover_to_empty_root(admin,tmp_path,monkeypatch):
    source=tmp_path/'source'; restored=tmp_path/'empty'; backup=tmp_path/'backup'
    source.mkdir(); restored.mkdir()
    monkeypatch.delenv('STUDIOOS_UPLOAD_DIR',raising=False)
    monkeypatch.setenv('STUDIOOS_FILES_DIR',str(source))
    monkeypatch.setattr(main,'_legacy_task_evidence_root',lambda:tmp_path/'unavailable-legacy')
    pid=approved_form(admin,'post','/api/projects',{'name':'Fictional recovery project'}).json()['id']
    tid=approved_form(admin,'post','/api/tasks',{'project_id':pid,'title':'Fictional drawings'}).json()['id']
    # v0.30.0 names: 10 hex chars, underscore, sanitized stem and allowed extension.
    legacy='0123456789_fictional_elevation_r0.pdf'
    legacybytes=b'%PDF-1.4\nfictional legacy drawing\n'
    path=source/'task_evidence'/str(tid)/legacy;path.parent.mkdir(parents=True);path.write_bytes(legacybytes)
    oldurl=f'/api/tasks/{tid}/evidence/{legacy}'
    up=write(admin,'post',f'/api/tasks/{tid}/evidence-upload',{'filename':'fictional_elevation_r1.png','base64':base64.b64encode(PNG_BYTES).decode()})
    assert up.status_code==200,up.text
    newurl=up.json()['url'];sha=up.json()['stored_name']
    assert sha==hashlib.sha256(PNG_BYTES).hexdigest()
    assert admin.get(oldurl).content==legacybytes and admin.get(newurl).content==PNG_BYTES
    submitted=write(admin,'post',f'/api/tasks/{tid}/submit-review',{'links':[{'label':'Old drawing','url':'https://example.test'+oldurl},{'label':'Current drawing','url':'https://example.test'+newurl}]})
    assert submitted.status_code==200,submitted.text
    assert write(admin,'post',f"/api/tickets/{submitted.json()['ticket_id']}/approve-and-save").is_success
    detail=admin.get(f'/api/tasks/{tid}').json()
    refs=sk.task_evidence_references([detail['links'],detail['review_history']])
    assert refs=={f'task_evidence/{tid}/{legacy}',f'task_evidence/{tid}/{sha}'}
    mirrored=sk.mirror_files(source,backup); assert not mirrored['problems'],mirrored
    check=sk.check_file_mirror(backup,refs);assert check['files_missing']==0 and check['files_damaged']==0,check
    result=sk.restore_files(backup,restored,full_root=True);assert result['ok'],result
    monkeypatch.setenv('STUDIOOS_FILES_DIR',str(restored))
    old=admin.get(oldurl);new=admin.get(newurl)
    print('mirror',mirrored,'check',check,'restore',result['restored'],'old HTTP',old.status_code,'current HTTP',new.status_code,flush=True)
    assert new.status_code==200 and new.content==PNG_BYTES
    assert old.status_code==200 and old.content==legacybytes,'Backup and restore report success yet the original legacy drawing URL is missing'

def test_legacy_mirror_refuses_missing_or_corrupt(tmp_path):
    rel='task_evidence/1/0123456789_fictional_plan.pdf'
    source=tmp_path/'source'; backup=tmp_path/'backup'
    old=source/rel;old.parent.mkdir(parents=True);old.write_bytes(b'fictional bytes')
    assert not sk.mirror_files(source,backup)['problems']
    mirrored=backup/'files'/rel
    assert sk.mirror_files(source,backup)['copied']==0
    assert sk.check_file_mirror(backup,{rel})['files_missing']==0
    mirrored.write_bytes(b'changed')
    check=sk.check_file_mirror(backup,{rel});assert check['files_damaged']==1,check
    result=sk.restore_files(backup,tmp_path/'restore');assert not result['ok']
    assert not (tmp_path/'restore'/rel).exists()
    mirrored.write_bytes(b'fictional bytes')
    mirrored.with_name(mirrored.name+'.sha256').unlink()
    assert sk.check_file_mirror(backup,{rel})['files_damaged']==1
    mirrored.unlink()
    assert sk.check_file_mirror(backup,{rel})['files_missing']==1

def test_legacy_mirror_rejects_symlink(tmp_path):
    rel='task_evidence/1/0123456789_fictional_plan.pdf'
    source=tmp_path/'source'; backup=tmp_path/'backup'; fake=tmp_path/'fictional_other'
    fake.write_bytes(b'fictional only')
    old=source/rel;old.parent.mkdir(parents=True);old.symlink_to(fake)
    res=sk.mirror_files(source,backup);assert res['copied']==0 and res['problems']
    assert not (backup/'files'/rel).exists()

def test_task_references_inventory_includes_review_history_and_approval(monkeypatch):
    import json
    old='http://example.test/api/tasks/1/evidence/0123456789_fictional_plan.pdf'
    new='/api/tasks/1/evidence/'+'f'*64
    def fake_sql(env,query,db):
        if "to_regclass('public.tasks')" in query or "to_regclass('public.approval_ticket_items')" in query:return 't'
        if 'to_regclass' in query:return 'f'
        if 'FROM tasks t' in query:return json.dumps([[],[],[{'evidence':{'links':[{'url':old}]}}]])
        if 'FROM approval_ticket_items i' in query:return json.dumps([None,{'links':[{'url':new}]}])
        raise AssertionError(query)
    monkeypatch.setattr(sk,'psql',fake_sql)
    refs=sk.referenced_files({},'fictional')
    assert refs=={'task_evidence/1/0123456789_fictional_plan.pdf','task_evidence/1/'+'f'*64}

def test_legacy_mirror_reports_orphan_checksum(tmp_path):
    rel='task_evidence/1/0123456789_fictional_plan.pdf'
    source=tmp_path/'source'; backup=tmp_path/'backup'
    old=source/rel;old.parent.mkdir(parents=True);old.write_bytes(b'fictional bytes')
    assert not sk.mirror_files(source,backup)['problems']
    (backup/'files'/rel).unlink()
    assert sk.check_file_mirror(backup,set())['files_missing']==1
    assert not sk.restore_files(backup,tmp_path/'restore')['ok']


REL='task_evidence/1/0123456789_fictional_plan.pdf'


def _old_file(tmp_path,rel=REL):
    source=tmp_path/'source';old=source/rel;old.parent.mkdir(parents=True,exist_ok=True);old.write_bytes(b'fictional bytes')
    return source,tmp_path/'backup'


def test_a_copy_stopped_by_a_full_disk_is_finished_by_the_next_backup(tmp_path,monkeypatch):
    source,backup=_old_file(tmp_path)
    def full(*_):raise OSError(28,'No space left on device')
    with monkeypatch.context() as m:
        m.setattr(sk.os,'replace',full)
        assert sk.mirror_files(source,backup)['problems']
    again=sk.mirror_files(source,backup)
    assert again['copied']==1 and not again['problems'],again
    assert sk.check_file_mirror(backup,{REL})['files_missing']==0


def test_a_checksum_left_by_a_power_cut_is_used_only_when_it_matches(tmp_path):
    source,backup=_old_file(tmp_path)
    side=backup/'files'/(REL+'.sha256');side.parent.mkdir(parents=True)
    side.write_text('0'*64+'\n')
    assert sk.mirror_files(source,backup)['problems'] and side.read_text()=='0'*64+'\n'
    side.write_text(hashlib.sha256(b'fictional bytes').hexdigest()+'\n')
    assert sk.mirror_files(source,backup)['copied']==1
    assert not sk.check_file_mirror(backup,{REL})['files_damaged']


def test_a_drawing_with_two_dots_in_its_name_is_backed_up(tmp_path):
    rel='task_evidence/1/0123456789_fictional_plan..pdf'
    source,backup=_old_file(tmp_path,rel)
    assert sk.mirror_files(source,backup)['copied']==1
    refs=sk.task_evidence_references(['/api/tasks/1/evidence/0123456789_fictional_plan..pdf'])
    assert refs=={rel} and sk.check_file_mirror(backup,refs)['files_missing']==0


def test_odd_links_and_pasted_text_do_not_stop_the_restore_test(monkeypatch):
    """Pasted text can hold a line separator that is not a new row, and a link can be typed by hand."""
    import json
    good='/api/tasks/1/evidence/'+'f'*64
    def fake_sql(env,query,db):
        if 'to_regclass' in query:return 't' if ('public.tasks' in query or 'approval_ticket_items' in query) else 'f'
        row=[{'description':'Line one\u2028line two\x85three','links':[{'url':good},{'url':'/api/tasks/1/evidence/typed-by-hand'}]}]
        return '\n'.join([json.dumps(row,ensure_ascii=False)]*2)
    monkeypatch.setattr(sk,'psql',fake_sql)
    assert sk.referenced_files({},'fictional')=={'task_evidence/1/'+'f'*64}
