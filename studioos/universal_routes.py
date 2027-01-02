"""Authenticated metadata/ledger APIs. Every mutation is an existing approval ticket.

No direct INSERT/UPDATE/DELETE endpoint exists for business records or GL.
"""
from __future__ import annotations
import uuid
import csv
import io
import json
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select,func
from sqlalchemy.exc import DataError
from sqlalchemy.orm import Session
from .db import (SessionLocal, User, ChatSession, ChatMessage, ApprovalTicket, ApprovalTicketItem, RecordType,
    FlexibleRecord, UniversalRelationshipType, UniversalEdge, UniversalRecordRevision,
    AccountingEntity, FinancePurchaseOrder, FinanceSupplierBill, FinanceSupplierPayment,
    RegisteredBank, GLAccount, GLJournal, GLLine, Party, Project, UniversalSavedView,
    UniversalWorkflow, UniversalWorkflowNotice, FinanceReversal, ClosedAccountingPeriod, FinanceSupplierAdvance, FinanceAdvanceAllocation, FinanceInventoryPolicy, FinanceGoodsReceipt, FinanceMaterialIssue, FinanceBankStatementLine, FinanceBankReconciliation, Document, UniversalCalculation, UniversalDocumentTemplate, UniversalDocumentDefinitionRevision, UniversalDocumentIssue, add_audit)
from .security import current_user, FINANCE_READ, FINANCE_WRITE
from .access import require_project_access, visible_project_ids
from .finance_helpers import BOOKS_BILL_PAYMENT_KINDS, BOOKS_ENTRY_MESSAGE
from . import universal_engine as u
from . import accounting_kernel as f

router=APIRouter(prefix='/api/universal',tags=['Universal business engine'])
finance=APIRouter(prefix='/api/finance-ledger',tags=['Protected accounting kernel'])


class BankReconciliationMatch(BaseModel):
    model_config={'extra':'forbid'}
    statement_line_id:int=Field(gt=0,strict=True)
    journal_id:int=Field(gt=0,strict=True)


class BankReconciliationBatch(BaseModel):
    model_config={'extra':'forbid'}
    matches:list[BankReconciliationMatch]=Field(min_length=1,max_length=500)


def _db(request:Request):
    with SessionLocal() as db:
        db.info['write_source']=f'api:{request.method} {request.url.path}'
        yield db


@finance.post('/banks/{bank_id}/reconciliation-draft')
def propose_bank_reconciliation_batch(bank_id:int,body:BankReconciliationBatch,
                                      user:User=Depends(current_user),db:Session=Depends(_db)):
    """One review ticket, one protected item per exact statement/GL match.

    All matches are checked before any proposal is saved. Approval and commit
    recheck the ordinary validators; this endpoint never reconciles a row.
    """
    if user.role not in FINANCE_WRITE:raise HTTPException(403,'Finance role required')
    from .bank_periods import require_bank_visible
    require_bank_visible(db,user,bank_id)
    if not db.get(RegisteredBank,bank_id):raise HTTPException(404,'Registered bank not found')
    pairs=[match.model_dump()for match in body.matches]
    if (len({row['statement_line_id']for row in pairs})!=len(pairs)
        or len({row['journal_id']for row in pairs})!=len(pairs)):
        raise HTTPException(422,'Choose each statement line and journal only once')
    from .intake_documents import evidence_operation
    from .tickets import add_proposal
    try:
        with evidence_operation(db):
            for row in pairs:
                statement=db.get(FinanceBankStatementLine,row['statement_line_id'])
                if not statement or statement.bank_id!=bank_id:
                    raise ValueError('Statement line does not belong to this registered bank')
                f.validate_finance_item(db,'finance_reconcile_bank',row,actor=user)
            session=ChatSession(id=str(uuid.uuid4()),user_id=user.id,pending=None)
            db.add(session);db.flush()
            message=ChatMessage(session_id=session.id,user_id=user.id,speaker='user',
                                content=f'Review {len(pairs)} proposed bank statement matches. No matches are saved yet.')
            db.add(message);db.flush()
            ticket=None
            for row in pairs:
                ticket,_=add_proposal(db,session,'finance_reconcile_bank',row,message.id,provider='rules')
            db.commit()
            return {'ticket_id':ticket.id,'to_review':len(pairs),'status':'draft'}
    except PermissionError as error:
        db.rollback();raise HTTPException(403,str(error))
    except ValueError as error:
        db.rollback();raise HTTPException(422,str(error))

class Proposal(BaseModel):
    kind: str = Field(min_length=3,max_length=60)
    data: dict
    evidence: str = Field(min_length=3,max_length=4000)


def _proposal(db,user,body):
    from . import send_checks
    from .tickets import add_proposal, validate_item, UNIVERSAL_TYPES, FINANCE_TYPES, RETIRED_TRACKER_KINDS
    if user.role=='viewer':raise HTTPException(403,'Viewers cannot propose writes')
    if body.kind in RETIRED_TRACKER_KINDS:
        raise HTTPException(422, BOOKS_ENTRY_MESSAGE)
    if body.kind == 'finance_project_company':
        if user.role not in FINANCE_READ:
            raise HTTPException(403, 'Finance role required')
        raise HTTPException(422, 'Set the company on the project instead.')
    if body.kind not in UNIVERSAL_TYPES|FINANCE_TYPES:
        raise HTTPException(422,'Only allowlisted declarative and financial actions are permitted')
    if body.kind in FINANCE_TYPES and user.role not in FINANCE_READ:
        raise HTTPException(403,'Finance role required')
    if body.kind in ('finance_expense', 'finance_reimburse_staff') or body.kind in BOOKS_BILL_PAYMENT_KINDS:
        return _money_form_proposal(db, user, body)
    if body.kind=='intake_file_accept':
        from . import intake_wiring as W
        from .db import IntakeItem
        source=db.get(IntakeItem,body.data.get('intake_id'))if type(body.data.get('intake_id'))is int else None
        if not source or not W.visible(db,user,source):raise HTTPException(404,'Inbox source not found')
        try:W.validate_file_accept(db,body.data,actor=user)
        except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind=='metadata_import':
        from . import native_imports as N, intake_wiring as W
        if body.data.get('type_key') in N.FIELDS:
            from .db import IntakeItem
            source=db.get(IntakeItem,body.data.get('intake_id')) if type(body.data.get('intake_id'))is int else None
            if not source or not W.visible(db,user,source):raise HTTPException(404,'Inbox source not found')
            try:N.check_actor(db,user,body.data.get('type_key'),body.data.get('project_id'))
            except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind=='metadata_record_delete':
        try:u.validate_delete(db,body.data,actor=user)
        except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind in {'metadata_record','metadata_record_update'}:
        try:u.validate_record_item(db,body.data,actor=user,update=body.kind=='metadata_record_update')
        except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind=='metadata_edge':
        try:u.validate_edge_item(db,body.data,actor=user)
        except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind=='metadata_edge_remove':
        try:u.validate_edge_remove(db,body.data,actor=user)
        except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind in {'metadata_document_issue','metadata_document_withdraw'}:
        from .document_lifecycle import validate_issue,validate_withdraw
        try:
            if body.kind=='metadata_document_issue':validate_issue(db,body.data,user)
            else:validate_withdraw(db,body.data,user)
        except ValueError as ex:raise HTTPException(422,str(ex))
    if body.kind in FINANCE_TYPES:
        from .tickets import CHART_TYPES
        from . import chart_of_accounts
        try:
            if body.kind in CHART_TYPES:chart_of_accounts.validate(db,body.kind,body.data,None,actor=user)
            else:f.validate_finance_item(db,body.kind,body.data,actor=user)
        except (ValueError,TypeError,OverflowError,DataError) as ex:
            # PostgreSQL refuses an id past its integer range (DataError) and then needs a rollback; SQLite says OverflowError.
            db.rollback();raise HTTPException(422,_plain_error(ex))
    # A fresh, immutable source message and ticket; AI/pasted text is evidence ONLY.
    session=ChatSession(id=str(uuid.uuid4()),user_id=user.id,pending=None)
    db.add(session);db.flush()
    message=ChatMessage(session_id=session.id,user_id=user.id,speaker='user',content=body.evidence)
    db.add(message);db.flush()
    try:
        ticket,item=add_proposal(db,session,body.kind,body.data,message.id,provider='rules')
        validate_item(db,item)
        send_checks.check_item(db,item)
    except send_checks.CheckFirst:
        db.rollback();raise
    except (ValueError,TypeError,OverflowError,DataError) as ex:
        db.rollback();raise HTTPException(422,_plain_error(ex))
    add_audit(db,'propose_universal_action','approval_ticket',ticket.id,
              f'Created {body.kind} proposal; untrusted text retained as source evidence',actor=user.username)
    db.commit()
    result={'ticket_id':ticket.id,'item_id':item.id,'kind':body.kind,'state':'pending',
            'source_message_id':message.id,'migration_executed':False,'business_write_executed':False}
    if body.kind in FINANCE_TYPES and not body.kind.startswith(('finance_account_alias','finance_install_chart','finance_open_account','finance_text_entry','finance_reverse_text_entry','finance_opening_balances')):
        result['accounting_preview']=f.preview(db,body.kind,body.data,user)
    return result

WRONG_TYPE_MESSAGE=('One of the values in this entry has the wrong type, such as text or a list where a '
                    'number or a chosen record should be. Check the amounts and the chosen records and try again.')
_PYTHON_CONVERSION=('invalid literal for int()','invalid literal for float()','could not convert ','int() argument','float() argument')


def _plain_error(ex):
    """A validator's own message, or plain words when Python failed to convert a value (round 11)."""
    if isinstance(ex,(TypeError,OverflowError,DataError)):return WRONG_TYPE_MESSAGE
    text=str(ex)
    return WRONG_TYPE_MESSAGE if text.startswith(_PYTHON_CONVERSION) else text


@router.post('/proposals')
def propose(body:Proposal,user:User=Depends(current_user),db:Session=Depends(_db)):
    return _proposal(db,user,body)

@router.get('/types')
def types(user:User=Depends(current_user),db:Session=Depends(_db)):
    return [{'key':r.key,'title':r.title,'status':r.status,'fields':(r.design or {}).get('runtime_fields',[]),
             'definition_version':int((r.design or {}).get('version',1))}
            for r in db.scalars(select(RecordType).order_by(RecordType.key)).all()
            if (r.design or {}).get('runtime_fields') is not None]

@router.get('/types/{key}')
def type_info(key:str,user:User=Depends(current_user),db:Session=Depends(_db)):
    obj=db.get(RecordType,key)
    if not obj or (obj.design or {}).get('runtime_fields') is None:raise HTTPException(404,'Universal type not found')
    return {'key':obj.key,'title':obj.title,'status':obj.status,'definition_version':obj.design.get('version',1),
            'fields':obj.design['runtime_fields'],
            'ui_form':{'fields':[{'key':x['name'],'label':u.field_label(x),'target':x.get('target'),
                'primitive':x['type'],'required':x.get('required',False),'options':x.get('options',[]),'units':x.get('units',[])}
                for x in obj.design['runtime_fields']], 'render_from_metadata':True},
            'no_per_type_DDL':True}

@router.get('/relationship-types')
def relationship_types(user:User=Depends(current_user),db:Session=Depends(_db)):
    return [{'key':r.key,'source_type':r.source_type,'target_type':r.target_type,'cardinality':r.cardinality,
             'inverse_label':r.inverse_label,'status':r.status}
            for r in db.scalars(select(UniversalRelationshipType).order_by(UniversalRelationshipType.key)).all()]

def _with_words(db,rt,user,page):
    """Each listed record as people read it: its name, its project, the words on the form, and what this person may do."""
    from . import graph_query as gq
    res=gq.Resolver(db,user)
    for row in page['records']:
        rec=db.get(FlexibleRecord,row['id'])
        row['label']=res.record_node(rec)['label']
        project=res.system_node('system.project',rec.project_id) if rec.project_id else None
        row['project']=project['label'] if project else None
        row['shown']=[{'label':v['label'],'type':v['type'],'text':v['display']} for v in gq.record_values(rt,rec,res) if v['raw'] not in (None,'')]
        row.update(u.change_state(db,user,rec.id))
    return page

@router.get('/records/{type_key}')
def records(type_key:str,filter_field:str|None=None,filter_op:str='eq',filter_value:str|None=None,
            limit:int=30,offset:int=0,user:User=Depends(current_user),db:Session=Depends(_db)):
    rt=db.get(RecordType,type_key)
    if rt is None or (rt.design or {}).get('runtime_fields') is None:raise HTTPException(404,'Metadata type not found')
    filters=[]
    if filter_field is not None:
        if filter_value is None:raise HTTPException(422,'Filter value required')
        field=next((x for x in rt.design['runtime_fields'] if x['name']==filter_field),None)
        if not field:raise HTTPException(422,'Unknown filter field')
        if not u.can_read_field(user,field):raise HTTPException(422,'This field is finance only')
        try:
            if field['type']=='integer':v=int(filter_value)
            elif field['type']=='money':raise ValueError('Money filtering not yet supported')
            else:v=filter_value
        except ValueError:raise HTTPException(422,'Invalid filter value')
        filters=[{'field':filter_field,'op':filter_op,'value':v}]
    try:page=u.list_records(db,rt,user,filters,limit,offset)
    except ValueError as ex:raise HTTPException(422,str(ex))
    return {**_with_words(db,rt,user,page),'limit':limit,'offset':offset}

@router.get('/records/{type_key}/{record_id}')
def record_detail(type_key:str,record_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    r=db.get(FlexibleRecord,record_id)
    if not r or r.deleted_at or r.record_type!=type_key:raise HTTPException(404,'Record not found')
    rt=db.get(RecordType,type_key)
    u.require_record_access(db,user,rt,r)
    history=db.scalars(select(UniversalRecordRevision).where(UniversalRecordRevision.record_id==r.id)
                       .order_by(UniversalRecordRevision.version)).all()
    from .graph_query import Resolver
    return {'id':r.id,'type_key':r.record_type,'label':Resolver(db,user).record_node(r)['label'],**u.change_state(db,user,r.id),'values':u.readable_values(rt,user,r.data),'project_id':r.project_id,
            'current_version':max([h.version for h in history],default=0),
            'audit':[{'version':h.version,'ticket_id':h.ticket_id,'actor':h.actor,
                      'before':u.readable_values(rt,user,h.before_data),'after':u.readable_values(rt,user,h.after_data)} for h in history]}

@router.get('/links/from/{record_id}')
def edges(record_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    r=db.get(FlexibleRecord,record_id)
    if not r or r.deleted_at:raise HTTPException(404,'Record not found')
    u.require_record_access(db,user,db.get(RecordType,r.record_type),r)
    rows=[]
    for e in db.scalars(select(UniversalEdge).where(UniversalEdge.source_id==record_id,UniversalEdge.removed_at.is_(None)).limit(100)):
        target_record=db.get(FlexibleRecord,e.target_record_id) if e.target_record_id else None
        if target_record and target_record.deleted_at:continue
        pid=(target_record.project_id if target_record else e.target_project_id)
        if pid is not None and not (visible_project_ids(db,user) is None or pid in visible_project_ids(db,user)):
            continue
        rows.append({'id':e.id,'relation_key':e.relation_key,'target_record_id':e.target_record_id,
                     'target_project_id':e.target_project_id,'target_party_id':e.target_party_id,
                     'target_system':e.target_system,'target_system_id':e.target_system_id})
    return {'source_id':record_id,'edges':rows,'max_depth':1}

@router.get('/dashboard/{type_key}')
def dashboard(type_key:str,field:str|None=None,op:str='lte',value:str|None=None,
              user:User=Depends(current_user),db:Session=Depends(_db)):
    rt=db.get(RecordType,type_key)
    if not rt or (rt.design or {}).get('runtime_fields') is None:raise HTTPException(404,'Unknown type')
    filters=[]
    if field:
        if value is None:raise HTTPException(422,'Filter value required')
        filters=[{'field':field,'op':op,'value':value}]
    try:r=u.list_records(db,rt,user,filters,100,0)
    except ValueError as ex:raise HTTPException(422,str(ex))
    return {'type_key':type_key,'metric':'count','value':r['total'],'filtered':bool(filters),
            'sample':r['records'][:10],'limit_notice':'Bounded 10,000-record query'}

# v0.9.11: safe, metadata-defined calculations and unapproved document previews.
# Definition changes use the existing Admin-only proposal/ticket pipeline above.
@router.get('/calculations')
def calculation_catalog(user:User=Depends(current_user),db:Session=Depends(_db)):
    return [{'key':c.key,'type_key':c.type_key,'title':c.title,'definition':c.definition,
             'approval_ticket_id':c.ticket_id} for c in db.scalars(select(UniversalCalculation).order_by(UniversalCalculation.key))]

@router.get('/calculations/{key}/records/{record_id}')
def calculation_result(key:str,record_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .universal_logic_docs import calculate
    calc=db.get(UniversalCalculation,key)
    if not calc:raise HTTPException(404,'Approved calculation not found')
    rec=db.get(FlexibleRecord,record_id)
    if not rec or rec.deleted_at or rec.record_type!=calc.type_key:raise HTTPException(404,'Record not found in this type')
    require_project_access(db,user,rec.project_id)
    try:value=calculate(db,calc.definition,rec.data,user)
    except ValueError as ex:raise HTTPException(422,str(ex))
    return {'calculation_key':key,'record_id':rec.id,'definition_ticket_id':calc.ticket_id,
            **value,'read_only':True}

@router.get('/documents')
def document_catalog(user:User=Depends(current_user),db:Session=Depends(_db)):
    from .universal_logic_docs import effective_document_definition,document_definition_version
    return [{'key':d.key,'type_key':d.type_key,
             'title':effective_document_definition(db,d)['title'],
             'kind':effective_document_definition(db,d)['kind'],
             'version':document_definition_version(db,d),
             'schedule':effective_document_definition(db,d).get('schedule',{'cadence':'manual'}),
             'approval_ticket_id':d.ticket_id} for d in db.scalars(select(UniversalDocumentTemplate)
             .order_by(UniversalDocumentTemplate.key))]

class DocumentSuggestion(BaseModel):
    type_key: str = Field(min_length=2,max_length=60)
    key: str = Field(min_length=2,max_length=60)
    title: str = Field(min_length=2,max_length=120)
    request_text: str = Field(min_length=12,max_length=2000)
    provider: str = 'demo'

@router.post('/documents/suggest')
def document_suggest(body:DocumentSuggestion,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .document_suggestions import suggest
    if user.role=='viewer':raise HTTPException(403,'Viewers cannot prepare document proposals')
    from . import ai_usage
    try:
        with ai_usage.billing_context(user_id=user.id, purpose='document_suggest'):
            return suggest(db,**body.model_dump())
    except (ValueError,RuntimeError) as ex:raise HTTPException(422,str(ex))

@router.get('/documents/due')
def document_due(project_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .universal_logic_docs import effective_document_definition
    from .document_lifecycle import current_event
    from datetime import datetime,timezone,timedelta
    from calendar import monthrange
    require_project_access(db,user,project_id)
    stamp=datetime.now(timezone.utc)
    due=[]
    for template in db.scalars(select(UniversalDocumentTemplate).limit(100)):
        cadence=effective_document_definition(db,template).get('schedule',{'cadence':'manual'})['cadence']
        if cadence=='manual':continue
        last=current_event(db,template.key,project_id)
        at=last.created_at if last else None
        if at is not None and at.tzinfo is None:at=at.replace(tzinfo=timezone.utc)
        if at is None:next_due=stamp
        elif cadence=='weekly':next_due=at+timedelta(days=7)
        else:
            month=at.month+1;year=at.year
            if month==13:month=1;year+=1
            next_due=at.replace(year=year,month=month,day=min(at.day,monthrange(year,month)[1]))
        due.append({'template_key':template.key,'cadence':cadence,
                    'due_at':next_due.isoformat(),'is_due':stamp>=next_due,
                    'last_revision':last.revision if last else 0,
                    'execution':'preview_on_demand_only','auto_issue':False})
    return {'project_id':project_id,'due':due,'external_scheduler_configured':False,
            'automatic_issuance':False}

@router.get('/documents/{key}/definition')
def document_definition(key:str,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .universal_logic_docs import effective_document_definition,document_definition_version
    template=db.get(UniversalDocumentTemplate,key)
    if not template:raise HTTPException(404,'Unknown approved document template')
    return {'key':key,'version':document_definition_version(db,template),
            'definition':effective_document_definition(db,template),
            'requires_admin_approval_for_edits':True}


def _document_payload(key:str,project_id:int,db:Session,user:User):
    from .universal_logic_docs import render_document
    template=db.get(UniversalDocumentTemplate,key)
    if not template:raise HTTPException(404,'Approved document template not found')
    if project_id>0 and (db.get(Project,project_id) is None or db.get(Project,project_id).deleted_at is not None):
        raise HTTPException(404,'Project not found')
    try:return render_document(db,template,user,project_id)
    except ValueError as ex:raise HTTPException(422,str(ex))

@router.get('/documents/{key}/issue-preview')
def document_issue_preview(key:str,project_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .document_lifecycle import issue_preview
    try:return issue_preview(db,key,project_id,user)
    except ValueError as ex:raise HTTPException(422,str(ex))


@router.get('/documents/issued-history')
def document_issue_history(project_id:int,template_key:str|None=None,
                           user:User=Depends(current_user),db:Session=Depends(_db)):
    require_project_access(db,user,project_id)
    query=select(UniversalDocumentIssue).where(UniversalDocumentIssue.project_id==project_id)
    if template_key:query=query.where(UniversalDocumentIssue.template_key==template_key)
    history=db.scalars(query.order_by(UniversalDocumentIssue.id.desc()).limit(100)).all()
    if user.role not in FINANCE_READ:
        history=[h for h in history if h.snapshot.get('finance_only') is False]
    return {'project_id':project_id,'history':[{'id':h.id,'template_key':h.template_key,
            'revision':h.revision,'state':h.state,'ticket_id':h.ticket_id,
            'actor':h.actor,'created_at':h.created_at.isoformat(),
            'snapshot_hash':h.snapshot_hash,'source_digest':h.source_digest,
            'source_records':h.snapshot.get('source_records',[])} for h in history],
            'history_limit':100,'financial_posted':False}


@router.get('/documents/issued/{issue_id}.pdf')
def issued_document_pdf(issue_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .document_lifecycle import canonical_digest
    from .universal_logic_docs import render_pdf,require_document_finance_access
    h=db.get(UniversalDocumentIssue,issue_id)
    if not h:raise HTTPException(404,'Issued document not found')
    require_project_access(db,user,h.project_id)
    if h.snapshot_hash!=canonical_digest(h.snapshot):raise HTTPException(409,'Stored document hash mismatch')
    require_document_finance_access(user,h.snapshot.get('finance_only') is not False)
    try:pdf=render_pdf(h.snapshot)
    except (ValueError,ImportError) as ex:raise HTTPException(422,str(ex))
    latest=db.scalar(select(UniversalDocumentIssue).where(UniversalDocumentIssue.template_key==h.template_key,
        UniversalDocumentIssue.project_id==h.project_id).order_by(UniversalDocumentIssue.revision.desc()).limit(1))
    return Response(pdf,media_type='application/pdf',headers={
        'X-StudioOS-Historical-Only':'true' if latest.id!=h.id or latest.state=='withdrawn' else 'false',
        'X-StudioOS-Current-State':latest.state,
        'Content-Disposition':f'attachment; filename="issued-document-{issue_id}-r{h.revision}.pdf"',
        'X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})


@router.get('/documents/issued/{issue_id}')
def issued_document(issue_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    h=db.get(UniversalDocumentIssue,issue_id)
    if not h:raise HTTPException(404,'Issued document not found')
    require_project_access(db,user,h.project_id)
    from .document_lifecycle import canonical_digest
    from .universal_logic_docs import require_document_finance_access
    if h.snapshot_hash!=canonical_digest(h.snapshot):raise HTTPException(409,'Stored document hash mismatch')
    require_document_finance_access(user,h.snapshot.get('finance_only') is not False)
    return {'id':h.id,'revision':h.revision,'state':h.state,
            'template_key':h.template_key,'project_id':h.project_id,
            'ticket_id':h.ticket_id,'snapshot_hash':h.snapshot_hash,
            'snapshot':h.snapshot,'financial_posted':False}


@router.get('/documents/{key}/preview')
def document_preview(key:str,project_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    return _document_payload(key,project_id,db,user)

@router.get('/documents/{key}/preview.html')
def document_html(key:str,project_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .universal_logic_docs import render_html
    return Response(render_html(_document_payload(key,project_id,db,user)),media_type='text/html',
            headers={'Content-Security-Policy':"default-src 'none'; style-src 'self'; img-src data:; base-uri 'none'; form-action 'none'",'X-Content-Type-Options':'nosniff'})

@router.get('/documents/{key}/preview.pdf')
def document_pdf(key:str,project_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .universal_logic_docs import render_pdf
    try:pdf=render_pdf(_document_payload(key,project_id,db,user))
    except (ValueError,ImportError) as ex:raise HTTPException(422,str(ex))
    return Response(pdf,media_type='application/pdf',headers={
        'Content-Disposition':f'attachment; filename="{key}-unapproved-draft.pdf"',
        'X-Content-Type-Options':'nosniff','Cache-Control':'no-store'})

@router.get('/saved-views')
def saved_views(user:User=Depends(current_user),db:Session=Depends(_db)):
    return [{'key':v.key,'type_key':v.type_key,'title':v.title,'definition':v.definition}
            for v in db.scalars(select(UniversalSavedView).order_by(UniversalSavedView.key))]


def _view_rows(db,user,key):
    view=db.get(UniversalSavedView,key)
    if not view:raise HTTPException(404,'Approved saved view not found')
    rt=db.get(RecordType,view.type_key)
    if not rt or rt.status!='active':raise HTTPException(409,'View source type no longer active')
    try:return view,u.list_records(db,rt,user,view.definition['filters'],100,0)
    except ValueError as ex:raise HTTPException(422,str(ex))


@router.get('/saved-views/{key}/records')
def saved_view_records(key:str,user:User=Depends(current_user),db:Session=Depends(_db)):
    view,results=_view_rows(db,user,key)
    results=_with_words(db,db.get(RecordType,view.type_key),user,results)
    return {'view':view.key,'title':view.title,**results}


@router.get('/saved-views/{key}/export.csv')
def saved_view_export(key:str,user:User=Depends(current_user),db:Session=Depends(_db)):
    view,results=_view_rows(db,user,key)
    # The same server-side project ACL and allowlisted filters apply to export.
    # Hard cap prevents accidental bulk export; report truncation explicitly.
    rt=db.get(RecordType,view.type_key)
    rows=list(results['records'])
    for offset in range(100,min(results['total'],1000),100):
        rows+=u.list_records(db,rt,user,view.definition['filters'],100,offset)['records']
    out=io.StringIO();writer=csv.writer(out)
    readable={field['name'] for field in u.readable_fields(rt,user)}
    columns=[name for name in view.definition['columns'] if name in readable]
    writer.writerow(['id','project_id',*columns])
    from .csv_safe import spreadsheet_cell as safe   # formula guard that keeps negative numbers as numbers
    for row in rows:
        writer.writerow([row['id'],row['project_id'],*[safe(row['values'].get(k)) for k in columns]])
    return Response(out.getvalue(),media_type='text/csv; charset=utf-8',headers={
       'Content-Disposition':f'attachment; filename="studioos-view-{key}.csv"',
       'X-StudioOS-Export-Truncated':'true' if results['total']>1000 else 'false'})


@router.get('/workflow-notices')
def workflow_notices(limit:int=50,user:User=Depends(current_user),db:Session=Depends(_db)):
    if not 1<=limit<=100:raise HTTPException(422,'Limit must be 1-100')
    allowed=visible_project_ids(db,user)
    q=select(UniversalWorkflowNotice,FlexibleRecord).join(FlexibleRecord,
         UniversalWorkflowNotice.record_id==FlexibleRecord.id).order_by(UniversalWorkflowNotice.id.desc()).limit(500)
    notices=[]
    from . import graph_query as gq
    res=gq.Resolver(db,user)
    for n,r in db.execute(q).all():
        if allowed is not None and r.project_id not in allowed:continue
        rt=db.get(RecordType,r.record_type)
        if r.deleted_at or not rt or r.record_type not in res.types or not u.can_read_record(db,user,rt,r):continue
        project=res.system_node('system.project',r.project_id) if r.project_id else None
        notices.append({'id':n.id,'record':res.record_node(r)['label'],'type_title':rt.title,'project':project['label'] if project else None,'workflow_key':n.workflow_key,'record_id':n.record_id,
              'record_version':n.record_version,'ticket_id':n.ticket_id,'message':n.message,
              'created_at':n.created_at.isoformat()})
        if len(notices)>=limit:break
    return {'notices':notices,'action':'notification_only','mutating_actions_enabled':False}


@finance.post('/proposals')
def finance_proposal(body:Proposal,user:User=Depends(current_user),db:Session=Depends(_db)):
    if not body.kind.startswith('finance_'):raise HTTPException(422,'Finance events only')
    return _proposal(db,user,body)

def _money_form_proposal(db, user, body):
    from .main import _first_ticket_for, _form_session_id, _lock_ticket_changes, _manual_draft

    payment = body.kind in BOOKS_BILL_PAYMENT_KINDS
    key = body.data.get('idempotency_key' if payment else 'request_key')
    minimum, maximum = (1, 120) if payment else (12, 100)
    if not isinstance(key, str) or not minimum <= len(key) <= maximum or key != key.strip():
        raise HTTPException(422, 'This entry needs a request reference. Open the form and try again.')
    try:
        preview = None
        if payment:
            _lock_ticket_changes(db)
            if not _first_ticket_for(db, _form_session_id(user, body.kind, key)):
                preview = f.preview(db, body.kind, body.data, user)
        result = _manual_draft(db, user, body.kind, body.data, evidence=body.evidence, request_key=key)
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex
    if result.get('repeat'):
        item = db.get(ApprovalTicketItem, result['item_id'])
        # Compare the original submitted values, since an approver may have edited the ticket.
        message = db.get(ChatMessage, item.source_message_id)
        if not message or message.content.rsplit('\n', 1)[-1] != json.dumps(body.data, ensure_ascii=False, sort_keys=True):
            raise HTTPException(409, 'This request reference was already used for a different entry.')
    if payment:
        item = db.get(ApprovalTicketItem, result['item_id'])
        result.update(kind=body.kind, source_message_id=item.source_message_id,
                      migration_executed=False, business_write_executed=False)
        if preview is not None and not result.get('repeat'):
            result['accounting_preview'] = preview
    return result

@finance.get('/entities')
def companies(user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    return [{'id':x.id,'name':x.name,'currency':x.base_currency} for x in db.scalars(select(AccountingEntity))]

@finance.get('/banks/{entity_id}')
def banks(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from .bank_periods import visible_bank_ids
    seen=visible_bank_ids(db,user)
    from .chart_rules import bank_mask
    return [{'id':b.id,'name':b.display_name,'masked_identifier':bank_mask(db,b),
             'gl_account_id':b.gl_account_id,'kind':b.kind or 'bank'} for b in db.scalars(select(RegisteredBank)
                   .where(RegisteredBank.entity_id==entity_id)) if b.id in seen]

@finance.get('/paid-through/{entity_id}')
def paid_through(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .paid_through import list_accounts
    return list_accounts(db, entity_id, user)

@finance.get('/staff-claims/{entity_id}')
def staff_claims(entity_id: int, user: User = Depends(current_user), db: Session = Depends(_db)):
    from .staff_reimbursements import open_claims

    if user.role not in FINANCE_READ:
        raise HTTPException(403, 'Only the money team can see staff claims.')
    return open_claims(db, entity_id=entity_id)

@finance.get('/staff-payments/{entity_id}')
def staff_payments(entity_id: int, user: User = Depends(current_user), db: Session = Depends(_db)):
    from .staff_reimbursements import paid_claims

    if user.role not in FINANCE_READ:
        raise HTTPException(403, 'Only the money team can see staff paybacks.')
    if db.get(AccountingEntity, entity_id) is None:
        raise HTTPException(404, 'Company not found')
    return paid_claims(db, entity_id)

@finance.post('/legacy-expenses/{entity_id}/preview')
def legacy_expenses_preview(entity_id: int, user: User = Depends(current_user)):
    if user.role not in ('admin', 'accounts'):
        raise HTTPException(403, 'Only the owner and accounts can review migration previews.')
    raise HTTPException(410, BOOKS_ENTRY_MESSAGE)

@finance.get('/general-ledger/{entity_id}/{account_id}')
def general_ledger_report(entity_id:int,account_id:int,start_date:str|None=None,end_date:str|None=None,
                          user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from .finance_assurance import general_ledger
    try:return general_ledger(db,entity_id,account_id,start_date,end_date)
    except ValueError as ex:raise HTTPException(422,str(ex))

@finance.get('/account/{entity_id}/{account_id}')
def account_details_report(entity_id:int,account_id:int,start_date:str|None=None,end_date:str|None=None,offset:int=0,limit:int=100,
                           user:User=Depends(current_user),db:Session=Depends(_db)):
    """The account page: profile, where used, history and files; balances and entries only for people who may see amounts."""
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from .chart_details import account_details
    from .roles import AMOUNT_ROLES
    try:return account_details(db,entity_id,account_id,start_date,end_date,offset,limit,user=user,amounts=user.role in AMOUNT_ROLES)
    except ValueError as ex:raise HTTPException(422,str(ex))

@finance.get('/watchlist')
def account_watchlist(user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from .chart_details import watchlist
    from .roles import AMOUNT_ROLES
    return {'accounts':watchlist(db,user,amounts=user.role in AMOUNT_ROLES)}

@finance.put('/account/{entity_id}/{account_id}/watch')
def watch_account(entity_id:int,account_id:int,on:bool=True,user:User=Depends(current_user),db:Session=Depends(_db)):
    """A personal choice, not a business record: no ticket. Removing is the same call with on=false."""
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from .chart_details import watch
    try:
        out=watch(db,user,entity_id,account_id,on);db.commit();return out
    except ValueError as ex:raise HTTPException(422,str(ex))

@finance.get('/integrity/{entity_id}')
def financial_integrity_report(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from .finance_assurance import ledger_integrity
    try:return ledger_integrity(db,entity_id)
    except ValueError as ex:raise HTTPException(422,str(ex))

@finance.get('/trial-balance/{entity_id}')
def trial_balance(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    try:return f.trial_balance(db,entity_id)
    except ValueError as ex:raise HTTPException(404,str(ex))

@finance.get('/bills/{bill_id}')
def bill_info(bill_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    b=db.get(FinanceSupplierBill,bill_id)
    if not b:raise HTTPException(404,'Bill not found')
    po=db.get(FinancePurchaseOrder,b.po_id)
    require_project_access(db,user,po.project_id)
    return {'bill_id':b.id,'po_id':b.po_id,'supplier_id':b.supplier_id,
            **{field: getattr(b, field) for field in f.BILL_DATE_FIELDS},
            'amount_paise':b.amount_paise,'outstanding_paise':f.outstanding(db,b.id),
            'posted_journal_id':b.journal_id,'currency':'INR'}

@finance.get('/journals/{entity_id}')
def journal_register(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db),
                     limit:int=Query(500,ge=1,le=500),offset:int=Query(0,ge=0)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    journals=db.scalars(select(GLJournal).where(GLJournal.entity_id==entity_id).order_by(GLJournal.id).offset(offset).limit(limit)).all()
    grouped={j.id:[]for j in journals}
    names=dict(db.execute(select(GLAccount.id,GLAccount.name).where(GLAccount.entity_id==entity_id)).tuples().all()) if journals else {}
    if grouped:
        for line in db.scalars(select(GLLine).where(GLLine.journal_id.in_(grouped)).order_by(GLLine.journal_id,GLLine.id)):
            grouped[line.journal_id].append({'account_id':line.account_id,'account_name':names.get(line.account_id,''),'side':line.side,'amount_paise':line.amount_paise,
                                           'project_id':line.project_id,'supplier_id':line.supplier_id})
    return [{'id':j.id,'date':j.entry_date or j.posted_at.date().isoformat(),'source_event':j.source_event,'source_id':j.source_id,'ticket_id':j.ticket_id,
             'status':j.status,'lines':grouped[j.id]}for j in journals]

@finance.get('/advances/{entity_id}')
def supplier_advances(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .db import FinanceSupplierCashAdvance
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    allowed=visible_project_ids(db,user)
    result=[]
    from .db import FinanceCashAdvanceAllocation
    def applied(allocation, advance_id):
        return [{'id': x.id, 'bill_id': x.bill_id, 'amount_paise': x.amount_paise, 'reversed': f._is_reversed(db, x.journal_id)}
                for x in db.scalars(select(allocation).where(allocation.advance_id == advance_id).order_by(allocation.id))]
    for model, cash in ((FinanceSupplierAdvance, False), (FinanceSupplierCashAdvance, True)):
        query = select(model).where(model.entity_id == entity_id, model.journal_id.is_not(None))
        if allowed is not None:
            query = query.where(model.project_id.in_(allowed))
        for a in db.scalars(query.order_by(model.journal_id.desc()).limit(500)):
            supplier=db.get(Party,a.supplier_id)
            result.append({'id':a.id,'supplier_id':a.supplier_id,'supplier_name':supplier.name if supplier else '',
                'payment_reference':a.payment_reference,'project_id':a.project_id,
                'bank_id':None if cash else a.bank_id,'paid_through_id':a.paid_through_id if cash else None,
                'kind':'cash' if cash else 'bank','amount_paise':a.amount_paise,'payment_date':a.payment_date,
                'unallocated_paise':f.advance_remaining(db,a.id,cash=cash),'journal_id':a.journal_id,
                'reversed':f._is_reversed(db,a.journal_id),
                'applied_to_bills':applied(FinanceCashAdvanceAllocation if cash else FinanceAdvanceAllocation, a.id),
                'bank_reconciled':None if cash else f._reconciled(db,a.journal_id)})
    result.sort(key=lambda a: a['journal_id'], reverse=True)
    return {'entity_id':entity_id,'currency':'INR','advances':result[:500],
            'note':'An advance is a supplier asset, NOT an AP payment against a nonexistent bill'}


@finance.get('/payables/{entity_id}')
def payable_register(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .bill_payment_drafts import payment_availability, pending_payment_totals
    from .books_routes import bill_rows

    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    rows = bill_rows(db, u._today(), entity_id=entity_id, allowed_projects=visible_project_ids(db, user))
    pending = pending_payment_totals(db)
    names = {i: (n, po) for i, n, po in db.execute(select(FinancePurchaseOrder.id, Party.name, FinancePurchaseOrder.po_number)
                                                   .join(Party, Party.id == FinancePurchaseOrder.supplier_id)
                                                   .where(FinancePurchaseOrder.entity_id == entity_id))}
    from .db import FinanceDirectBill
    on_order = dict(db.execute(select(FinanceDirectBill.id, FinanceDirectBill.po_id).where(
        FinanceDirectBill.entity_id == entity_id, FinanceDirectBill.po_id.is_not(None))).tuples().all())
    bills, direct = [], []
    for row in rows:
        if row.get('direct_bill'):
            row = {**row, 'po_id': on_order.get(row['id'])}   # a part bill for an order says which order
        result = {key: row[key] for key in ('po_id', 'supplier_id', 'invoice_number', 'reversed',
                                            'journal_id', *f.BILL_DATE_FIELDS)}
        result.update(bill_id=row['id'], project_id=row.get('project_id'), gross_paise=row['amount_paise'],
                      outstanding_paise=row['owed_paise'], supplier_name=names.get(row['po_id'], ('', ''))[0],
                      po_number=names.get(row['po_id'], ('', ''))[1])
        result.update(payment_availability(row, pending))
        (direct if row.get('direct_bill') else bills).append(result)
    return {'entity_id': entity_id, 'currency': 'INR', 'bills': bills[:500], 'direct_bills': direct[:500],
            'outstanding_total_paise': sum(row['owed_paise'] for row in rows),
            'basis': 'Unpaid amounts on posted supplier bills in your projects'}


@finance.get('/supplier-payments/{entity_id}')
def supplier_payment_register(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    """Payments on purchase-order bills that can still be reversed, newest first, so a reversal is picked, not typed."""
    from .db import FinanceSupplierCashPayment
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    allowed=visible_project_ids(db,user)
    rows=[]
    for model,cash in ((FinanceSupplierPayment,False),(FinanceSupplierCashPayment,True)):
        query=(select(model,FinanceSupplierBill,FinancePurchaseOrder)
               .join(FinanceSupplierBill,FinanceSupplierBill.id==model.bill_id)
               .join(FinancePurchaseOrder,FinancePurchaseOrder.id==FinanceSupplierBill.po_id)
               .where(FinanceSupplierBill.entity_id==entity_id,model.journal_id.is_not(None)))
        if allowed is not None:
            query=query.where(FinancePurchaseOrder.project_id.in_(allowed or [-1]))
        for payment,bill,po in db.execute(query.order_by(model.id.desc()).limit(200)):
            if f._is_reversed(db,payment.journal_id):
                continue
            supplier=db.get(Party,bill.supplier_id)
            rows.append({'id':payment.id,'kind':'cash' if cash else 'bank','bill_id':bill.id,
                'invoice_number':bill.invoice_number,'po_number':po.po_number,
                'supplier_name':supplier.name if supplier else '','amount_paise':payment.amount_paise,
                'payment_date':payment.payment_date,'payment_reference':payment.payment_reference,
                'bank_reconciled':False if cash else bool(payment.bank_reconciled or f._reconciled(db,payment.journal_id)),
                'journal_id':payment.journal_id})
    rows.sort(key=lambda r:r['journal_id'],reverse=True)
    return {'entity_id':entity_id,'currency':'INR','payments':rows[:200]}


@finance.get('/project-costs/{project_id}')
def project_posted_costs(project_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from .bank_feed import entry_kind_label
    from .operating_totals import project_expense

    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    project=db.get(Project,project_id)
    if not project or project.deleted_at:raise HTTPException(404,'Project not found')
    require_project_access(db,user,project_id)
    lines=db.execute(select(GLLine,GLJournal,GLAccount).join(GLJournal,GLLine.journal_id==GLJournal.id)
       .join(GLAccount,GLAccount.id==GLLine.account_id)
       .where(GLLine.project_id==project_id,GLJournal.status=='posted',GLAccount.kind=='expense')
       .order_by(GLJournal.id,GLLine.id).limit(1001)).all()
    entries=[{'journal_id':j.id,'source_event':j.source_event,'source_id':j.source_id,
             'account_name':a.name,'date':j.entry_date or j.posted_at.date().isoformat(),'what':entry_kind_label(j.source_event),
             'account_code':a.code,'side':l.side,'amount_paise':l.amount_paise,'ticket_id':j.ticket_id}
             for l,j,a in lines[:1000]]
    from .project_split import split_costs
    shared=split_costs(db,GLAccount.kind=='expense',project_id=project_id)
    if shared:   # a bill shared between projects on one account: this project's part of it
        entries=sorted(entries+[{'journal_id':c.journal.id,'source_event':c.journal.source_event,'source_id':c.journal.source_id,
                                 'account_name':c.account.name,'date':c.journal.entry_date or c.journal.posted_at.date().isoformat(),
                                 'what':entry_kind_label(c.journal.source_event),
                                 'account_code':c.account.code,'side':c.line.side,'amount_paise':c.parts[project_id],
                                 'ticket_id':c.journal.ticket_id} for c in shared],key=lambda e:e['journal_id'])
    net, _ = project_expense(db, project_id)
    orders = db.scalars(select(FinancePurchaseOrder).where(
        FinancePurchaseOrder.project_id == project_id, FinancePurchaseOrder.status == 'approved',
    ).order_by(FinancePurchaseOrder.id.desc()).limit(101)).all()
    return {'project_id':project_id,'currency':'INR','posted_material_expense_net_paise':net,
            'entries':entries[:1000],'truncated':len(lines)+len(shared)>1000,
            'orders': [{'id': row.id, 'number': row.po_number, 'amount_paise': row.amount_paise} for row in orders[:100]],
            'orders_truncated': len(orders) > 100,
            'basis':'Posted expense GL lines only; project commitment data excluded'}


@finance.get('/reversals/{entity_id}')
def reversal_register(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    # Newest first, so the latest corrections are never hidden behind the 100-row cap.
    rows=db.execute(select(FinanceReversal,GLJournal)
         .join(GLJournal,FinanceReversal.original_journal_id==GLJournal.id)
         .where(GLJournal.entity_id==entity_id).order_by(FinanceReversal.id.desc()).limit(100)).all()
    result=[]
    for r,original in rows:
        reversing=db.get(GLJournal,r.reversal_journal_id)
        result.append({'id':r.id,'original_journal_id':r.original_journal_id,'reversing_journal_id':r.reversal_journal_id,
             'kind':original.source_event,'entry_date':(reversing.entry_date if reversing else None) or
                 (reversing.posted_at.date().isoformat() if reversing and reversing.posted_at else None),
             'reversed_at':r.created_at.isoformat() if r.created_at else None,
             'reason':r.reason,'ticket_id':r.ticket_id})
    return result


@finance.get('/closed-periods/{entity_id}')
def closed_periods(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    rows=db.execute(select(ClosedAccountingPeriod,ApprovalTicket)
         .join(ApprovalTicket,ApprovalTicket.id==ClosedAccountingPeriod.ticket_id,isouter=True)
         .where(ClosedAccountingPeriod.entity_id==entity_id).order_by(ClosedAccountingPeriod.year_month)).all()
    return [{'period':p.year_month,'ticket_id':p.ticket_id,
             'closed_at':(t.committed_at or t.created_at).isoformat() if t else None} for p,t in rows]


def _stock_order(db, user, po_id):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    po=db.get(FinancePurchaseOrder,po_id)
    if not po:raise HTTPException(404,'Purchase order not found')
    require_project_access(db,user,po.project_id)
    return po


@finance.get('/inventory/{entity_id}')
def inventory_overview(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    """Orders whose goods can come into stock, and the material in hand, by item."""
    from . import stock_orders
    from .db import FinanceInventoryPolicy
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    policy=db.scalar(select(FinanceInventoryPolicy).where(FinanceInventoryPolicy.entity_id==entity_id))
    def account(ident):
        row=db.get(GLAccount,ident)
        from .money_format import account_label
        return account_label(row) if row else ''
    return {'entity_id':entity_id,'currency':'INR','stock_tracking':policy is not None,
            'accounts':[account(policy.inventory_account_id),account(policy.grni_account_id)] if policy else [],
            'new_codes':None if policy else stock_orders.free_codes(db,entity_id),
            **stock_orders.overview(db,entity_id,visible_project_ids(db,user))}


@finance.get('/inventory/po/{po_id}')
def inventory_stock(po_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    from . import stock_orders as so
    from .db import FinanceInventoryPolicy
    from .quantity import line_milli, qty_number
    po=_stock_order(db,user,po_id)
    receipts=db.scalars(select(FinanceGoodsReceipt).where(FinanceGoodsReceipt.po_id==po_id).order_by(FinanceGoodsReceipt.id)).all()
    issues=db.scalars(select(FinanceMaterialIssue).where(FinanceMaterialIssue.po_id==po_id).order_by(FinanceMaterialIssue.id)).all()
    stock=f._stock(db,po_id)
    tracking=db.scalar(select(FinanceInventoryPolicy.id).where(FinanceInventoryPolicy.entity_id==po.entity_id)) is not None
    items=so.items(db,po_id)
    names={i['po_line_id']:i['item'] for i in items}
    came,went=so.named_lines(db,so.order_lines(db,po_id),receipts,issues)
    chosen={**{('r',k):v for k,v in came.items()},**{('i',k):v for k,v in went.items()}}
    def row(kind,x,reference,value,field):
        undone=f._is_reversed(db,x.journal_id)
        return {'id':x.id,'quantity':qty_number(line_milli(x)),'value_paise':value,'reference':reference,'date':so.journal_day(db,x.journal_id),
                'item':names.get(chosen[(kind,x.id)]) or (items[0]['item'] if len(items)==1 else ''),'reversed':undone,
                'can_undo':not undone and so.can_undo(db,{field:x.id}),'journal_id':x.journal_id,'ticket_id':x.ticket_id}
    supplier=db.get(Party,po.supplier_id)
    received,billed=so.received_paise(db,po_id),so.stock_billed_paise(db,po_id)
    return {'po_id':po_id,'closed':po.status=='closed','stock_tracking':tracking,'project_id':po.project_id,'currency':'INR',**stock,
        'valuation':'Each item at the exact cost it came in at; the oldest stock goes out first',
        'items':items,'billed_paise':billed,'to_bill_paise':received-billed,
        'supplier_gstin':bool(supplier and (supplier.gstin or '').strip()),
        'payment_terms_days':supplier.payment_terms_days if supplier else None,
        'receipts':[{**row('r',r,r.receipt_reference,r.total_paise,'receipt_id'),'unit_cost_paise':r.unit_cost_paise} for r in receipts],
        'issues':[row('i',i,i.issue_reference,i.amount_paise,'issue_id') for i in issues]}


class StockBillIn(BaseModel):
    invoice_number:str=Field(min_length=1,max_length=120)
    amount_paise:int=Field(gt=0)   # before GST
    gst_rate_bps:int=0
    bill_date:str=Field(min_length=10,max_length=10)
    due_date:str=Field(min_length=10,max_length=10)
    payment_terms_days:int=Field(ge=0)
    request_key:str|None=Field(default=None,max_length=120)


@finance.post('/inventory/po/{po_id}/bill')
def inventory_supplier_bill(po_id:int,body:StockBillIn,user:User=Depends(current_user),db:Session=Depends(_db)):
    """The supplier's bill for goods already received into stock, for all of them or a part, with its GST."""
    from . import stock_orders as so
    from .books_routes import DirectBillIn, create_bill_draft
    from .db import FinanceInventoryPolicy
    from .expense_lines import company_state
    po=_stock_order(db,user,po_id)
    policy=db.scalar(select(FinanceInventoryPolicy).where(FinanceInventoryPolicy.entity_id==po.entity_id))
    if policy is None:
        raise HTTPException(422,'Switch stock tracking on for this company first.')
    supplier=db.get(Party,po.supplier_id)
    state=((supplier.gstin if supplier else '') or '').strip()[:2]
    home=company_state(db,po.entity_id)
    names=', '.join(i['item'] for i in so.items(db,po.id) if i['received_quantity'])
    return create_bill_draft(DirectBillIn(
        entity_id=po.entity_id,supplier_id=po.supplier_id,po_id=po.id,invoice_number=body.invoice_number.strip(),
        bill_date=body.bill_date,due_date=body.due_date,payment_terms_days=body.payment_terms_days,
        supply_type='inter' if state.isdigit() and home and state!=home else 'intra',
        amount_paise=body.amount_paise+(body.amount_paise*body.gst_rate_bps+5000)//10000,
        lines=[{'account_id':policy.grni_account_id,'project_id':po.project_id,'amount_paise':body.amount_paise,
                'description':(f'Goods received on order {po.po_number}: {names}')[:200],'tax_rate_bps':body.gst_rate_bps}],
        request_key=body.request_key),user=user,db=db)


@finance.get('/bank-statement-lines/{bank_id}')
def statement_lines(bank_id:int,limit:int=Query(default=500,ge=1,le=500),offset:int=Query(default=0,ge=0),user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    bank=db.get(RegisteredBank,bank_id)
    if not bank:raise HTTPException(404,'Bank not found')
    from .bank_periods import require_bank_visible
    require_bank_visible(db,user,bank_id)
    rows=db.scalars(select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id==bank_id)
        .order_by(FinanceBankStatementLine.id).limit(limit).offset(offset)).all()
    total=db.scalar(select(func.count()).select_from(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id==bank_id))or 0
    ids=[r.id for r in rows]
    matches=dict(db.execute(select(FinanceBankReconciliation.statement_line_id,FinanceBankReconciliation.journal_id)
        .where(FinanceBankReconciliation.statement_line_id.in_(ids))).all())if ids else {}
    from .bank_matching import bank_match_state
    state=bank_match_state(db,bank_id)['lines']
    return {'bank_id':bank_id,'currency':'INR','total':total,'limit':limit,'offset':offset,'has_more':offset+len(rows)<total,'lines':[{
        'id':r.id,'statement_reference':r.statement_reference,'description':r.description or '','booking_date':r.booking_date,
        'signed_amount_paise':r.signed_amount_paise,'evidence_document_id':r.evidence_document_id,
        'ticket_id':r.ticket_id,'matched_journal_id':matches.get(r.id),'matched':r.id in state,'match_id':(state.get(r.id)or{}).get('match_id')} for r in rows],
        'note':'Bank statement records are distinct from internal book entries; matching is not automatic'}


@finance.get('/bank-reconciliations/{bank_id}')
def bank_reconciliations(bank_id:int,limit:int=Query(default=500,ge=1,le=500),offset:int=Query(default=0,ge=0),user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    bank=db.get(RegisteredBank,bank_id)
    if not bank:raise HTTPException(404,'Bank not found')
    from .bank_periods import require_bank_visible
    require_bank_visible(db,user,bank_id)
    from .bank_feed import entry_details, entry_kind_label
    from .db import FinanceBankUnreconcile
    rows=db.execute(select(FinanceBankReconciliation,FinanceBankStatementLine,GLJournal.source_event)
        .join(FinanceBankStatementLine,FinanceBankStatementLine.id==FinanceBankReconciliation.statement_line_id)
        .outerjoin(GLJournal,GLJournal.id==FinanceBankReconciliation.journal_id)
        .where(FinanceBankStatementLine.bank_id==bank_id).order_by(FinanceBankReconciliation.id).limit(limit).offset(offset)).all()
    undone=set(db.scalars(select(FinanceBankUnreconcile.reconciliation_id)
        .where(FinanceBankUnreconcile.reconciliation_id.in_([m.id for m,_,_ in rows]))).all()) if rows else set()
    old_total=db.scalar(select(func.count()).select_from(FinanceBankReconciliation)
        .join(FinanceBankStatementLine,FinanceBankStatementLine.id==FinanceBankReconciliation.statement_line_id)
        .where(FinanceBankStatementLine.bank_id==bank_id))or 0
    matches=[{'id':m.id,'match_id':None,'statement_line_id':r.id,'journal_id':m.journal_id,'journal_ids':[m.journal_id],
        'signed_amount_paise':r.signed_amount_paise,'statement_reference':r.statement_reference,'description':r.description or '',
        'evidence_document_id':r.evidence_document_id,'ticket_id':m.ticket_id,'booking_date':r.booking_date,
        'what':entry_kind_label(ev),'unmatched':m.id in undone} for m,r,ev in rows]
    # Matches made with bank matching version 2 (the bank screen's Match button) follow the old ones: one row per statement line.
    new=_bank_matches_v2(db,bank_id,entry_kind_label)
    start=max(0,offset-old_total)
    matches+=new[start:start+max(0,limit-len(matches))]
    details=entry_details(db,[j for m in matches for j in m['journal_ids']])
    for m in matches:
        m['details']='; '.join(details[j] for j in m['journal_ids'][:3] if j in details)
    total=old_total+len(new)
    return {'bank_id':bank_id,'total':total,'limit':limit,'offset':offset,'has_more':offset+len(matches)<total,'matches':matches,
        'note':'Admin-approved evidence match, no GL posting and no bank-transfer action'}


def _bank_matches_v2(db,bank_id,entry_kind_label):
    from .db import FinanceBankMatch,FinanceBankMatchPart,FinanceBankUnmatch
    undone=set(db.scalars(select(FinanceBankUnmatch.match_id)))
    out=[]
    for m in db.scalars(select(FinanceBankMatch).where(FinanceBankMatch.bank_id==bank_id).order_by(FinanceBankMatch.id)):
        parts=db.scalars(select(FinanceBankMatchPart).where(FinanceBankMatchPart.match_id==m.id).order_by(FinanceBankMatchPart.id)).all()
        journal_ids=[p.journal_id for p in parts if p.journal_id is not None]
        events=[db.scalar(select(GLJournal.source_event).where(GLJournal.id==j)) for j in journal_ids]
        kinds={entry_kind_label(e) for e in events}
        what=kinds.pop() if len(kinds)==1 else f'{len(journal_ids)} entries'
        for p in parts:
            if p.statement_line_id is None:continue
            r=db.get(FinanceBankStatementLine,p.statement_line_id)
            out.append({'id':None,'match_id':m.id,'statement_line_id':r.id,'journal_id':journal_ids[0] if journal_ids else None,
                'journal_ids':journal_ids,'signed_amount_paise':r.signed_amount_paise,'statement_reference':r.statement_reference,'description':r.description or '',
                'evidence_document_id':r.evidence_document_id,'ticket_id':m.ticket_id,'booking_date':r.booking_date,
                'what':what,'unmatched':m.id in undone})
    return out


@finance.get('/bank-book/{bank_id}')
def bank_book(bank_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    bank=db.get(RegisteredBank,bank_id)
    if not bank:raise HTTPException(404,'Bank not found')
    from .bank_periods import require_bank_visible
    require_bank_visible(db,user,bank_id)
    # A match that was later un-matched no longer counts as matched.
    from .bank_feed import entry_details, entry_kind_label
    from .bank_matching import matched_journal_ids
    from .financial_statements import _effective_date
    matched = matched_journal_ids(db)   # old one-to-one matches and the new matching alike
    # Every line of the entries that touch this bank: its own lines are the movements, the others say who each was with.
    here = select(GLLine.journal_id).where(GLLine.account_id == bank.gl_account_id)
    every = db.execute(
        select(GLLine.journal_id, GLLine.account_id, GLLine.side, GLLine.amount_paise, GLJournal.entry_date, GLJournal.posted_at,
               GLJournal.source_event, GLJournal.source_id, Party.id.label('party_id'), Party.name.label('party_name'))
        .join(GLJournal, GLJournal.id == GLLine.journal_id)
        .outerjoin(Party, Party.id == func.coalesce(GLLine.party_id, GLLine.supplier_id))
        .where(GLLine.journal_id.in_(here))
        .order_by(GLLine.journal_id, GLLine.id)
    ).all()
    lines = [line for line in every if line.account_id == bank.gl_account_id]
    details = entry_details(db, [line.journal_id for line in lines],
                            [(x.journal_id, x.source_event, x.source_id, x.party_id, x.party_name) for x in every])
    return {'bank':bank.display_name,'currency':'INR',
            'movements':[{'journal_id':line.journal_id,'side':line.side,'amount_paise':line.amount_paise,
                          'date':_effective_date(line.entry_date, line.posted_at) or None,
                          'what':entry_kind_label(line.source_event), 'details':details.get(line.journal_id, ''),
                          'bank_reconciled':line.journal_id in matched} for line in lines],
            'book_net_paise':sum(line.amount_paise if line.side=='debit' else -line.amount_paise for line in lines),
            'note':'Bank reconciliation requires an independent statement line and a separately approved exact bank-GL match; book entry alone is not bank evidence'}

# Routers are mounted separately at the app root to preserve their URL contracts.


# ---- v0.9.14 chart of accounts, posting recipes and text entries -------------------
@finance.get('/standards/{entity_id}')
def chart_standards(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    """Chart-of-accounts standards that ship with StudioOS, and whether this company has one.
    Installing is a ticket: POST /api/finance-ledger/proposals with kind finance_install_chart."""
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    from . import chart_of_accounts as coa
    return coa.available_standards(db,entity_id)

@finance.get('/chart/{entity_id}')
def chart_of_accounts_report(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    """Every account in its group with posted totals rolled up; income, expenses, profit."""
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from . import chart_of_accounts as coa
    try:return coa.chart_report(db,entity_id)
    except ValueError as ex:raise HTTPException(404,str(ex))

@finance.get('/text-entries/{entity_id}')
def chart_text_entries(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    from . import chart_of_accounts as coa
    return {'entity_id':entity_id,'entries':coa.text_entries(db,entity_id,visible_project_ids(db,user))}

@finance.get('/chart-ideas/{entity_id}')
def chart_ideas(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    """Ways the chart could be better (possible duplicate accounts, entries left uncategorised,
    details often corrected). Suggestions for a person to act on; nothing changes by itself."""
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    if not db.get(AccountingEntity,entity_id):raise HTTPException(404,'Legal entity not found')
    from . import chart_of_accounts as coa
    return coa.ideas(db,entity_id)


# ------------------------------------------------------------------ v0.16.0: one purchase path per company

class PurchasePathIn(BaseModel):
    path: str


@finance.get('/purchase-path/{entity_id}')
def purchase_path_get(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role not in FINANCE_READ:raise HTTPException(403,'Finance access required')
    from . import purchase_path
    return purchase_path.current(db,entity_id)


@finance.put('/purchase-path/{entity_id}')
def purchase_path_put(entity_id:int,body:PurchasePathIn,user:User=Depends(current_user),db:Session=Depends(_db)):
    if user.role!='admin':raise HTTPException(403,'Only the Admin chooses how purchases reach the books')
    from . import purchase_path
    try:
        return purchase_path.choose(db,entity_id,body.path,user.username)
    except ValueError as ex:
        raise HTTPException(422,str(ex)) from None


@finance.get('/entry-form/{entity_id}')
def text_entry_form_options(entity_id:int,user:User=Depends(current_user),db:Session=Depends(_db)):
    """Only approved posting recipes/accounts appear in the money form."""
    if user.role not in FINANCE_WRITE:raise HTTPException(403,'Financial access required')
    from . import chart_of_accounts as C
    from .paid_through import list_accounts
    from .expense_categories import categories
    try:
        company = C._entity(db,entity_id)
        recipes = [
            {'key':r.key,'title':r.definition.get('title',r.key),'party_word':r.definition.get('party_word','from'),
             'default_settlement':r.definition.get('default_settlement','bank'),
             'items':C.candidates_for(db,entity_id,r.definition,'item'),'parties':C.candidates_for(db,entity_id,r.definition,'party'),
             'banks':C.candidates_for(db,entity_id,r.definition,'bank')}
            for r in C.recipes(db,entity_id) if r.key != 'expense']
        from .project_links import CLIENT_KINDS
        expenses = sorted(({'id': a['id'], 'name': a['name'], 'code': a.get('code', ''),
                            'account_type_label': a.get('account_type_label', '')}
                           for a in C.chart_rows(db, entity_id).values()
                           if a['kind'] == 'expense' and a['postable']), key=lambda a: a['name'].casefold())
        vendors = [{'id': ident, 'name': name} for ident, name in db.execute(
            select(Party.id, Party.name).where(Party.kind == 'vendor', Party.deleted_at.is_(None))
            .order_by(Party.name, Party.id)
        )]
        customers = [{'id': ident, 'name': name} for ident, name in db.execute(
            select(Party.id, Party.name).where(Party.kind.in_(CLIENT_KINDS), Party.deleted_at.is_(None))
            .order_by(Party.name, Party.id)
        )]
        receipts = [{'id': ident, 'name': name, 'project_id': project} for ident, name, project in db.execute(
            select(Document.id, Document.name, Document.project_id)
            .where(Document.relative_path.like('intake/%')).order_by(Document.id.desc()).limit(500)
        )]
        recipes.insert(0, {'key': 'expense', 'title': 'Record expense', 'items': expenses, 'parties': vendors,
                           'customers': customers,
                           'paid_through': list_accounts(db, entity_id, user, for_expense=True), 'receipts': receipts,
                           'categories': categories(db, entity_id)})
        from .expense_lines import company_state
        # The company's GST state ('' until it is set): the expense form splits CGST + SGST or IGST from it.
        return {'entity_id':entity_id,'company_name':company.name,'today':C.local_today().isoformat(),'recipes':recipes,
                'cash_account':next((a['name'] for a in C.chart_rows(db,entity_id).values() if a.get('code')=='CASH'),None),
                'company_state':company_state(db,entity_id)}
    except ValueError as ex:raise HTTPException(422,str(ex))
