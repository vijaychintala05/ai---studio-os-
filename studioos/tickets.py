"""StudioOS approval tickets. AI output is an untrusted draft, never a business write.

The only AI-origin business mutation path is an approved ticket committed by the
backend inside one SQL transaction. Advisory flags do not replace validation.
"""
from __future__ import annotations
import json
from sqlalchemy import event, func, select, text
from sqlalchemy.orm import Session
from . import form_field_defs   # the one field registry
from .accounting_kernel import BILL_DATE_FIELDS, PAYMENT_DATE_FIELDS
from .purchase_orders import ORDER_DETAIL_FIELDS
from .direct_bills import DIRECT_BILL_FIELDS, DIRECT_BILL_TYPES, display_values as direct_bill_display
from .transfers_journals import TRANSFER_JOURNAL_FIELDS, TRANSFER_JOURNAL_TYPES, display_values as tj_display
from .bank_feed import BANK_FEED_FIELDS, BANK_FEED_TYPES
from .finance_attachments import ATTACHMENT_FIELDS, ATTACHMENT_TYPES
from .sales_quotes import SALES_QUOTE_FIELDS, SALES_QUOTE_TYPES
from .sales_invoices import SALES_INVOICE_FIELDS, SALES_INVOICE_TYPES
from .sales_receipts import SALES_RECEIPT_FIELDS, SALES_RECEIPT_TYPES
from .credit_debit_notes import NOTE_FIELDS, NOTE_TYPES
from .chart_of_accounts import CHART_TYPES, CHART_FIELDS
from .tax_engine import TAX_SETTING_FIELDS, TAX_SETTING_TYPES
from .recurring_budgets import RECURRING_BUDGET_FIELDS, RECURRING_BUDGET_TYPES
from .books_extras import BOOKS_EXTRA_FIELDS, BOOKS_EXTRA_TYPES
from .expense_entry import CORRECTION_FIELDS, EXPENSE_FIELDS, display_values as expense_display
from .expense_categories import CATEGORY_FIELDS, CATEGORY_TYPE, RETIRE_FIELDS as CATEGORY_RETIRE_FIELDS, RETIRE_TYPE as CATEGORY_RETIRE_TYPE
from .document_categories import DOC_CATEGORY_FIELDS, DOC_CATEGORY_TYPE
from .item_list import ITEM_TYPE as FIN_ITEM_TYPE, RENAME_FIELDS as FIN_ITEM_FIELDS, RETIRE_TYPE as FIN_ITEM_RETIRE_TYPE, RETIRE_FIELDS as FIN_ITEM_RETIRE_FIELDS
from .staff_reimbursements import PAYMENT_FIELDS
from .finance_helpers import BOOKS_BILL_PAYMENT_KINDS, BOOKS_ENTRY_MESSAGE
from .petty_cash import REVERSE_FIELDS, REVERSE_TOPUP, TOPUP, TOPUP_FIELDS
from .db import (AccountingEntity,ApprovalTicket,ApprovalTicketItem,Document,GLAccount,TicketRecordLink,TicketRecordEvent,
    Config,Project,ProjectParty,Task,TaskComment,Cost,SiteReport,SchemaSuggestion,Party,FlexibleRecord,
    ChatMessage,NewTypeInbox,SchemaDesign,RecordType,User,add_audit,lock_history_chain,now)
from .ticket_intelligence import source_evidence,review_flags,item_diff,clean_phone
from .project_links import client_record, company_options, matching_clients, projects_for_first_company, validate_project_links
from . import project_membership, project_parties, work_hub_tickets
from . import form_fields
from . import project_budget
from . import roles
from . import task_panel
from . import task_controls
from .work_rules_core import CLOSED_TASK_STATUSES
from .work_rules import WORK_TYPES,WORK_FIELDS   # v0.17: work rules travel on the same approval path
from .time_rules import TIME_TYPES,TIME_FIELDS   # v0.18: time, calendar, rates and estimates on the same path
from .sitework_rules import SITEWORK_TYPES,SITEWORK_FIELDS   # site work: snags, checklists and reports from the site
from .people_rules import PEOPLE_TYPES,PEOPLE_FIELDS,TEAM_TYPE   # v0.88: People tab phase 1, a person's record and the work calendar
from .period_rules import PERIOD_TYPES,PERIOD_FIELDS   # v0.20: area locks, legal holds, party registration type
from .budget_rules import BUDGET_TYPES,BUDGET_FIELDS   # v0.21: budgets and breach acknowledgements
from .taxdata import TAX_TYPES,TAX_FIELDS   # v0.22 foundation: dated tax rule storage (empty)
from .viewspec_rules import VIEW_TYPES,VIEW_FIELDS   # UI-1: stored views with versions
from .client_conversation import CONVERSATION_TYPES,CONVERSATION_FIELDS   # client portal: conversation records with proof tags

RETIRED_TRACKER_FINANCE_KINDS = frozenset({
    'finance_migrate_expenses', 'finance_reverse_expense_migration',
    'finance_pay_legacy_balance', 'finance_reverse_legacy_balance_payment',
})
RETIRED_TRACKER_KINDS = frozenset({'record_cost', 'update_cost', 'record_payment', 'legacy_money_action'}) | RETIRED_TRACKER_FINANCE_KINDS

UNIVERSAL_TYPES={'metadata_summary','metadata_import','intake_file_accept','metadata_type_change','metadata_type_change_undo','metadata_pack_upgrade','metadata_dashboard','metadata_layout','metadata_alias','metadata_type_options','metadata_edge_remove','metadata_report','metadata_pack_install','metadata_type_adopt','metadata_type','metadata_type_extend','metadata_relation','metadata_record','metadata_record_update','metadata_record_delete','metadata_edge','metadata_view','metadata_workflow','metadata_calculation','metadata_document','metadata_document_revision','metadata_document_issue','metadata_document_withdraw'}
FINANCE_TYPES={'finance_setup','finance_po','finance_bill','finance_payment','finance_reverse_payment','finance_reverse_bill','finance_reverse_advance_allocation','finance_reverse_advance','finance_close_period','finance_enable_advances','finance_advance','finance_allocate_advance','finance_enable_inventory','finance_goods_receipt','finance_inventory_bill','finance_material_issue','finance_bank_statement_line','finance_reconcile_bank',
             *CHART_TYPES,
             'finance_open_petty_cash','finance_enable_cash','finance_expense','finance_reverse_expense','finance_correct_expense',
             'finance_reimburse_staff','finance_reverse_staff_payment',TOPUP,REVERSE_TOPUP,CATEGORY_TYPE,CATEGORY_RETIRE_TYPE,FIN_ITEM_TYPE,FIN_ITEM_RETIRE_TYPE} | RETIRED_TRACKER_FINANCE_KINDS | DIRECT_BILL_TYPES | TRANSFER_JOURNAL_TYPES | BANK_FEED_TYPES | ATTACHMENT_TYPES | SALES_QUOTE_TYPES | SALES_INVOICE_TYPES | SALES_RECEIPT_TYPES | NOTE_TYPES | TAX_SETTING_TYPES | RECURRING_BUDGET_TYPES | BOOKS_EXTRA_TYPES
ITEM_TYPES={work_hub_tickets.TYPE}|UNIVERSAL_TYPES|FINANCE_TYPES|WORK_TYPES|SITEWORK_TYPES|TIME_TYPES|PEOPLE_TYPES|PERIOD_TYPES|BUDGET_TYPES|TAX_TYPES|VIEW_TYPES|CONVERSATION_TYPES|set(project_parties.FIELDS)|project_budget.PROJECT_BUDGET_TYPES|{project_membership.TYPE,task_controls.TASK_CONTROLS_TYPE,task_controls.TASK_TEMPLATE_CREATE_TYPE,task_controls.TASK_TEMPLATE_DELETE_TYPE,DOC_CATEGORY_TYPE,'create_project','update_project','create_client','update_client','create_vendor','update_vendor',
            'create_task','update_task','task_comment','record_cost','update_cost','record_payment','legacy_money_action','reverse_saved_ticket',
            'site_update','generic_record','suggest_schema','propose_data_type',form_fields.RULE_TYPE} | form_fields.OWNER_ONLY_TYPES
DEFAULT_POLICY={name:['admin'] for name in ITEM_TYPES}
ALLOWED_FIELDS={
 work_hub_tickets.TYPE: work_hub_tickets.FIELDS,
 project_membership.TYPE: project_membership.FIELDS,
 form_fields.RULE_TYPE: form_fields.RULE_FIELDS,
 form_fields.PERSON_VALUES_TYPE: {'user_id', 'custom'},
 **project_budget.PROJECT_BUDGET_FIELDS,
 task_controls.TASK_CONTROLS_TYPE: {'task_code_prefix','default_view','working_days','personal_task_auto_approve','evidence_required_for_review','evidence_required_types','allow_direct_progress_move','default_checklists'},
 task_controls.TASK_TEMPLATE_CREATE_TYPE: {'name','stage','task_type','title','description','priority','review_requirement','checklist','due_offset_days'},
 task_controls.TASK_TEMPLATE_DELETE_TYPE: {'template_id','id'},
 'create_project':set(form_field_defs.ticket_keys('project')),   # the form's fields plus the ticket-only keys, from the one registry
 'update_project':{'id','name','client','client_phone','location','start_date','amount_paise','stage','company_id','client_id','service_type','cost_centre','contract_value_paise','contract_status','budget_status','project_type','manager','end_date','description','custom'},
 'create_client':{'name','phone','email','gstin','pan','gst_treatment','state_code','billing_address','shipping_address','payment_terms_days','trade'},
 'update_client':{'id','name','phone','email','gstin','pan','gst_treatment','state_code','billing_address','shipping_address','payment_terms_days','trade'},
 'create_vendor':{'name','phone','email','gstin','pan','gst_treatment','state_code','billing_address','shipping_address','payment_terms_days','default_tds_section','bank_account_name','bank_ifsc','bank_masked_number','trade'},
 'update_vendor':{'id','name','phone','email','gstin','pan','gst_treatment','state_code','billing_address','shipping_address','payment_terms_days','default_tds_section','bank_account_name','bank_ifsc','bank_masked_number','trade'},
 'create_task':{'workflow_key', 'workflow_version'} | set(form_field_defs.ticket_keys('task')) | task_panel.EXTRA_TASK_TICKET_FIELDS,
 'update_task':{'id','project','title','assignee','due_date','progress','status','add_time_minutes','custom'} | task_panel.EXTRA_TASK_TICKET_FIELDS,
 'task_comment':{'id','project','note'},
 'record_cost':{'project','kind','title','vendor','amount_paise','payment_mode','date','gst_included','category'},
 'update_cost':{'id','project','kind','title','vendor','amount_paise'},
 'reverse_saved_ticket':{'original_ticket_id','reason','expected_digest'},
 'legacy_money_action':{'record_type','record_id','action','reason','new_amount_paise','expected'},
 'record_payment':{'cost_id','amount_paise','payment_mode','date','idempotency_key'},
 'site_update':{'project','note','date'},
 'generic_record':{'record_type','project','data'},'suggest_schema':{'idea'},
 'propose_data_type':{'inbox_id','design'},
 'metadata_type':{'key','title','fields','description','aliases','approver_roles','company_read_roles','company_propose_roles','label_field','self_read'},
 'metadata_alias':{'kind','alias','target_id','type_key','field_name','option'},
 'metadata_type_change':{'op','type_key','field','new_name','new_type','options','retired_options','units','target','new_title','into','field_map','new_key','condition'},
 'metadata_summary':{'key','title','roles','user_ids','reports','channels','every'},
 'metadata_import':{'intake_id','type_key','project_id','rows','mapping'},'intake_file_accept':{'intake_id','name','project_id','drawing_id','revision'},
 'metadata_type_change_undo':{'change_id'},'metadata_pack_upgrade':{'pack','version','sha256'},
 'metadata_dashboard':{'key','title','roles','tiles'},'metadata_layout':{'type_key','sections','list_columns'},
 'metadata_type_options':{'type_key','approver_roles','company_read_roles','company_propose_roles','label_field','self_read'},
 'metadata_type_extend':{'type_key','fields'},
 'metadata_record_delete':{'type_key','record_id','expected_version'},
 'metadata_relation':{'key','source_type','target_type','inverse_label','cardinality','order_by','label'},
 'metadata_record':{'type_key','project_id','values','links'},
 'metadata_record_update':{'type_key','record_id','expected_version','project_id','values'},
 'metadata_edge':{'relation_key','source_id','target_id'},
 'metadata_edge_remove':{'edge_id','reason'},
 'metadata_report':{'key','title','base','filters','group_by','measures','columns','sort','limit','description','figure','display','visible_to'},
 'metadata_pack_install':{'pack','version','sha256'},
 'metadata_type_adopt':{'type_key'},
 'metadata_view':{'key','type_key','title','filters','columns'},
 'metadata_workflow':{'key','type_key','event','condition','message','action','notify_field'},
 'metadata_calculation':{'key','type_key','title','expression','output','currency'},
 'metadata_document':{'key','type_key','title','kind','columns','total_calculation','branding','sections','aggregations','relation_columns','tax_lines','schedule','summary_mode'},
 'metadata_document_revision':{'template_key','expected_version','definition'},
 'metadata_document_issue':{'template_key','project_id','expected_revision','source_digest'},
 'metadata_document_withdraw':{'template_key','project_id','expected_revision','reason'},
 'finance_setup':{'entity_name','expense_code','ap_code','bank_code','bank_name','bank_masked','project_ids_to_assign','state_code'},
 'finance_open_petty_cash':{'entity_id','user_id'},
 'finance_enable_cash':{'entity_id'},
 CATEGORY_TYPE:CATEGORY_FIELDS,
 CATEGORY_RETIRE_TYPE:CATEGORY_RETIRE_FIELDS,
 FIN_ITEM_TYPE:FIN_ITEM_FIELDS,
 FIN_ITEM_RETIRE_TYPE:FIN_ITEM_RETIRE_FIELDS,
 DOC_CATEGORY_TYPE:DOC_CATEGORY_FIELDS,
 TOPUP:TOPUP_FIELDS,
 REVERSE_TOPUP:REVERSE_FIELDS,
 **DIRECT_BILL_FIELDS,
 **TRANSFER_JOURNAL_FIELDS,
 **BANK_FEED_FIELDS,
 **ATTACHMENT_FIELDS,
 **SALES_QUOTE_FIELDS,
 **SALES_INVOICE_FIELDS,
 **SALES_RECEIPT_FIELDS,
 **NOTE_FIELDS,
 **TAX_SETTING_FIELDS,
 **RECURRING_BUDGET_FIELDS,
 **BOOKS_EXTRA_FIELDS,
 'finance_expense':EXPENSE_FIELDS,
 'finance_reverse_expense':{'expense_id','reason'},
 'finance_correct_expense':CORRECTION_FIELDS,
 'finance_reimburse_staff':PAYMENT_FIELDS,
 'finance_reverse_staff_payment':{'payment_id','reason'},
 'finance_po':{'entity_id','supplier_id','project_id','po_number','amount_paise','lines','receipt_ids','replaces_po_id',*ORDER_DETAIL_FIELDS},
 'finance_bill':{'po_id','invoice_number','amount_paise',*BILL_DATE_FIELDS},
 'finance_payment':{'bill_id','bank_id','paid_through_id','amount_paise','payment_reference','idempotency_key','receipt_ids',*PAYMENT_DATE_FIELDS},
 'finance_reverse_payment':{'payment_id','cash_payment_id','reason'},
 'finance_reverse_bill':{'bill_id','receipt_id','issue_id','reason'},
 'finance_reverse_advance_allocation':{'allocation_id','cash_allocation_id','reason'},
 'finance_reverse_advance':{'advance_id','cash_advance_id','reason'},
 'finance_close_period':{'entity_id','year_month','reason'},
 'finance_enable_advances':{'entity_id','advance_code'},
 'finance_advance':{'entity_id','supplier_id','project_id','bank_id','paid_through_id','amount_paise','payment_reference','idempotency_key',*PAYMENT_DATE_FIELDS},
 'finance_allocate_advance':{'advance_id','cash_advance_id','bill_id','amount_paise','idempotency_key'},
 'finance_enable_inventory':{'entity_id','inventory_code','grni_code'},
 'finance_goods_receipt':{'po_id','po_line_id','receipt_date','quantity','unit_cost_paise','receipt_reference','idempotency_key'},
 'finance_inventory_bill':{'po_id','invoice_number','amount_paise',*BILL_DATE_FIELDS},
 'finance_material_issue':{'po_id','po_line_id','issue_date','quantity','issue_reference','idempotency_key'},
 'finance_bank_statement_line':{'bank_id','booking_date','statement_reference','description','signed_amount_paise','evidence_document_id','evidence_intake_id','closing_balance_paise'},
 'finance_reconcile_bank':{'statement_line_id','journal_id'}}
ALLOWED_FIELDS.update(CHART_FIELDS)   # chart item fields: owned by chart_of_accounts.py
ALLOWED_FIELDS.update(WORK_FIELDS)
ALLOWED_FIELDS.update(SITEWORK_FIELDS)
ALLOWED_FIELDS.update(TIME_FIELDS)
ALLOWED_FIELDS.update(PEOPLE_FIELDS)
ALLOWED_FIELDS.update(PERIOD_FIELDS)
ALLOWED_FIELDS.update(BUDGET_FIELDS)
ALLOWED_FIELDS.update(TAX_FIELDS)
ALLOWED_FIELDS.update(VIEW_FIELDS)
ALLOWED_FIELDS.update(CONVERSATION_FIELDS)
ALLOWED_FIELDS.update(project_parties.FIELDS)


def _default_terms_days():
    from .books_details import DEFAULT_PAYMENT_TERMS_DAYS
    return DEFAULT_PAYMENT_TERMS_DAYS


def policy(db:Session):
    x=db.get(Config,'ticket_approvers');stored={}
    if x:
        try:stored=json.loads(x.value)
        except (ValueError,TypeError):pass
    rules = {t: (['admin'] if t in ('suggest_schema','propose_data_type',form_fields.RULE_TYPE,project_membership.TYPE) or t in form_fields.OWNER_ONLY_TYPES or t in UNIVERSAL_TYPES or t in FINANCE_TYPES else sorted(set(stored.get(t,['admin']))|{'admin'})) for t in ITEM_TYPES}
    return {**rules, **dict.fromkeys((*project_parties.FIELDS, 'sitework_drawing_use'), ['admin', 'manager'])}

# v0.10.0: a type may let managers (or accounts) approve its records and links; types, links
# between types, reports and packs stay Admin-only.
RECORD_KINDS={'metadata_record','metadata_record_update','metadata_record_delete','metadata_edge','metadata_edge_remove'}

def record_type_of(db:Session,item_type:str,data:dict|None):
    from .db import UniversalRelationshipType, UniversalEdge
    data=data or {}
    if item_type in ('metadata_record','metadata_record_update','metadata_record_delete'):
        return db.get(RecordType,data.get('type_key')) if isinstance(data.get('type_key'),str) else None
    if item_type=='metadata_edge':
        rel=db.get(UniversalRelationshipType,data.get('relation_key')) if isinstance(data.get('relation_key'),str) else None
        return db.get(RecordType,rel.source_type) if rel else None
    if item_type=='metadata_edge_remove':
        edge=db.get(UniversalEdge,data.get('edge_id')) if type(data.get('edge_id')) is int else None
        rel=db.get(UniversalRelationshipType,edge.relation_key) if edge else None
        return db.get(RecordType,rel.source_type) if rel else None
    return None

LIMITED_MONEY_TYPES=('finance_expense','finance_reimburse_staff')   # money items a Manager may approve up to the owner's limit
MAX_APPROVAL_LIMIT_PAISE=10**12

def _stored_limits(db:Session)->dict:
    x=db.get(Config,'approval_limits')
    try:data=json.loads(x.value) if x else {}
    except (ValueError,TypeError):return {}
    return data if isinstance(data,dict) else {}

def _clean_limit(value)->int:
    return value if type(value) is int and 0<value<=MAX_APPROVAL_LIMIT_PAISE else 0

def manager_limit_paise(db:Session)->int:
    """The owner-granted per-transaction approval limit for the Manager role, in paise. 0 (the default) means none."""
    return _clean_limit(_stored_limits(db).get('manager_per_transaction_paise',0))

def manager_monthly_paise(db:Session)->int:
    """The owner's optional total a single Manager may approve in a calendar month, in paise. 0 (the default) means no monthly cap."""
    return _clean_limit(_stored_limits(db).get('monthly_per_manager_paise',0))

def _person_entries(db:Session)->dict:
    people=_stored_limits(db).get('people')
    return people if isinstance(people,dict) else {}

def person_entry(db:Session,user_id:int):
    """The owner's own limits for one Manager as (per_transaction_paise, monthly_paise), or None to inherit the role-wide ones.
    Inside an entry, 0 means: per transaction = this person may not approve money; monthly = no monthly cap."""
    e=_person_entries(db).get(str(user_id))
    if not isinstance(e,dict):return None
    def ok(v):return v if type(v) is int and 0<=v<=MAX_APPROVAL_LIMIT_PAISE else 0
    return ok(e.get('per_transaction_paise')),ok(e.get('monthly_paise'))

def effective_limits(db:Session,user_id,role:str):
    """(per_transaction_paise, monthly_paise) that apply to this person. A personal entry overrides the role-wide limits."""
    if role!='manager':return 0,0
    own=person_entry(db,user_id) if user_id is not None else None
    return own if own is not None else (manager_limit_paise(db),manager_monthly_paise(db))

def over_limit_words(db:Session,user,item)->str:
    """Why a manager with an approval limit cannot approve this money request: over the limit, or a kind the limit does not cover."""
    from .approval_facts import line_total
    from .money_format import inr
    limit=effective_limits(db,user.id,user.role)[0]
    data=item.after_data if isinstance(item.after_data,dict) else {}
    amount=line_total(item) or data.get('amount_paise')
    if not limit or type(amount) is not int:return ''
    if item.item_type in LIMITED_MONEY_TYPES:
        return f'This is {inr(amount)} and you can approve up to {inr(limit)}, so it waits for the owner.' if amount>limit else ''
    return (f'You can approve expenses and staff repayments up to {inr(limit)}. This is a different kind of request '
            f'({inr(amount)}), so it waits for the owner.')

def approved_this_month_paise(db:Session,user_id:int, *, at=None, exclude_item_id=None)->int:
    """Count approvals in the studio's calendar month (the Studio time zone setting), including approved drafts."""
    from datetime import timezone
    from .time_rules import studio_zone
    start=(at or now()).astimezone(studio_zone()).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    start=start.astimezone(timezone.utc)
    total=0
    approved=select(ApprovalTicketItem).join(ApprovalTicket).where(
        ApprovalTicketItem.decided_by==user_id,ApprovalTicketItem.status=='approved',
        ApprovalTicketItem.item_type.in_(LIMITED_MONEY_TYPES),
        (ApprovalTicketItem.decided_at>=start) | (
            ApprovalTicketItem.decided_at.is_(None) & (ApprovalTicketItem.created_at>=start)
            & ApprovalTicket.status.not_in(['committed','reversed'])))
    if exclude_item_id is not None:
        approved=approved.where(ApprovalTicketItem.id!=exclude_item_id)
    for item in db.scalars(approved):
        amount=(item.after_data or {}).get('amount_paise')
        if type(amount) is int:total+=amount
    return total

def lock_approver(db:Session,user_id:int)->None:
    """On PostgreSQL, serialise one manager's approvals until the transaction ends, so two approvals at once
    cannot both read the same total. SQLite runs one writer at a time, so nothing is needed there."""
    if db.get_bind().dialect.name=='postgresql':
        db.execute(text('SELECT pg_advisory_xact_lock(:k)'),{'k':int(user_id)+7_000_000})

@event.listens_for(Session, 'before_flush')
def _next_request_number(session, flush_context, instances):
    """Request numbers run on without gaps. PostgreSQL's own counter moves on even when a form is refused and nothing is saved,
    so the number is taken here, under the lock that every request already holds while it is written. SQLite counts this way itself."""
    new = [o for o in session.new if type(o) is ApprovalTicket and o.id is None]
    if not new or session.get_bind().dialect.name != 'postgresql':
        return
    lock_history_chain(session)
    last = session.connection().scalar(select(func.max(ApprovalTicket.id))) or 0
    for offset, ticket in enumerate(new, 1):
        ticket.id = last + offset
    # Keep PostgreSQL's own counter at or past the last number, for anything that still asks it for one.
    session.execute(text("SELECT setval(pg_get_serial_sequence('approval_tickets', 'id'), :n)"), {'n': last + len(new)})


def visible_ticket_query(user):
    query = select(ApprovalTicket)
    if user is None or user.role == 'admin':
        return query
    if user.role != 'manager':
        return query.where(ApprovalTicket.submitter_id == user.id)
    private = select(ApprovalTicketItem.id).where(
        ApprovalTicketItem.ticket_id == ApprovalTicket.id,
        ApprovalTicketItem.item_type.in_(form_fields.PRIVATE_TYPES),
    ).exists()
    return query.where(~private)


# F15: a person's own time (log, edit, submit) and a manager's or owner's decision on it (approve, send back, reject)
# save in one step. The time rules still check who may do what; nothing here widens them.
TIME_OWN_TYPES = frozenset({'time_log', 'time_edit', 'time_submit'})
TIME_DECISION_TYPES = frozenset({'time_approve', 'time_reject', 'time_send_back'})
DIRECT_SAVE_OPERATIONAL_TYPES = frozenset({'create_task', 'update_task', 'site_update'}) | TIME_OWN_TYPES | TIME_DECISION_TYPES | SITEWORK_TYPES
BATCH_BLOCKING_FLAGS = ('possible_duplicate', 'near_match_existing', 'unusually_high_amount', 'amount_from_file')


def has_blocking_flags(item) -> bool:
    """True when an item carries a warning flag that requires individual human review."""
    raw = item.get('flags') if isinstance(item, dict) else getattr(item, 'flags', None)
    text = ' '.join(str(f).casefold() for f in (raw or []))
    return any(flag in text for flag in BATCH_BLOCKING_FLAGS)


def can_direct_save_operational(db: Session, user, item_type: str, item) -> bool:
    """Routine human-entered operational work (tasks and site updates) may save in one step
    through an auto-approved ticket when the user is authorized for that action and the item
    carries no warning flags. Money, AI chat proposals, schema, and roles never use this lane."""
    if user is None or item is None or item_type not in DIRECT_SAVE_OPERATIONAL_TYPES:
        return False
    if has_blocking_flags(item):
        return False
    data = item.get('after') if isinstance(item, dict) else getattr(item, 'after_data', None)
    if not isinstance(data, dict):
        return False
    if item_type == 'create_task':
        if task_panel.is_personal_task_data(data):
            return task_controls.personal_task_can_self_approve(db, user.role)
        return user.role in roles.TASK_CREATE_ROLES
    if item_type == 'update_task':
        existing = db.get(Task, data['id']) if type(data.get('id')) is int else None
        if existing and existing.project_id is None:
            return existing.created_by_id == user.id and task_controls.personal_task_can_self_approve(db, user.role)
        return user.role in roles.TASK_UPDATE_ROLES
    if item_type == 'site_update':
        return user.role in roles.SITE_UPDATE_ROLES
    if item_type in SITEWORK_TYPES:
        from .sitework_rules import saves_directly
        return saves_directly(item_type, data, user.role)
    if item_type in TIME_OWN_TYPES:
        return user.role in ('admin', 'manager', 'architect', 'site_engineer')
    if item_type in TIME_DECISION_TYPES:
        return user.role in roles.MANAGE_ROLES
    return False


def can_review(db:Session,role:str,item_type:str,item=None,user_id=None):
    # Every supported policy already includes the owner. Avoid rebuilding the
    # complete stored-policy map for each item; other roles still read it.
    if role=='admin' and item_type in ITEM_TYPES:return True
    if db.info.get('auto_approve_view') and item_type in VIEW_TYPES and item is not None:   # a server-side automatic approval of a person's own personal view
        from .viewspec_rules import auto_eligible_item
        return auto_eligible_item(db,item)
    if db.info.get('direct_save_operational') and item_type in DIRECT_SAVE_OPERATIONAL_TYPES and item is not None:
        return True
    if item_type in ('create_task', 'update_task') and item is not None and user_id is not None:
        data = item.get('after') if isinstance(item, dict) else getattr(item, 'after_data', None)
        if task_panel.is_personal_task_data(data):
            tid = item.get('ticket_id') if isinstance(item, dict) else getattr(item, 'ticket_id', None)
            ticket = db.get(ApprovalTicket, tid) if tid else None
            if ticket and ticket.submitter_id == user_id and task_controls.personal_task_can_self_approve(db, role):
                return True
        elif item_type == 'update_task' and isinstance(data, dict) and type(data.get('id')) is int:
            existing = db.get(Task, data['id'])
            if existing and existing.project_id is None and existing.created_by_id == user_id and task_controls.personal_task_can_self_approve(db, role):
                return True
            if existing and role in ('manager', 'architect', 'site_engineer') and task_controls.get_controls(db).get('allow_direct_progress_move', True):
                non_status = set(data.keys()) - {'id', 'project', 'title', 'status', 'progress'}
                if not non_status and data.get('status') in ('open', 'in_progress', 'blocked'):
                    return True
    if item_type in ('people_leave_request','people_attendance_fix') and item is not None and user_id is not None:   # v0.91/v0.92: a manager decides someone else's leave or attendance fix
        from .people_leave import may_approve
        if may_approve(db,role,item,user_id):return True
    if item_type == 'create_project' and item is not None:
        data = item.get('after') if isinstance(item, dict) else item.after_data
        if (data or {}).get('project_plan') and not can_review(db, role, 'work_apply_template', user_id=user_id):
            return False
    if role in policy(db).get(item_type,[]):return True
    if role=='manager' and item_type in LIMITED_MONEY_TYPES and item is not None:   # v0.25: owner-granted limit; off unless the owner sets one
        data=item.get('after') if isinstance(item,dict) else getattr(item,'after_data',None)
        amount=data.get('amount_paise') if isinstance(data,dict) else None
        limit=effective_limits(db,user_id,'manager')[0]
        if limit and type(amount) is int and 0<amount<=limit:return True
    if item_type=='finance_po' and role=='manager' and item is not None:   # owner rule: a manager may approve a PO with no new vendor, no higher rate and no quantity over the estimate
        data=item.get('after') if isinstance(item,dict) else getattr(item,'after_data',None)
        from .po_rules import reasons_for
        return isinstance(data,dict) and not reasons_for(db,data)
    if item is not None and item_type in RECORD_KINDS:
        rt=record_type_of(db,item_type,getattr(item,'after_data',None) if not isinstance(item,dict) else item.get('after'))
        return rt is not None and role in ((rt.design or {}).get('approver_roles') or [])
    return False

def get_ticket(db:Session,session_id:str,user_id:int):
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==session_id))
    if ticket and ticket.submitter_id!=user_id:raise ValueError('Conversation belongs to another user')
    return ticket

def _shown(key, value):
    from .money_format import inr
    from .task_panel import TASK_STATUSES
    if value in (None, ''):return 'empty'
    if key.endswith('_paise') and type(value) is int:return inr(value)
    return dict(TASK_STATUSES).get(value, str(value)[:80]) if key == 'status' else str(value)[:80]


def changed_fields(before, after) -> set:
    """The fields a request really changes. A form often sends every box, and the ones left alone must neither clash with
    someone else's newer change nor put the old value back."""
    return {k for k in after if k != 'id' and (k not in before or before[k] != after[k])}


def _refuse_if_overtaken(before, after, latest):
    """Two people changed the same thing: say what it is now, so the approver can decide. Other boxes changing is fine."""
    clash = [k for k in sorted(changed_fields(before, after)) if k in before
             and latest.get(k) != before[k] and latest.get(k) != after[k]]
    if clash:
        from .chat_ux import FIELD_LABELS
        what = '; '.join(f'{FIELD_LABELS.get(k, k.replace("_", " ").capitalize())} was {_shown(k, before[k])} and is now '
                         f'{_shown(k, latest.get(k))}, and this request would make it {_shown(k, after[k])}' for k in clash[:3])
        raise ValueError(f'Someone else changed this after the request was sent: {what}. Reject this request, '
                         'and send the change again if it is still wanted.')


def snapshot_for_edit(db,kind,data):
    id_=data.get('id')
    model={'update_project':Project,'update_task':Task,'update_cost':Cost,
           'update_client':Party,'update_vendor':Party}.get(kind)
    if model is None or not isinstance(id_,int):return None
    obj=db.get(model,id_)
    if not obj or getattr(obj,'deleted_at',None):return None
    if kind in ('update_client','update_vendor') and obj.kind!=kind.split('_')[1]:return None
    fields=ALLOWED_FIELDS[kind]-{'id','project'}
    out={key:getattr(obj, 'budget_paise' if key=='amount_paise' and kind=='update_project' else key, None)
         for key in fields if key in {'name','client','client_phone','location','start_date','amount_paise','stage','company_id','client_id','title','assignee','due_date','progress','status','kind','vendor','phone','email','gstin','pan','gst_treatment','state_code','billing_address','shipping_address','payment_terms_days','default_tds_section','bank_account_name','bank_ifsc','bank_masked_number','trade',
                                       'contract_value_paise','contract_status','budget_status','service_type','cost_centre','project_type','manager','end_date'}}
    if kind=='update_cost':
        # v0.9.4 (review M3): "before" is the amount after earlier corrections, not the first figure.
        from .main import cost_net
        out['amount_paise']=cost_net(db,obj)
    out['id']=id_
    return out

# A valid Indian GSTIN: state code, PAN, entity number, Z, check character. The one pattern for saved suppliers and
# clients and for a GSTIN read from a bill photo (bill_photo.py).
GSTIN_PATTERN = r'[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]'


CHAT_USED = 'A change from this chat is already saved. Start a new chat for the next one.'


def add_proposal(db:Session,session,intent:str,data:dict,source_message_id:int,provider='demo', *, hub_before=None):
    if intent == work_hub_tickets.TYPE:
        if hub_before is None or work_hub_tickets.snapshot(db, session.user_id, data) != hub_before:
            raise ValueError('Open Ask Sensy and prepare a fresh Work Hub proposal.')
    if intent in RETIRED_TRACKER_KINDS:
        raise ValueError(BOOKS_ENTRY_MESSAGE)
    if intent not in ITEM_TYPES:raise ValueError('Unsupported ticket item type')
    staged_receipts = db.info.get('chat_receipts')
    if staged_receipts and staged_receipts[0] == source_message_id:
        from .expense_images import BOOKS_ITEM_KINDS

        if intent in BOOKS_ITEM_KINDS:
            data = {**data, 'receipt_ids': staged_receipts[1]}
    if set(data)-ALLOWED_FIELDS[intent]:
        raise ValueError('AI returned unsupported fields for this item')
    if intent in BOOKS_BILL_PAYMENT_KINDS:
        from .accounting_kernel import validate_finance_item
        from .bill_payment_drafts import check_reservation, complete
        from .db import User
        from .main import _lock_ticket_changes
        from .purchase_path import enforce

        if complete(data):
            _lock_ticket_changes(db)
            enforce(db, intent, data)
            validate_finance_item(db, intent, data, db.get(User, session.user_id))
            check_reservation(db, intent, data)
    if intent == 'create_project':
        data = dict(data)
        if data.get('company_id') in (None, ''):   # an empty company field counts as not chosen
            data.pop('company_id', None)
            companies = company_options(db)
            if len(companies) == 1:
                data['company_id'] = companies[0]
        if 'client_id' not in data and data.get('client'):
            clients = matching_clients(db, data['client'])
            if len(clients) == 1:
                data['client_id'] = clients[0].id
    if intent in ('sales_quote', 'sales_invoice', 'sales_advance', 'sales_credit_note'):
        if data.get('client_id') is None and type(data.get('project_id')) is int:
            project = db.get(Project, data['project_id'])
            if project and not project.deleted_at and project.client_id is not None:
                data = {**data, 'client_id': project.client_id}
    if intent == 'finance_setup':
        projects = projects_for_first_company(db)
        if projects:
            data = {**data, 'project_ids_to_assign': [project.id for project in projects]}
    ticket=get_ticket(db,session.id,session.user_id)
    if ticket and ticket.status in ('committed','reversed'):
        raise ValueError(CHAT_USED)
    if not ticket:
        ticket=ApprovalTicket(session_id=session.id,submitter_id=session.user_id,status='draft')
        db.add(ticket);db.flush()
    first=db.get(ChatMessage,source_message_id)
    if not ticket.summary:ticket.summary=(first.content if first else 'Conversation proposal')[:500]
    before=hub_before if intent == work_hub_tickets.TYPE else snapshot_for_edit(db,intent,data)
    flags=review_flags(db,intent,data) if intent not in CHART_TYPES else []
    if intent in ('finance_expense', 'finance_po', 'finance_bill', 'finance_direct_bill', 'record_cost'):
        pid = data.get('project_id')
        if pid is None and data.get('project'):
            proj = _find_project(db, data.get('project'))
            pid = proj.id if proj else None
        if isinstance(pid, int):
            rem = project_budget.no_budget_reminder(db, pid)
            if rem:
                flags.append(rem)
    if before is None and intent.startswith('update_'):flags.append('MISSING: verified existing record ID')
    if provider=='demo':flags.append('Offline interpreter: limited language recognition')
    if intent in ('suggest_schema','propose_data_type'):flags.append('Schema suggestion only; ADMIN approval required; no DDL')
    if intent=='generic_record' and str(data.get('record_type')) in ('task_update','task_progress'):
        # v0.9.2 (audit N-03): say plainly that a progress NOTE does not move any task.
        flags.append('Progress note only: no matching open task was found, so no task is changed')
    evidence=source_evidence(db,session.id,data,intent) if intent not in CHART_TYPES else {}
    item=ApprovalTicketItem(ticket_id=ticket.id,item_type=intent,before_data=before,
       after_data=dict(data),flags=list(dict.fromkeys(flags)),field_evidence=evidence,
       status='pending',source_message_id=source_message_id)
    db.add(item);db.flush()
    if intent=='finance_text_entry':
        from .finance_review import refresh
        refresh(db,item)
    return ticket,item

def _client_for_typed_name(db, item, name, phone=''):
    """The contact for a client name typed on a project: the one with exactly that name, or a new client contact
    that the same ticket creates (and can undo)."""
    matches = matching_clients(db, name)
    if matches:
        return matches[0]
    party = Party(kind='client', name=name.strip(), phone=phone or '')
    db.add(party); db.flush()
    db.add(TicketRecordLink(ticket_id=item.ticket_id, item_id=item.id, entity_type='party', entity_id=party.id))
    db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type='party', entity_id=party.id, operation='create'))
    return party


def _find_project(db,reference):
    if isinstance(reference,int):
        from .finance_helpers import resolve_project
        return resolve_project(db, reference)
    matches=db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()
    return next((p for p in matches if p.name.casefold()==str(reference or '').strip().casefold()),None)

def _valid_phone(value):
    if value:clean_phone(value)

def payment_request_key(item):
    return (item.after_data or {}).get('idempotency_key')or f'ticket-{item.ticket_id}-item-{item.id}'


REVIEW_NEEDED_WORDS = {'internal': 'an internal review', 'client': 'the client\'s approval',
                       'internal_and_client': 'an internal review and the client\'s approval'}


def _review_done_first(d, existing):
    """A task that needs a review or the client's approval is finished by approving the review, not by marking it done."""
    if d.get('status') != 'done' or existing.status == 'done':
        return
    need = d.get('review_requirement', existing.review_requirement) or 'none'
    stage = d.get('review_stage', existing.review_stage) or ''
    if need in REVIEW_NEEDED_WORDS and stage != 'approved':
        raise ValueError(f'This task needs {REVIEW_NEEDED_WORDS[need]} before it is done. Send it for review instead.')


def _site_report_date_ok(value):
    """A site report may be written for today or an earlier day, never a later one. Blank means the day it is saved."""
    if value in (None, ''):
        return
    from datetime import date as _date
    from .chart_of_accounts import local_today
    try:
        day = _date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        day = None
    if day is None:
        raise ValueError('Enter the report date as a calendar date.')
    if day.year < 2000:
        raise ValueError('Check the year of the report date.')
    if day > local_today():
        raise ValueError('A site report cannot be dated after today.')


def _project_dates_in_order(db, d, kind):
    """A project's target end date cannot be before its start date. An edit is checked with the dates it leaves in place."""
    project = db.get(Project, d.get('id')) if kind == 'update_project' and type(d.get('id')) is int else None
    start = d['start_date'] if 'start_date' in d else (project.start_date if project else None)
    end = d['end_date'] if 'end_date' in d else (project.end_date if project else None)
    start, end = str(start or '').strip(), str(end or '').strip()
    if start and end and end < start:
        raise ValueError('The target end date cannot be before the start date.')


def _trade_spelling(db, name):
    from .trade_list import listed
    return listed(db, name) or name or ''


def validate_item(db:Session,item):
    if item.item_type == work_hub_tickets.TYPE:
        work_hub_tickets.validate(db, item)
        return item.after_data
    from .expense_images import ADDITIONAL_RECEIPT_KINDS, validate_receipts

    if item.item_type in ADDITIONAL_RECEIPT_KINDS and 'receipt_ids' in item.after_data:
        from .expense_entry import submitter

        validate_receipts(db, item.after_data['receipt_ids'], submitter(db, item))
    if item.item_type in RETIRED_TRACKER_KINDS:
        raise ValueError(BOOKS_ENTRY_MESSAGE)
    if item.item_type == project_budget.BUDGET_FROM_INVOICE_TYPE:
        return project_budget.validate_budget_from_invoice(db, item.after_data or {})
    if item.item_type == project_budget.PROJECT_CONTROLS_TYPE:
        return project_budget.validate_controls(item.after_data or {})
    if item.item_type == task_controls.TASK_CONTROLS_TYPE:
        return task_controls.validate_controls(item.after_data or {})
    if item.item_type == task_controls.TASK_TEMPLATE_CREATE_TYPE:
        return task_controls.validate_template(item.after_data or {})
    if item.item_type == task_controls.TASK_TEMPLATE_DELETE_TYPE:
        tid = (item.after_data or {}).get('template_id') or (item.after_data or {}).get('id')
        if not isinstance(tid, int):
            raise ValueError('template_id is required')
        return {'template_id': tid}
    if item.item_type in FINANCE_TYPES:
        project_budget.check_invoice_only_payment(db, item.item_type, item.after_data or {})
    if item.item_type == form_fields.RULE_TYPE:
        return form_fields.validate_rule(db, item.after_data or {})
    if item.item_type == form_fields.PERSON_VALUES_TYPE:
        return form_fields.validate_person_values(db, item.after_data or {})
    if item.item_type == project_membership.TYPE:
        return project_membership.validate(db, item)
    if item.item_type in project_parties.FIELDS:
        return project_parties.validate(db, item.item_type, item.after_data or {})
    if item.item_type in BOOKS_BILL_PAYMENT_KINDS:
        from .bill_payment_drafts import check_reservation

        check_reservation(db, item.item_type, item.after_data or {}, skip_item_id=item.id)
    if item.item_type == 'finance_project_company':
        raise ValueError('Set the company on the project instead.')
    if item.item_type == 'finance_correct_expense':
        from .expense_entry import correction_details, submitter

        return correction_details(db, item.after_data or {}, submitter(db, item))
    if item.item_type == TOPUP:
        from .petty_cash import requester, validate

        return validate(db, item.after_data or {}, requester(db, item))
    if item.item_type in TRANSFER_JOURNAL_TYPES:
        from .transfers_journals import submitter as tj_submitter, validate as validate_tj
        validate_tj(db, item.item_type, item.after_data or {}, tj_submitter(db, item))
        return
    if item.item_type in BANK_FEED_TYPES:
        from .bank_feed import validate as validate_bf
        validate_bf(db, item.item_type, item.after_data or {})
        return
    if item.item_type in ATTACHMENT_TYPES:
        from .finance_attachments import validate as validate_att
        validate_att(db, item.item_type, item.after_data or {})
        return
    if item.item_type in SALES_QUOTE_TYPES:
        from .sales_quotes import validate as validate_sq
        validate_sq(db, item.item_type, item.after_data or {})
        return
    if item.item_type in SALES_INVOICE_TYPES:
        from .sales_invoices import validate as validate_si
        validate_si(db, item.item_type, item.after_data or {})
        return
    if item.item_type in SALES_RECEIPT_TYPES:
        from .sales_receipts import validate as validate_sr
        validate_sr(db, item.item_type, item.after_data or {})
        return
    if item.item_type in NOTE_TYPES:
        from .credit_debit_notes import validate as validate_cdn
        validate_cdn(db, item.item_type, item.after_data or {})
        return
    if item.item_type in TAX_SETTING_TYPES:
        from .tax_engine import validate_setting
        validate_setting(db, item.item_type, item.after_data or {})
        return
    if item.item_type in RECURRING_BUDGET_TYPES:
        from .recurring_budgets import validate as validate_rb
        validate_rb(db, item.item_type, item.after_data or {})
        return
    if item.item_type in BOOKS_EXTRA_TYPES:
        from .books_extras import validate as validate_bx
        validate_bx(db, item.item_type, item.after_data or {})
        return
    if item.item_type in DIRECT_BILL_TYPES:
        from .direct_bills import submitter as bill_submitter, validate as validate_direct_bill
        validate_direct_bill(db, item.item_type, item.after_data or {}, bill_submitter(db, item))
        return
    if item.item_type in ('finance_expense', 'finance_reimburse_staff'):
        from .accounting_kernel import validate_finance_item
        from .expense_entry import submitter
        validate_finance_item(db, item.item_type, item.after_data or {}, submitter(db, item))
        return
    if item.item_type in WORK_TYPES:
        from .work_rules import validate as validate_work
        return validate_work(db,item)
    if item.item_type in SITEWORK_TYPES:
        from .sitework_rules import validate as validate_sitework
        return validate_sitework(db,item)
    if item.item_type in TIME_TYPES:
        from .time_rules import validate as validate_time
        return validate_time(db,item)
    if item.item_type in PEOPLE_TYPES:
        from .people_rules import validate as validate_people
        return validate_people(db,item)
    if item.item_type in PERIOD_TYPES:
        from .period_rules import validate as validate_period
        return validate_period(db,item)
    if item.item_type in BUDGET_TYPES:
        from .budget_rules import validate as validate_budget
        return validate_budget(db,item)
    if item.item_type in TAX_TYPES:
        from .taxdata import validate as validate_tax
        return validate_tax(db,item)
    if item.item_type in VIEW_TYPES:
        from .viewspec_rules import validate as validate_view
        return validate_view(db,item)
    if item.item_type in CONVERSATION_TYPES:
        from .client_conversation import validate as validate_conversation
        return validate_conversation(db,item)
    if item.item_type=='finance_bank_statement_line':
        from .period_rules import check_bank_line_date
        check_bank_line_date(db,item.after_data or {})   # v0.20: a bank month locked by the owner refuses new lines
    if item.item_type in UNIVERSAL_TYPES:
        from . import universal_engine as u
        d=item.after_data or {}
        if item.item_type=='metadata_type':return u.validate_type(db,d)
        if item.item_type=='metadata_type_extend':return u.validate_type_extension(db,d)
        if item.item_type=='metadata_type_options':return u.validate_type_options_change(db,d)
        if item.item_type=='metadata_alias':
            from .ai_wiring import validate_alias
            return validate_alias(db,d)
        if item.item_type=='metadata_summary':
            from .improve_wiring import validate_summary
            return validate_summary(db,d)
        if item.item_type in ('metadata_import','intake_file_accept'):
            from . import intake_wiring as iw
            return iw.validate_import(db,d) if item.item_type=='metadata_import' else iw.validate_file_accept(db,d)
        if item.item_type in ('metadata_type_change','metadata_type_change_undo','metadata_pack_upgrade'):
            from . import restructure_wiring as rw
            if item.item_type=='metadata_type_change':return rw.validate_change(db,d)
            if item.item_type=='metadata_type_change_undo':return rw.validate_undo(db,d)
            return rw.validate_pack_upgrade(db,d)
        if item.item_type in ('metadata_dashboard','metadata_layout'):
            from . import views_wiring as vw
            return (vw.validate_dashboard if item.item_type=='metadata_dashboard' else vw.validate_layout)(db,d)
        if item.item_type=='metadata_record_delete':return u.validate_delete(db,d)
        if item.item_type=='metadata_relation':return u.validate_relation_type(db,d)
        if item.item_type in ('metadata_record','metadata_record_update'):
            return u.validate_record_item(db,d,update=item.item_type=='metadata_record_update',asker=u._asked_by(db,item))
        if item.item_type=='metadata_edge':return u.validate_edge_item(db,d)
        if item.item_type=='metadata_edge_remove':return u.validate_edge_remove(db,d)
        if item.item_type in ('metadata_report','metadata_pack_install','metadata_type_adopt'):
            from . import graph_query
            return graph_query.validate_item(db,item.item_type,d)
        if item.item_type=='metadata_view':return u.validate_view(db,d)
        if item.item_type=='metadata_workflow':return u.validate_workflow(db,d)
        if item.item_type in ('metadata_document_revision','metadata_document_issue','metadata_document_withdraw'):
            from . import document_lifecycle as doc
            return {'metadata_document_revision':doc.validate_definition_revision,
                    'metadata_document_issue':doc.validate_issue,
                    'metadata_document_withdraw':doc.validate_withdraw}[item.item_type](db,d)
        if item.item_type in ('metadata_calculation','metadata_document'):
            from . import universal_logic_docs as logic
            return logic.validate_calculation(db,d) if item.item_type=='metadata_calculation' else logic.validate_document(db,d)
    if item.item_type in FINANCE_TYPES and (item.field_evidence or {}).get('finance_source'):
        from .finance_intake import validate_source
        validate_source(db,item)
    if item.item_type in CHART_TYPES or item.item_type in FINANCE_TYPES:
        # v0.16.0: one purchase path per company (purchase orders and bills, OR typed entries).
        from .purchase_path import enforce
        enforce(db,item.item_type,item.after_data or {})
    if item.item_type in CHART_TYPES:
        from . import chart_of_accounts
        return chart_of_accounts.validate(db,item.item_type,item.after_data or {},item.ticket_id)
    if item.item_type in FINANCE_TYPES:
        from .accounting_kernel import validate_finance_item
        return validate_finance_item(db,item.item_type,item.after_data or {})

    d=item.after_data or {};kind=item.item_type
    if kind=='reverse_saved_ticket':
        from .ticket_reversal import validate
        return validate(db,d)
    if not isinstance(d,dict) or set(d)-ALLOWED_FIELDS.get(kind,set()):raise ValueError('Unrecognized ticket data')
    if kind.startswith('update_'):
        if not item.before_data or type(d.get('id')) is not int:
            raise ValueError('Verified original record reference is required')
        latest=snapshot_for_edit(db,kind,d)
        if latest is None:raise ValueError('This record was deleted after the request was sent. Reject this request.')
        _refuse_if_overtaken(item.before_data,d,latest)
        if kind=='update_task':
            from .work_rules import check_task_update
            check_task_update(db,d)   # v0.17: a hard dependency that is still open blocks closing
        if 'custom' in d and kind in form_fields.UPDATE_TICKET_FORMS:
            form_fields.checked_custom_update(db, form_fields.UPDATE_TICKET_FORMS[kind], d['custom'])
    if kind in ('create_project','update_project'):
        if kind == 'create_project':
            form_fields.details(d, form_fields.PROJECT_FIELDS)
            form_fields.checked_custom_values(db, 'project', d)
            if 'project_plan' in d:
                from .work_rules import new_project_plan
                new_project_plan(db, item)
            if 'milestones' in d:
                from .work_rules import new_project_milestones
                new_project_milestones(d['milestones'])
        name=d.get('name')
        if (kind=='create_project' or 'name' in d) and (not isinstance(name,str) or len(name.strip())<2):
            raise ValueError('Enter a project name of at least 2 characters.')
        if name is not None and len(str(name))>200:raise ValueError('Keep the project name to 200 characters or fewer.')
        if kind=='create_project' and any(p.name.casefold()==name.strip().casefold() for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)))):
            raise ValueError(f'A project named "{name.strip()}" already exists. Choose another name.')
        if kind=='update_project':
            form_fields.details({k: d[k] for k in form_fields.PROJECT_FIELDS if k in d}, form_fields.PROJECT_FIELDS)
        _project_dates_in_order(db, d, kind)
        stage_before = (item.before_data or {}).get('stage') if kind == 'update_project' else None
        if d.get('stage') and d['stage'] != stage_before:      # an older project may keep the stage it already has
            if project_budget.known_stage(d['stage']) is None:
                raise ValueError(f'Choose a project stage: {", ".join(project_budget.PROJECT_STAGES)}.')
        if kind=='update_project' and isinstance(name,str) and any(p.id!=d.get('id') and p.name.casefold()==name.strip().casefold()
                                                                   for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)))):
            raise ValueError('Another project already has this name')   # v0.9.4 (review M4)
        _valid_phone(d.get('client_phone'))
        amount=d.get('amount_paise')
        if amount is not None and (not isinstance(amount,int) or isinstance(amount,bool) or amount<0):raise ValueError('Enter the budget as an amount of zero or more.')
        if d.get('contract_value_paise') is not None and (not isinstance(d['contract_value_paise'], int) or isinstance(d['contract_value_paise'], bool) or d['contract_value_paise'] < 0):
            raise ValueError('Enter the client contract value as an amount of zero or more.')
        if d.get('contract_status') and d['contract_status'] not in project_budget.CONTRACT_STATUSES:
            raise ValueError('Choose the contract value status: not decided yet, estimated, or finalised.')
        if kind=='update_project' and not item.before_data:raise ValueError('Existing project ID required')
        project = db.get(Project, d['id']) if kind == 'update_project' else None
        validate_project_links(db, d, project)
    elif kind in ('create_client','update_client','create_vendor','update_vendor'):
        import re as _re
        if not isinstance(d.get('name'),str) or len(d['name'].strip())<2:raise ValueError('Client/supplier name required')
        _valid_phone(d.get('phone'))
        if kind.startswith('update_') and not item.before_data:raise ValueError('Existing party ID required')
        from . import validators as _validators
        unchanged = item.before_data or {}      # an old record can still be edited; only a new value is checked
        if kind.endswith('_vendor'):
            from .trade_list import check as check_trade
            check_trade(db, d.get('trade'), unchanged.get('trade'))
        if str(d.get('email') or '').strip() and d['email'] != unchanged.get('email'):
            _validators.email(d['email'])
        gst_t = str(d.get('gst_treatment') or ('registered_regular' if str(d.get('gstin') or '').strip() else 'unregistered')).strip().lower()
        if gst_t not in ('registered_regular','registered_composition','unregistered','overseas','consumer'):
            raise ValueError('Choose a valid GST treatment (registered_regular, registered_composition, unregistered, overseas, consumer)')
        gstin = str(d.get('gstin') or '').strip().upper()
        if gst_t in ('registered_regular','registered_composition') and not gstin:
            raise ValueError('GSTIN is mandatory for GST-registered suppliers and clients')
        was = (str(unchanged.get('gst_treatment') or 'unregistered').lower(), str(unchanged.get('gstin') or '').strip().upper())
        if gstin and gst_t in ('unregistered', 'consumer') and (not unchanged or (gst_t, gstin) != was):
            # Somebody with a GSTIN is registered. Marked Unregistered, GST on their bill was still claimed.
            raise ValueError('This contact has a GSTIN, so they are registered for GST. Choose Registered, or clear the GSTIN.')
        if gstin and not _re.fullmatch(GSTIN_PATTERN, gstin):
            raise ValueError('Enter a valid 15-character Indian GSTIN (for example 29ABCDE1234F1ZW)')
        if gstin and gstin != str(unchanged.get('gstin') or '').strip().upper():
            from .tax_engine import check_gstin
            check_gstin(gstin)
        pan = str(d.get('pan') or '').strip().upper()
        if pan and not _re.fullmatch(r'[A-Z]{5}[0-9]{4}[A-Z]', pan):
            raise ValueError('Enter a valid 10-character PAN (for example ABCDE1234F)')
        sc = str(d.get('state_code') or '').strip()
        if sc and (len(sc) != 2 or not sc.isdigit()):
            raise ValueError('State code must be a 2-digit GST state code (for example 29)')
        from .gst_states import is_state_code
        if sc and sc != str(unchanged.get('state_code') or '') and not is_state_code(sc):
            raise ValueError(f'{sc} is not a GST state code (for example 29 is Karnataka).')
        before = (item.before_data or {}) if kind.startswith('update_') else {}
        if any(k in d and str(d.get(k) or '').strip().upper() != str(before.get(k) or '').strip().upper()
               for k in ('gstin', 'pan', 'state_code')):
            # A GSTIN holds the state code (its first 2 characters) and the PAN (characters 3 to 12). GST and TDS
            # use the state code and PAN, so they must agree with it. An edit is checked with what it leaves in place.
            merged = {**before, **d}
            m_gstin = str(merged.get('gstin') or '').strip().upper()
            if len(m_gstin) == 15:
                m_sc = str(merged.get('state_code') or '').strip()
                if m_sc and m_sc != m_gstin[:2]:
                    raise ValueError(f'The GSTIN starts with {m_gstin[:2]}, so the state code must be {m_gstin[:2]}, not {m_sc}. '
                                     'Correct whichever one is wrong.')
                m_pan = str(merged.get('pan') or '').strip().upper()
                if m_pan and m_pan != m_gstin[2:12]:
                    raise ValueError(f'The PAN must be {m_gstin[2:12]}, the same as characters 3 to 12 of the GSTIN. '
                                     'Correct whichever one is wrong.')
        if 'payment_terms_days' in d and d['payment_terms_days'] is not None:
            if type(d['payment_terms_days']) is not int or not (0 <= d['payment_terms_days'] <= 365):
                raise ValueError('Payment terms must be between 0 and 365 days')
        tds_s = str(d.get('default_tds_section') or '').strip().upper()
        from .tax_engine import TDS_SECTION_CODES
        if tds_s and tds_s not in TDS_SECTION_CODES:
            raise ValueError(f'Choose a valid TDS section ({", ".join(TDS_SECTION_CODES)})')
        ifsc = str(d.get('bank_ifsc') or '').strip().upper()
        if ifsc and not _re.fullmatch(r'[A-Z]{4}0[A-Z0-9]{6}', ifsc):
            raise ValueError('Enter a valid 11-character IFSC code (for example HDFC0001234)')
        bmask = str(d.get('bank_masked_number') or '').strip()
        if len(bmask) > 4 and bmask.isdigit():
            raise ValueError('Do not store full bank account numbers; use a masked value like XXXX1234')
    elif kind in ('create_task','update_task','site_update'):
        project = None
        if kind.startswith('update_'):
            if not item.before_data:raise ValueError('Referenced task not found')
        elif kind=='create_task' and task_panel.is_personal_task_data(d):
            if d.get('project') not in (None, ''):
                raise ValueError('Personal tasks cannot be linked to a project.')
        else:
            project=_find_project(db,d.get('project'))
            if not project:
                planned=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==item.ticket_id,ApprovalTicketItem.item_type=='create_project',ApprovalTicketItem.status=='approved')).all()
                if not any((p.after_data or {}).get('name','').casefold()==str(d.get('project','')).casefold() for p in planned):
                    raise ValueError('Choose a project that exists. That project was not found or has been removed.')
        if kind in ('create_task','update_task'):
            if kind == 'create_task':
                form_fields.details(d, form_fields.TASK_FIELDS)
                form_fields.checked_custom_values(db, 'task', d)
                if not isinstance(d.get('title'),str) or len(d['title'].strip())<2:raise ValueError('Task title required')
                task_panel.validate_task_data(db, d, is_update=False, project_id=project.id if project else None)
            else:
                existing = db.get(Task, d['id']) if type(d.get('id')) is int else None
                if not existing or existing.deleted_at:
                    raise ValueError('Referenced task not found')
                if 'title' in d and (not isinstance(d.get('title'),str) or len(d['title'].strip())<2):
                    raise ValueError('Task title required')
                task_panel.validate_task_data(db, d, is_update=True, existing_task=existing)
                if d.get('add_time_minutes') and item.status=='pending':
                    from .time_rules import check_quick_time
                    check_quick_time(db, item, d['add_time_minutes'])
                _review_done_first(d, existing)
            if d.get('progress') is not None and (type(d['progress']) is not int or not 0<=d['progress']<=100):raise ValueError('Invalid progress')
        elif kind=='site_update':
            if not isinstance(d.get('note'),str) or len(d['note'].strip())<2:raise ValueError('Write what happened on site before saving the report.')
            _site_report_date_ok(d.get('date'))
    elif kind == 'task_comment':
        task = db.get(Task, d['id']) if type(d.get('id')) is int else None
        project = _find_project(db, d.get('project'))
        note = d.get('note')
        if not task or task.deleted_at or not project or task.project_id != project.id:
            raise ValueError('Choose an available task.')
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 1000:
            raise ValueError('Enter a comment of up to 1,000 characters.')
    elif kind=='generic_record':
        if not isinstance(d.get('record_type'),str) or len(d['record_type'])<2:raise ValueError('Record type required')
        if not isinstance(d.get('data'),dict):raise ValueError('Record fields required')
        from . import record_types as _rt
        if d.get('project') and not _rt.is_no_project(d['project']) and not _find_project(db,d['project']):raise ValueError('Project not found')
        _rt.check_generic(db,d)   # v0.9.0: a built type's rules are enforced here, on every save
    elif kind=='propose_data_type':
        from .new_types import validate_design
        inbox=db.get(NewTypeInbox,d.get('inbox_id')) if type(d.get('inbox_id')) is int else None
        if not inbox or inbox.ticket_id!=item.ticket_id or inbox.state not in ('proposed','approved_design_only'):
            raise ValueError('An active matching holding-inbox source is required')
        if inbox.match_review.get('decision')!='new_type':
            raise ValueError('Existing/near-fit information must not create new schema designs')
        validate_design(db,d.get('design'),inbox)
        if db.scalar(select(SchemaDesign).where(SchemaDesign.inbox_id==inbox.id)):
            raise ValueError('Design is already approved')
        from .db import RecordType
        same=db.get(RecordType,(d.get('design') or {}).get('table_name'))
        if same and same.status=='active':raise ValueError('A record type with this name already exists')
    elif kind==DOC_CATEGORY_TYPE:
        from .document_categories import validate as validate_doc_category
        validate_doc_category(db, d)
    elif kind=='suggest_schema':
        if not isinstance(d.get('idea'),str) or not 5<=len(d['idea'].strip())<=700:raise ValueError('Schema idea required')
    else:raise ValueError('Unsupported item type')


def apply_item(db:Session,item,actor):
    if item.item_type == work_hub_tickets.TYPE:
        return work_hub_tickets.apply(db, item, actor)
    if item.item_type in RETIRED_TRACKER_KINDS:
        raise ValueError(BOOKS_ENTRY_MESSAGE)
    if item.item_type == project_budget.BUDGET_FROM_INVOICE_TYPE:
        return project_budget.apply_budget_from_invoice(db, item, actor)
    if item.item_type == project_budget.PROJECT_CONTROLS_TYPE:
        return project_budget.apply_controls(db, item, actor)
    if item.item_type == task_controls.TASK_CONTROLS_TYPE:
        task_controls.apply_controls(db, item.after_data or {}, actor=actor)
        return {'type': 'task_controls', 'id': 0, 'item_id': item.id}
    if item.item_type == task_controls.TASK_TEMPLATE_CREATE_TYPE:
        t = db.get(ApprovalTicket, item.ticket_id)
        tpl = task_controls.apply_template_create(db, item.after_data or {}, user_id=t.submitter_id if t else None)
        add_audit(db, 'ticket_commit', 'task_template', tpl.id, f'Ticket #{item.ticket_id}, item #{item.id}: {item.item_type}', actor=actor)
        return {'type': 'task_template', 'id': tpl.id, 'item_id': item.id}
    if item.item_type == task_controls.TASK_TEMPLATE_DELETE_TYPE:
        tpl = task_controls.apply_template_delete(db, item.after_data or {})
        add_audit(db, 'ticket_commit', 'task_template', tpl.id, f'Ticket #{item.ticket_id}, item #{item.id}: {item.item_type}', actor=actor)
        return {'type': 'task_template', 'id': tpl.id, 'item_id': item.id}
    if item.item_type in FINANCE_TYPES:
        project_budget.check_invoice_only_payment(db, item.item_type, item.after_data or {})
    if item.item_type == form_fields.RULE_TYPE:
        return form_fields.apply_rule(db, item, actor)
    if item.item_type == form_fields.PERSON_VALUES_TYPE:
        return form_fields.apply_person_values(db, item, actor)
    if item.item_type == project_membership.TYPE:
        validate_item(db, item)
        return project_membership.apply(db, item, actor)
    if item.item_type in project_parties.FIELDS:
        return project_parties.apply(db, item, actor)
    if item.item_type in WORK_TYPES:
        from .work_rules import apply as apply_work
        return apply_work(db,item,actor)
    if item.item_type in SITEWORK_TYPES:
        from .sitework_rules import apply as apply_sitework
        return apply_sitework(db,item,actor)
    if item.item_type in TIME_TYPES:
        from .time_rules import apply as apply_time
        return apply_time(db,item,actor)
    if item.item_type in PEOPLE_TYPES:
        from .people_rules import apply as apply_people
        return apply_people(db,item,actor)
    if item.item_type in PERIOD_TYPES:
        from .period_rules import apply as apply_period
        return apply_period(db,item,actor)
    if item.item_type in BUDGET_TYPES:
        from .budget_rules import apply as apply_budget
        return apply_budget(db,item,actor)
    if item.item_type in TAX_TYPES:
        from .taxdata import apply as apply_tax
        return apply_tax(db,item,actor)
    if item.item_type in VIEW_TYPES:
        from .viewspec_rules import apply as apply_view
        return apply_view(db,item,actor)
    if item.item_type in CONVERSATION_TYPES:
        from .client_conversation import apply as apply_conversation
        return apply_conversation(db,item,actor)
    if item.item_type=='reverse_saved_ticket':
        from .ticket_reversal import apply
        return apply(db,item,actor)
    if item.item_type in UNIVERSAL_TYPES:
        from .universal_engine import apply_item as apply_universal
        return apply_universal(db,item,actor)
    if item.item_type in CHART_TYPES or item.item_type in FINANCE_TYPES:
        from .purchase_path import enforce      # v0.16.0: checked again when the ticket is saved
        enforce(db,item.item_type,item.after_data or {})
    if item.item_type==DOC_CATEGORY_TYPE:
        from .document_categories import apply as apply_document_category
        return apply_document_category(db,item,actor)
    if item.item_type in CHART_TYPES:
        from . import chart_of_accounts
        return chart_of_accounts.apply(db,item,actor)
    if item.item_type in FINANCE_TYPES:
        from .accounting_kernel import apply_item as apply_finance
        from .expense_images import ADDITIONAL_RECEIPT_KINDS, link_receipts, validate_receipts

        result = apply_finance(db, item, actor)
        if item.item_type in ADDITIONAL_RECEIPT_KINDS and item.after_data.get('receipt_ids'):
            from .expense_entry import submitter

            receipts = validate_receipts(db, item.after_data['receipt_ids'], submitter(db, item))
            link_receipts(db, item, result['id'], receipts, record_kind=result['type'])
        return result

    from .agent_runtime import schema_review
    validate_item(db,item)
    d=item.after_data;typ=item.item_type
    if typ.startswith('update_') and item.before_data:
        # A box the person left alone stays as it is now, even if someone else changed it after this was sent.
        moved=changed_fields(item.before_data,d)|{'id','project','amount_paise'}
        d={k:v for k,v in d.items() if k in moved}
    if typ=='create_project':
        client = client_record(db, d['client_id']) if d.get('client_id') is not None else None
        details = {'start_date': '', **form_fields.details(d, form_fields.PROJECT_FIELDS)}
        if not details.get('project_code'):
            auto_code, auto_cc = project_budget.next_project_code(db)
            details['project_code'] = auto_code
        else:
            auto_cc = f"CC-{details['project_code']}"
        raw_amt = d.get('amount_paise')
        # A blank budget means "not decided yet"; a typed ₹0 is kept as a real budget.
        explicit_undecided = d.get('budget_status') == 'not_decided' or raw_amt in (None, '')
        approved_amt = None if explicit_undecided else int(raw_amt)
        b_status = 'not_decided' if approved_amt is None else (d.get('budget_status') or 'approved')
        c_val = d.get('contract_value_paise')
        c_status = d.get('contract_status') or ('estimated' if c_val is not None else 'not_decided')
        obj=Project(name=d['name'].strip(),client=client.name if client else d.get('client',''),
          client_id=client.id if client else None,company_id=d.get('company_id'),
          client_phone=clean_phone(d.get('client_phone','')),location=d.get('location',''),   # stored as the 10 digits
          budget_paise=approved_amt or 0, approved_budget_paise=approved_amt, budget_status=b_status,
          contract_value_paise=c_val, contract_status=c_status,
          service_type=(d.get('service_type') or '').strip()[:60] or None,
          cost_centre=(d.get('cost_centre') or auto_cc).strip()[:40],
          stage=project_budget.known_stage(d.get('stage')) or project_budget.get_controls(db).get('default_project_stage', 'Enquiry'), **details)
        db.add(obj)
        # New named client becomes a separately linked, reversible party record.
        if 'client_id' not in d and d.get('client'):
            obj.client_id = _client_for_typed_name(db, item, d['client'], d.get('client_phone', '')).id
        project_budget.sync_work_budget(db, obj, actor)   # the Work project budget is the approved budget (G1)
        if 'project_plan' in d:
            from .work_rules import apply_new_project_plan
            db.flush()
            apply_new_project_plan(db, item, obj.id, actor)
        if d.get('milestones'):
            from .work_rules import apply_new_project_milestones
            db.flush()
            apply_new_project_milestones(db, obj.id, d['milestones'])
    elif typ=='update_project':
        obj=db.get(Project,d['id'])
        if not obj or obj.deleted_at:raise ValueError('Project no longer exists')
        before_budget=project_budget.effective_budget_paise(obj)
        for k,v in d.items():
            if k in ('id','amount_paise','custom'):continue
            if k=='stage':v=project_budget.known_stage(v) or v      # 'Design' is saved as the stage's full name
            setattr(obj,k,v.strip() if k=='name' and isinstance(v,str) else clean_phone(v) if k=='client_phone' else v)
        if 'amount_paise' in d:
            # One budget: the approved figure, the legacy column and the Work project budget move together
            # (BOOKS_PROJECTS_GAPS B1, B3, G1).
            amount=d['amount_paise']
            project_budget.set_approved_budget(db,obj,amount,actor,before=before_budget,
                status=None if amount is None else d.get('budget_status'))
        if 'client_id' in d:
            linked = client_record(db, d['client_id']) if d['client_id'] is not None else None
            obj.client = linked.name if linked else d.get('client', '')
            if linked and linked.phone and 'client_phone' not in d:
                obj.client_phone = linked.phone
        elif d.get('client') and obj.client_id is None:
            # A typed client name is linked to a contact, exactly as when a project is created (BOOKS_PROJECTS_GAPS A4).
            obj.client_id = _client_for_typed_name(db, item, d['client'], d.get('client_phone') or obj.client_phone).id
        if obj.client_id is not None:
            from .project_links import link_portal_contacts
            link_portal_contacts(db, obj)
    elif typ in ('create_client','create_vendor'):
        gstin = (d.get('gstin') or '').strip().upper()
        sc = (d.get('state_code') or '').strip() or (gstin[:2] if len(gstin) == 15 else '')
        obj=Party(
            kind=typ.split('_')[1], name=d['name'].strip(), phone=d.get('phone','') or '',
            email=(d.get('email') or '').strip(), gstin=gstin,
            # A GSTIN holds the PAN, so a registered party has its PAN for TDS and Form 26Q without typing it twice.
            pan=(d.get('pan') or '').strip().upper() or (gstin[2:12] if len(gstin) == 15 else ''),
            gst_treatment=(d.get('gst_treatment') or ('registered_regular' if gstin else 'unregistered')).strip().lower(),
            state_code=sc, billing_address=(d.get('billing_address') or '').strip()[:300],
            shipping_address=(d.get('shipping_address') or '').strip()[:300],
            payment_terms_days=int(d['payment_terms_days']) if d.get('payment_terms_days') is not None else _default_terms_days(),
            default_tds_section=(d.get('default_tds_section') or '').strip().upper(),
            bank_account_name=(d.get('bank_account_name') or '').strip()[:120],
            bank_ifsc=(d.get('bank_ifsc') or '').strip().upper(),
            bank_masked_number=(d.get('bank_masked_number') or '').strip()[:40],
            trade=_trade_spelling(db, d.get('trade')) if typ=='create_vendor' else d.get('trade','') or '',
        )
        db.add(obj)
    elif typ in ('update_client','update_vendor'):
        obj=db.get(Party,d['id'])
        if not obj or obj.deleted_at or obj.kind!=typ.split('_')[1]:raise ValueError('Party no longer exists')
        for k,v in d.items():
            if k in ('gstin','pan','bank_ifsc') and isinstance(v,str):v=v.strip().upper()
            if k=='trade' and typ=='update_vendor':v=_trade_spelling(db,v)
            if k!='id':setattr(obj,k,v)
        if 'gstin' in d and len(obj.gstin or '')==15 and not (obj.pan or '').strip():
            obj.pan=obj.gstin[2:12]
        if typ=='update_client' and ('name' in d or 'phone' in d):
            # The project keeps a copy of its client's name and phone for older screens; keep it equal (A3, H1).
            for project in db.scalars(select(Project).where(Project.client_id==obj.id)):
                project.client=obj.name
                if 'phone' in d:project.client_phone=obj.phone or ''
    elif typ=='create_task':
        personal = task_panel.is_personal_task_data(d)
        project = None if personal else _find_project(db, d.get('project'))
        if not personal and not project:
            raise ValueError('Project order not yet resolved; reorder ticket items')
        clean = task_panel.validate_task_data(db, d, is_update=False, project_id=project.id if project else None)
        ticket = db.get(ApprovalTicket, item.ticket_id)
        details = form_fields.details(d, form_fields.TASK_FIELDS)
        status_val = str(d.get('status') or 'open').strip().lower() or 'open'
        obj = Task(
            project_id=None if personal else project.id,
            title=d['title'].strip(),
            assignee=str(d.get('assignee') or '').strip(),
            due_date=clean['due_date'],
            start_date=clean['start_date'] or details.get('start_date') or None,
            priority=clean['priority'] or details.get('priority') or 'Medium',
            description=details.get('description') if 'description' in details else (str(d['description']).strip() if d.get('description') else None),
            status=status_val,
            progress=100 if status_val == 'done' else (d.get('progress') or (100 if status_val in CLOSED_TASK_STATUSES else 0)),
            task_type=clean['task_type'],
            visibility=clean['visibility'],
            created_by_id=ticket.submitter_id if ticket else None,
            collaborators=clean['collaborators'] or [],
            estimated_minutes=clean['estimated_minutes'],
            checklist=clean['checklist'] or [],
            review_requirement=clean['review_requirement'],
            reviewer=clean['reviewer'],
            client_reviewer=clean['client_reviewer'],
            review_stage=str(d.get('review_stage') or ''),
            review_history=list(d.get('review_history') or []),
            attachments=clean['attachments'] or [],
            links=clean['links'] or [],
            tags=clean['tags'] or [],
            recurrence=clean['recurrence'],
            reminders=clean['reminders'] or [],
            type_fields=clean['type_fields'] or {},
            branch=str(d.get('branch') or '').strip()[:100],
            revision_no=1,
            updated_at=now(),
            completed_at=now() if status_val in CLOSED_TASK_STATUSES else None,
        )
        db.add(obj)
        db.flush()
        task_panel.apply_task_extras(db, obj, d, clean, actor, is_create=True)
    elif typ=='update_task':
        obj=db.get(Task,d['id'])
        if not obj or obj.deleted_at:raise ValueError('Task no longer exists')
        was_done = obj.status in CLOSED_TASK_STATUSES
        clean = task_panel.validate_task_data(db, d, is_update=True, existing_task=obj)
        non_columns = {'id', 'project', 'stage_id', 'subtasks', 'dependencies', 'add_time_minutes', 'custom'}
        for k,v in d.items():
            if k in non_columns:continue
            if k in ('start_date', 'due_date', 'task_type', 'visibility', 'priority',
                     'review_requirement', 'reviewer', 'client_reviewer',
                     'collaborators', 'tags', 'links', 'attachments', 'checklist',
                     'recurrence', 'reminders', 'type_fields', 'estimated_minutes'):
                val = clean.get(k)
                if k == 'start_date':
                    setattr(obj, k, val or None)
                elif k in ('due_date', 'reviewer', 'client_reviewer'):
                    setattr(obj, k, val or '')
                elif val is not None or k in ('recurrence', 'estimated_minutes'):
                    setattr(obj, k, val)
            else:
                setattr(obj,k,v)
        obj.revision_no = (obj.revision_no or 1) + 1
        obj.updated_at = now()
        if obj.status in CLOSED_TASK_STATUSES and obj.completed_at is None:
            obj.completed_at = now()
            from .time_rules import stop_timers_on
            stop_timers_on(db, obj, item, actor)
        if obj.status == 'done':
            obj.progress = 100   # one truth: a done task is 100% on every screen, whichever screen marked it done
        add_mins = d.get('add_time_minutes')
        if isinstance(add_mins, int) and not isinstance(add_mins, bool) and add_mins > 0:
            from .time_models import TimeEntry
            tkt = db.get(ApprovalTicket, item.ticket_id)
            uid = tkt.submitter_id if (tkt and tkt.submitter_id) else obj.created_by_id
            if uid is not None:
                # A quick log is a draft in the person's My time, on the firm's day, so it is submitted and approved
                # like any other time instead of skipping the timesheet.
                from .chart_of_accounts import local_today
                db.add(TimeEntry(
                    user_id=uid,
                    task_id=obj.id,
                    work_date=local_today().isoformat(),
                    minutes=min(add_mins, 24 * 60),
                    note=f'Logged on {obj.title[:120]}',
                    status='draft',
                ))
        task_panel.apply_task_extras(db, obj, d, clean, actor, is_create=False)
        if not was_done and obj.status in CLOSED_TASK_STATUSES and obj.recurrence:
            task_controls.add_next_occurrence(db, obj)
    elif typ == 'task_comment':
        submitter = db.get(ApprovalTicket, item.ticket_id).submitter_id
        obj = TaskComment(task_id=d['id'], author_id=submitter, note=d['note'].strip())
        db.add(obj)
    elif typ=='site_update':
        p=_find_project(db,d['project']);obj=SiteReport(project_id=p.id,note=d['note'],report_date=d.get('date') or '');db.add(obj)
    elif typ=='generic_record':
        p=_find_project(db,d.get('project'))
        obj=FlexibleRecord(project_id=p.id if p else None,record_type=d['record_type'],data=d['data']);db.add(obj)
    elif typ=='propose_data_type':
        # Stage A creates an approved DESIGN RECORD ONLY -- absolutely no DDL.
        inbox=db.get(NewTypeInbox,d['inbox_id'])
        obj=SchemaDesign(inbox_id=inbox.id,ticket_id=item.ticket_id,item_id=item.id,
                         design=d['design'],status='approved_design_only',approved_by_id=item.decided_by)
        db.add(obj)
        inbox.state='approved_design_only'
        # v0.9.0: the approved design becomes a usable record type (no tables are created).
        from .db import RecordType
        key=d['design']['table_name']
        existing=db.get(RecordType,key)
        if existing and existing.status=='active':raise ValueError('A record type with this name already exists')
        # v0.10.0 (one registry): a type built from the chat also gets universal fields, so it
        # can be linked, reported on and edited like any other type. Stored data is unchanged.
        from .graph_core import legacy_to_runtime
        design=dict(d['design']);runtime=legacy_to_runtime(design)
        if runtime:design['runtime_fields']=runtime
        if existing:
            existing.design=design;existing.title=d['design'].get('description') or key
            existing.status='active';existing.source_inbox_id=inbox.id;existing.activated_by=actor;existing.activated_at=now()
        else:
            db.add(RecordType(key=key,title=d['design'].get('description') or key,design=design,status='active',
                              source_inbox_id=inbox.id,activated_by=actor))
        add_audit(db,'record_type_built','record_type',0,f'{key} is now available for records (no database tables created)',actor=actor)
    elif typ=='suggest_schema':
        review=schema_review(db,d['idea'])
        if review['decision']=='blocked':raise ValueError('Schema suggestion blocked by reviewer')
        obj=SchemaSuggestion(idea=d['idea'],status='proposed');db.add(obj)
    else:raise ValueError('Unsupported action')
    db.flush()
    entity={'create_project':'project','update_project':'project','create_task':'task','update_task':'task',
      'create_client':'party','update_client':'party','create_vendor':'party','update_vendor':'party',
      'record_cost':'cost','update_cost':'cost','record_payment':'payment','site_update':'site_report','task_comment':'task_comment',
      'generic_record':'flexible_record','suggest_schema':'schema_suggestion',
      'propose_data_type':'schema_design'}[typ]
    if form := form_fields.TICKET_FORMS.get(typ):
        form_fields.save_custom_values(db, form, obj.id, form_fields.checked_custom_values(db, form, d))
    elif (form := form_fields.UPDATE_TICKET_FORMS.get(typ)) and 'custom' in d:
        form_fields.update_custom_values(db, form, obj.id, form_fields.checked_custom_update(db, form, d['custom']))
    if typ.startswith('create_') or typ in ('record_cost','record_payment','task_comment','site_update','generic_record','suggest_schema','propose_data_type'):
        db.add(TicketRecordLink(ticket_id=item.ticket_id,item_id=item.id,entity_type=entity,entity_id=obj.id))
    db.add(TicketRecordEvent(ticket_id=item.ticket_id,item_id=item.id,entity_type=entity,entity_id=obj.id,
               operation='update' if typ.startswith('update_') else 'create'))
    add_audit(db,'ticket_commit',entity,obj.id,f'Ticket #{item.ticket_id}, item #{item.id}: {typ}',actor=actor)
    db.flush()
    return {'type':entity,'id':obj.id,'item_id':item.id}


def review_fingerprint(item) -> str:
    from hashlib import sha256
    values = [item.id, item.item_type, item.status, item.before_data, item.after_data, item.last_edited_by]
    return sha256(json.dumps(values, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def review_details(db, item):
    from .db import FinanceDirectBill, FinanceSupplierBill
    from .people_leave import HALVES
    from .people_rules import LEAVE_REQUEST_TYPE
    from .time_models import TimeEntry, WorkLeave
    from .work_mgmt_models import LeaveRequest

    data = item.after_data or {}
    kind = item.item_type

    def read(model, value):
        return db.get(model, value) if type(value) is int else None

    def name(model, value, field='name'):
        return getattr(read(model, value), field, None)

    shared_layout = kind in {'sales_quote', 'sales_invoice', 'finance_expense', 'time_submit',
                             'leave_cancel', 'update_project', LEAVE_REQUEST_TYPE} | DIRECT_BILL_TYPES | TRANSFER_JOURNAL_TYPES | BOOKS_BILL_PAYMENT_KINDS
    if not shared_layout:
        return {}
    fields, details = {}, {'shared_review': True}
    if kind == 'finance_direct_bill_payment' or kind in BOOKS_BILL_PAYMENT_KINDS:
        bill = read(FinanceDirectBill if kind == 'finance_direct_bill_payment' else FinanceSupplierBill, data.get('bill_id'))
        if bill:
            supplier = name(Party, bill.supplier_id)
            if supplier:
                details['payment_supplier'] = supplier
                fields['supplier_id'] = supplier
    if isinstance(data.get('lines'), list):
        models = {'account_id': GLAccount, 'income_account_id': GLAccount, 'expense_account_id': GLAccount,
                  'project_id': Project, 'supplier_id': Party}
        details['line_names'] = [
            {key: shown for key, model in models.items() if (shown := name(model, line.get(key)))}
            if isinstance(line, dict) else {} for line in data['lines']
        ]
    if kind in ('sales_quote', 'sales_invoice') and data.get('lines'):
        from .quantity import line_value, parse_quantity
        from .sales_invoices import round_nearest_rupee_paise

        try:
            bases = [line_value(parse_quantity(row['quantity'], 'Quantity'), row['rate_paise'],
                                row.get('discount_bps'), row.get('list_rate_paise')) for row in data['lines']]
            from .number_input import gst_amounts
            tax = sum(sum(gst_amounts(amount, row['tax_rate_bps'], inter=data.get('supply_type') == 'inter'))
                      for amount, row in zip(bases, data['lines'], strict=True))
            total = sum(bases) + tax
            fields.update(subtotal_paise=sum(bases), tax_paise=tax)
            if kind == 'sales_invoice':
                total, adjustment = round_nearest_rupee_paise(total)
                fields['rounding_paise'] = adjustment
            fields['total_paise'] = total
        except (KeyError, ValueError, TypeError):
            pass  # Invalid drafts still show their submitted values and cannot be posted.
    if kind == 'update_project':
        project = read(Project, data.get('id'))
        if project:
            fields['project_id'] = project.name
            fields['location'] = data.get('location', project.location)
    if kind == 'time_submit':
        entry = read(TimeEntry, data.get('entry_id'))
        if entry:
            fields.update(person=name(User, entry.user_id, 'display_name'),
                          task=name(Task, entry.task_id, 'title') or entry.activity,
                          work_date=entry.work_date, minutes=entry.minutes, note=entry.note)
    if kind == LEAVE_REQUEST_TYPE:
        fields['user_id'] = name(User, data.get('user_id'), 'display_name')
        fields['half_day'] = HALVES.get(data.get('half_day'), 'Full day') if isinstance(data.get('half_day'), (str, type(None))) else None
    if kind == 'leave_cancel':
        row = read(LeaveRequest if data.get('source') == 'leave_requests' else WorkLeave, data.get('leave_id'))
        if row:
            fields.update(person=name(User, row.user_id, 'display_name'),
                          from_date=getattr(row, 'from_date', None) or row.start_date,
                          to_date=getattr(row, 'to_date', None) or row.end_date,
                          half_day=HALVES.get(getattr(row, 'half_day', None), 'Full day'))
    details['review_details'] = {key: value for key, value in fields.items() if value is not None}
    return details


def public_ticket(db:Session,ticket,include_conversation=False,items=None):
    from .expense_images import for_ticket_item
    from .chat_ux import item_title
    if items is None:items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id).order_by(ApprovalTicketItem.id)).all()
    def current_flags(item):
        if ticket.status not in ('committed', 'reversed') and item.status != 'rejected':
            projects = project_parties.pending_vendor_projects(db, item.item_type, item.after_data or {})
            if projects:
                return [*(item.flags or []), f'Approval adds the supplier as a vendor on {", ".join(projects)}.']
        if ticket.status not in ('committed', 'reversed') and item.status != 'rejected' and item.item_type in RETIRED_TRACKER_KINDS:
            return [BOOKS_ENTRY_MESSAGE]
        if ticket.status not in ('committed', 'reversed') and item.status != 'rejected' and item.item_type == 'update_task':
            from .schedule_rules import update_warnings
            return list(dict.fromkeys([*(item.flags or []), *update_warnings(db, item.after_data or {})]))
        if ticket.status not in ('committed','reversed') and item.status!='rejected' and item.item_type == TOPUP:
            from .petty_cash import preview, requester

            try:
                cash = preview(db, item.after_data or {}, requester(db, item))
                return [cash['note'], *cash['warnings']]
            except ValueError as exc:
                return [str(exc)]
        if ticket.status not in ('committed','reversed') and item.status!='rejected' and item.item_type in ('finance_payment', 'finance_advance'):
            from .accounting_kernel import supplier_payment_warnings

            warnings = supplier_payment_warnings(db, item.after_data or {}, advance=item.item_type == 'finance_advance')
            return list(dict.fromkeys((item.flags or []) + warnings))
        if ticket.status not in ('committed','reversed') and item.status!='rejected' and item.item_type=='finance_expense':
            parser_flags = [flag for flag in (item.flags or []) if flag in ('low_confidence', 'ambiguous_project')]
            out_flags = parser_flags + review_flags(db, item.item_type, item.after_data or {})
            pid = (item.after_data or {}).get('project_id')
            if isinstance(pid, int):
                rem = project_budget.no_budget_reminder(db, pid)
                if rem and rem not in out_flags:
                    out_flags.append(rem)
            from .books_chat import payee_note
            note = payee_note(db, item.after_data or {}, item.field_evidence)
            if note:
                out_flags.append(note)
            from .send_checks import questions
            return list(dict.fromkeys([*out_flags, *questions(db, item.item_type, item.after_data or {}, skip_item_id=item.id)]))
        if ticket.status not in ('committed','reversed') and item.status!='rejected' and item.item_type=='sales_invoice':
            from .sales_invoices import quote_acceptance_note
            from .sales_invoices import opens_accounts_note
            notes = [n for n in (quote_acceptance_note(db, item.after_data or {}), opens_accounts_note(db, item.after_data or {})) if n]
            if notes:
                return [*(item.flags or []), *notes]
        if ticket.status not in ('committed','reversed') and item.status!='rejected' and item.item_type=='finance_text_entry':
            from .finance_review import merged
            try:return merged(db,item)
            except ValueError:pass  # invalid drafts remain visible; approval still validates them
        return item.flags or []
    def id_names(item):
        """The names behind the ids a change refers to, so its review reads "SP-101 paid from Current Account", not "bill 1 paid through 3"."""
        from .db import FinanceDirectBill, FinanceSupplierBill, SalesInvoice, SalesQuote
        data = item.after_data or {}
        names = {}
        for key, ident in data.items():
            if type(ident) is not int:
                continue
            if key == 'paid_through_id' or key.endswith('account_id'):
                row = db.get(GLAccount, ident)
                name = row.name if row else None
            elif key == 'invoice_id':
                row = db.get(SalesInvoice, ident)
                name = row.invoice_number if row else None
            elif key == 'quote_id':
                row = db.get(SalesQuote, ident)
                name = row.quote_number if row else None
            elif key == 'bill_id':
                row = db.get(FinanceDirectBill if item.item_type in DIRECT_BILL_TYPES else FinanceSupplierBill, ident)
                name = row.invoice_number if row else None
            elif key == 'project':
                row = db.get(Project, ident)
                name = row.name if row else None
            else:
                continue
            if name:
                names[key] = name
        return names
    def display_values(item):
        out = item_display_values(item)
        names = id_names(item)
        if names:
            out = {**out, 'display_values': {**names, **(out.get('display_values') or {})}}
        return out
    def item_display_values(item):
        data = item.after_data or {}
        if item.item_type == TEAM_TYPE:
            lead = data.get('lead_id')
            ids = list(dict.fromkeys([lead, *data.get('member_ids', [])]))
            names = {u.id: u.display_name or u.username for u in db.scalars(select(User).where(User.id.in_(ids)))}
            return {'display_values': {'lead_id': names.get(lead, 'Unknown'),
                                       'member_ids': ', '.join(names.get(uid, 'Unknown') for uid in ids)}}
        if item.item_type == 'create_project' and ('project_plan' in data or 'milestones' in data):
            from .work_rules import project_plan_review
            saved = ticket.status in ('committed', 'reversed')
            return {'display_values': {
                **({'project_plan': project_plan_review(db, data, saved=saved)} if 'project_plan' in data else {}),
                **({'milestones': ', '.join(map(str, data['milestones'] or []))} if 'milestones' in data else {})}}
        if item.item_type == form_fields.SALARY_TYPE:
            ident = data.get('user_id')
            person = db.get(User, ident) if type(ident) is int else None
            return {'display_values': {'user_id': person.display_name if person else None}}
        if item.item_type == form_fields.PERSON_VALUES_TYPE:
            ident = data.get('user_id')
            person = db.get(User, ident) if type(ident) is int else None
            labels = {field['name']: field['label'] for field in form_fields.form_specs(db)['person']['fields'] if field.get('custom')}
            return {'person_fields': labels, 'display_values': {'user_id': person.display_name if person else None}}
        if item.item_type == project_membership.TYPE:
            return {'display_values': project_membership.display_values(db, data)}
        if item.item_type in ('work_reschedule', 'work_import', 'work_link'):
            from .schedule_rules import ticket_display
            return {'display_values': ticket_display(db, item.item_type, data)}
        if item.item_type in TRANSFER_JOURNAL_TYPES:
            return {'display_values': tj_display(db, data)}
        if item.item_type in DIRECT_BILL_TYPES:
            return {'display_values': direct_bill_display(db, data)}
        if item.item_type in ('finance_expense', 'finance_reimburse_staff'):
            return {'display_values': expense_display(db, data)}
        if item.item_type == TOPUP:
            ident = data.get('account_id')
            account = db.get(GLAccount, ident) if type(ident) is int else None
            return {'display_values': {'account_id': account.name}} if account else {}
        if item.item_type == 'finance_project_company':
            values = {}
            for field, model in (('project_id', Project), ('entity_id', AccountingEntity)):
                ident = data.get(field)
                row = db.get(model, ident) if type(ident) is int else None
                if row is not None:
                    values[field] = row.name
            return {'display_values': values}
        if item.item_type == 'finance_setup' and data.get('project_ids_to_assign'):
            names = db.scalars(select(Project.name).where(
                Project.id.in_(data['project_ids_to_assign']),
            ).order_by(Project.name)).all()
            return {'display_values': {'project_ids_to_assign': ', '.join(names)}}
        values = {}
        if item.item_type == project_parties.REMOVE and type(data.get('link_id')) is int:
            link = db.get(ProjectParty, data['link_id'])
            if link and link.project_id == data.get('project_id'):
                contact = db.get(Party, link.party_id)
                if contact:
                    values['link_id'] = f'{contact.name} · {link.role}'
        for field, model in (('entity_id', AccountingEntity), ('company_id', AccountingEntity), ('client_id', Party), ('supplier_id', Party), ('party_id', Party), ('project_id', Project), ('document_id', Document)):
            ident = data.get(field)
            if type(ident) is int:
                row = db.get(model, ident)
                if row is not None and getattr(row, 'name', None):
                    values[field] = row.name
        return {'display_values': values} if values else {}
    from . import approval_facts
    shown = {i.id: display_values(i) for i in items}
    reviews = {i.id: review_details(db, i) for i in items}
    said = {i.id: approval_facts.facts(db, i, shown[i.id].get('display_values'), reviews[i.id].get('review_details')) for i in items}
    live = [i for i in items if i.status != 'rejected'] or items
    out={'id':ticket.id,'session_id':ticket.session_id,'submitter_id':ticket.submitter_id,
         'requested_by':approval_facts.person_name(db, ticket.submitter_id),
         'made_by_studioos':any('Proposed by StudioOS itself' in str(f) for i in items for f in (i.flags or [])),
         'headline':(approval_facts.year_budget(db, live, said[live[0].id]) or approval_facts.headline(db, live[0], said[live[0].id]) + approval_facts.more_words(live)) if live else 'New information to sort',
         'summary':ticket.summary,'status':ticket.status,'created_at':ticket.created_at.isoformat(),
         'reversed_at':ticket.reversed_at.isoformat() if ticket.reversed_at else None,
         'items':[{'id':i.id,'title':{'time_submit': 'Submit time entry', 'leave_cancel': 'Cancel leave'}.get(i.item_type, item_title(i.item_type,i.after_data,'Proposed change')),'item_type':i.item_type,'status':i.status,'before':i.before_data,
                   'after':i.after_data,'diff':item_diff(i.before_data,i.after_data),'flags':current_flags(i),
                   'field_evidence':{**({'name':{'marker':'missing','source_words':None}} if i.item_type=='create_project' and not i.after_data.get('name') else {}),
                                     **({'location':{'marker':'missing','source_words':None}} if i.item_type=='create_project' and not i.after_data.get('location') else {}),
                                     **(i.field_evidence or {})}, 'source_message_id':i.source_message_id,
                   **shown[i.id],
                   **reviews[i.id],
                   'facts':said[i.id],
                   **for_ticket_item(db, ticket, i),
                   'decided_by':i.decided_by,'note':i.review_note,'review_fingerprint':review_fingerprint(i)} for i in items]}
    out['committed_through_message_id']=ticket.committed_through_message_id
    if include_conversation:
        # v0.9.0: the conversation is frozen at the moment of saving. Anything said
        # afterwards is still shown, but marked as after saving.
        cut=ticket.committed_through_message_id
        out['conversation']=[{'id':m.id,'speaker':m.speaker,'text':m.content,'created_at':m.created_at.isoformat(),
                              'decision':m.speaker=='system','after_saving':bool(cut and m.id>cut)}
         for m in db.scalars(select(ChatMessage).where(ChatMessage.session_id==ticket.session_id).order_by(ChatMessage.id)).all()]
    return out


# ---- v0.9.0 decisions written into the conversation ---------------------------
def person(user) -> str:
    return (getattr(user, 'display_name', '') or user.username).strip() or user.username


def log_decision(db: Session, ticket, user, text: str, *, flush=True):
    """A permanent line in the ticket's conversation: who did what, and when.
    It is fingerprinted like every other message, so it cannot be edited later."""
    from . import chat_ux
    if ticket is None or not ticket.session_id:
        return None
    msg = ChatMessage(session_id=ticket.session_id, user_id=user.id, speaker='system',
                      content=f'{person(user)} {text} · {chat_ux.when_text(now())}')
    db.add(msg)
    if flush:db.flush()
    return msg


def item_changes(db: Session, item_type: str, old: dict, new: dict) -> list[str]:
    from . import chat_ux
    labels, show = None, None
    if item_type in CHART_TYPES:
        from . import chart_card
        return chart_card.describe(db, old, new)
    if item_type == 'generic_record':
        from . import record_types as _rt
        from .db import RecordType
        rt = db.get(RecordType, str((new or {}).get('record_type') or (old or {}).get('record_type') or ''))
        if rt:
            fields = {f['name']: f for f in _rt.user_fields(rt.design)}
            labels = {k: _rt.field_label(f) for k, f in fields.items()}
            show = lambda k, v: _rt.display(fields.get(k), v)
    return chat_ux.describe_changes(old, new, labels, show)


def item_title(db: Session, item) -> str:
    from . import chat_ux
    if item.item_type == 'generic_record':
        from .db import RecordType
        rt = db.get(RecordType, str((item.after_data or {}).get('record_type') or ''))
        if rt:
            return rt.title
    return chat_ux.ITEM_TITLES.get(item.item_type, 'item').lower()


def approved_content_digest(items) -> str:
    """v0.9.1 (audit F-07): a fingerprint of exactly what was approved and saved.
    Written into the (fingerprinted) audit log at saving time, re-checked by the
    integrity check, so a later change to an approved ticket's values is detected."""
    import hashlib
    rows = [[i.id, i.item_type, i.after_data] for i in sorted(items, key=lambda x: x.id) if i.status == 'approved']
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':'), ensure_ascii=False, default=str).encode()).hexdigest()


def record_content_fingerprint(db: Session, ticket, items, actor: str) -> None:
    add_audit(db, 'ticket_content_fingerprint', 'ticket', ticket.id, 'sha256:' + approved_content_digest(items), actor=actor)


def _locked_cost(db: Session, cost_id):
    """Lock the cost row for the rest of the save (PostgreSQL row lock; SQLite is
    already serialised by its single writer), so two saves cannot both pass a check."""
    if type(cost_id) is not int:
        return None
    return db.scalar(select(Cost).where(Cost.id == cost_id).with_for_update())


SUPERSEDED_REVIEW_NOTE = 'Replaced by a newer submission for review.'
WITHDRAWN_NOTE = 'Taken back by the person who sent it.'


def can_decide(db: Session, user, ticket, items) -> bool:
    """Is this request waiting for this person's own decision? Counting a request somebody may not approve, or their own,
    under "Approvals waiting" sent managers looking for work that was never theirs."""
    if ticket.status in ('committed', 'reversed'):
        return False
    if user.role != 'admin' and ticket.submitter_id == user.id:
        return False
    return any(i.status == 'pending' and can_review(db, user.role, i.item_type, i, user_id=user.id) for i in items)


def waiting_for(db: Session, user) -> list:
    """Every request waiting for this person's decision, oldest first."""
    pending = select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id == ApprovalTicket.id,
                                                  ApprovalTicketItem.status == 'pending').exists()
    rows = db.scalars(visible_ticket_query(user).where(ApprovalTicket.status.notin_(('committed', 'reversed')), pending)
                      .order_by(ApprovalTicket.id)).all()
    if user.role == 'admin' or not rows:
        return list(rows)
    items = {}
    for i in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id.in_([t.id for t in rows]))):
        items.setdefault(i.ticket_id, []).append(i)
    return [t for t in rows if can_decide(db, user, t, items.get(t.id, []))]


def ticket_outcome(ticket, items):
    """F7: the one status a request shows on every screen (Home, Inbox, project and owner views).

    Replaced and rejected requests are closed. A request with an item sent back and nothing still waiting reads
    "returned"; otherwise it is the ticket's own status (draft and in_review both read as waiting for approval).
    """
    if ticket.status != 'reversed' and items:
        if all(item.status == 'rejected' and (item.review_note or '') == SUPERSEDED_REVIEW_NOTE for item in items):
            return 'replaced'
        if all(item.status == 'rejected' for item in items) and any((item.review_note or '') == WITHDRAWN_NOTE for item in items):
            return 'withdrawn'
        if all(item.status == 'rejected' for item in items):
            return 'rejected'
        if ticket.status not in ('committed',) and any(item.status == 'returned' for item in items) \
                and not any(item.status == 'pending' for item in items):
            return 'returned'
    return ticket.status


def waiting_task_status(db, task_id: int, status: str):
    """The request already waiting to move this task to this status, if there is one: pressing twice opens the same one."""
    rows = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicketItem.item_type == 'update_task', ApprovalTicketItem.status == 'pending',
        ApprovalTicket.status.not_in(['committed', 'reversed', 'rejected'])).order_by(ApprovalTicketItem.id)).all()
    for row in rows:
        data = row.after_data or {}
        if data.get('id') == task_id and data.get('status') == status and (row.before_data or {}).get('status') != status:
            return row
    return None


def waiting_task_moves(db) -> dict:
    """Tasks with a status change waiting for approval: task id -> the status asked for (the newest request)."""
    rows = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicketItem.item_type == 'update_task', ApprovalTicketItem.status == 'pending',
        ApprovalTicket.status.not_in(['committed', 'reversed', 'rejected'])).order_by(ApprovalTicketItem.id)).all()
    return {d['id']: d['status'] for r in rows if (d := r.after_data or {}).get('id') and d.get('status') and d['status'] != (r.before_data or {}).get('status')}


def take_back_task_moves(db, task_id: int, user) -> None:
    """A person who moves a task again changes their mind: their own earlier status request, still waiting, is taken back.
    Left there, it could never be approved, because the task has moved on since. Requests that change more than the status stay."""
    rows = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicketItem.item_type == 'update_task', ApprovalTicketItem.status == 'pending', ApprovalTicket.submitter_id == user.id,
        ApprovalTicket.status.not_in(['committed', 'reversed', 'rejected']))).all()
    for row in rows:
        after, before = row.after_data or {}, row.before_data or {}
        changed = {k for k in after if k in before and after[k] != before[k]}
        if after.get('id') != task_id or not after.get('status') or changed - {'status', 'progress', 'review_stage', 'review_history', 'links', 'attachments'}:
            continue
        others = db.scalar(select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id == row.ticket_id, ApprovalTicketItem.id != row.id).limit(1))
        if others:
            continue
        row.status, row.decided_by, row.decided_at, row.review_note = 'rejected', user.id, now(), SUPERSEDED_REVIEW_NOTE
        db.get(ApprovalTicket, row.ticket_id).status = 'rejected'
        add_audit(db, 'replace_ticket_item', 'ticket_item', row.id, f'Ticket #{row.ticket_id}: taken back, the same person moved the task again', actor=user.username)


def waiting_task_completions(db) -> dict:
    """Tasks whose "mark done" is already waiting for approval: task id -> (ticket id, item id)."""
    rows = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicketItem.item_type == 'update_task', ApprovalTicketItem.status == 'pending',
        ApprovalTicket.status.not_in(['committed', 'reversed']))).all()
    return {(r.after_data or {}).get('id'): (r.ticket_id, r.id) for r in rows if (r.after_data or {}).get('status') == 'done'}
