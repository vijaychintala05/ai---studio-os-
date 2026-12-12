"""A saved creation is undone by a separately approved compensating ticket."""
import hashlib,json
from sqlalchemy import select,inspect
from .db import (ApprovalTicket,ApprovalTicketItem,TicketRecordLink,TicketRecordEvent,Project,Task,SiteReport,Party,FlexibleRecord,
    SchemaDesign,SchemaSuggestion,NewTypeInbox,RecordType,User,add_audit,now)
from .finance_helpers import BOOKS_ENTRY_MESSAGE


# Rows that point at a project or contact. Any live one blocks undoing it (BOOKS_PROJECTS_GAPS F1, F2), so nothing in
# Projects or Books is left pointing at a hidden record. Read from the tables themselves, so a new table is covered.
_PLAIN = {'tasks': 'tasks', 'site_reports': 'site reports', 'documents': 'files', 'gl_lines': 'posted Books entries',
          'sales_invoices': 'sales invoices', 'sales_quotes': 'quotes', 'finance_purchase_orders': 'purchase orders',
          'finance_direct_bills': 'supplier bills', 'finance_direct_bill_lines': 'supplier bills',
          'finance_expenses': 'expenses', 'projects': 'projects', 'project_parties': 'project contacts',
          'work_budgets': 'work budgets', 'project_members': 'team members', 'client_contacts': 'client portal contacts'}
_ID_KEYS = {'project': ('project_id', 'project'), 'party': ('client_id', 'supplier_id', 'vendor_id', 'customer_id', 'party_id')}


def still_linked(db, entity_type, entity_id, undoing=frozenset()):
    """Plain names of what still points at this project ('project') or contact ('party'), including drafts waiting
    for approval. Rows that this same undo hides are not counted."""
    from .db import Base
    target = 'projects' if entity_type == 'project' else 'parties'
    found = []
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            if not any(fk.column.table.name == target for fk in column.foreign_keys):
                continue
            query = select(table.c[list(table.primary_key.columns)[0].name] if table.primary_key.columns else column).where(column == entity_id)
            for gone in ('deleted_at', 'removed_at', 'retired_at'):
                if gone in table.c:
                    query = query.where(table.c[gone].is_(None))
            if table.name == 'work_budgets':
                # The Work budget for the whole project mirrors the project's own approved budget (BOOKS_PROJECTS_GAPS
                # G1): it is part of the project, not a record that points at it. Undo retires it with the project.
                query = query.where(table.c.scope != 'project')
            ids = set(db.scalars(query.limit(50)))
            own = {'projects': 'project', 'parties': 'party'}.get(table.name)
            if own:
                ids -= {i for t, i in undoing if t == own}
            if ids:
                found.append(_PLAIN.get(table.name, table.name.replace('_', ' ')))
    keys = _ID_KEYS[entity_type]
    edits = ('update_project',) if entity_type == 'project' else ('update_client', 'update_vendor')
    name = ''
    if entity_type == 'project':
        project = db.get(Project, entity_id)
        name = (project.name if project else '').strip().casefold()
    for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.status == 'pending')):
        data = item.after_data or {}
        if any(type(data.get(k)) is int and data.get(k) == entity_id for k in keys) or (
                item.item_type in edits and data.get('id') == entity_id) or (
                name and isinstance(data.get('project'), str) and data['project'].strip().casefold() == name) or (
                entity_type == 'project' and any(isinstance(line, dict) and line.get('project_id') == entity_id
                                                 for line in data.get('lines') or [])):
            found.append('drafts waiting for approval')
            break
    return list(dict.fromkeys(found))


TIME_UNDO_BLOCKED={'view_create','view_change','view_rollback','tax_rule_add','tax_rule_retire','budget_set','budget_retire','budget_ack','budget_setting','period_area_lock','period_area_reopen','legal_hold_place','legal_hold_release','party_tax_profile','time_log','time_edit','time_submit','time_approve','time_reject','time_send_back','leave_record','leave_cancel','holiday_add','holiday_remove','rate_set','task_estimate','time_setting','staff_salary_set'}   # v0.18: corrected by the review steps, never hidden


def plan(db,ticket_id):
    from .project_parties import FIELDS as project_party_fields
    from .tickets import RETIRED_TRACKER_KINDS, UNIVERSAL_TYPES
    if type(ticket_id)is not int:raise ValueError('Original saved ticket required')
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.id==ticket_id).with_for_update().execution_options(populate_existing=True))
    if not ticket or ticket.status!='committed':raise ValueError('Only committed tickets can be reversed')
    items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id)).all()
    if any(item.item_type in RETIRED_TRACKER_KINDS and item.status == 'approved' for item in items):
        raise ValueError(BOOKS_ENTRY_MESSAGE)
    if any(item.item_type in project_party_fields and item.status == 'approved' for item in items):
        raise ValueError('Change project contact links with a new approval request.')
    if any(i.item_type in {'metadata_document','metadata_document_revision','metadata_document_issue','metadata_document_withdraw'}for i in items):
        raise ValueError('Document metadata and issued snapshots are append-only; use an approved document revision or withdrawal ticket, not generic undo')
    if any(i.item_type.startswith('work_')or i.item_type in TIME_UNDO_BLOCKED for i in items):
        raise ValueError('Work rules and time changes (stages, links, workflows, templates, status changes, deleted work, time entries, leave, rates) are not undone by generic undo; remove a link, restore deleted work, or publish a new version with a new ticket')
    if any(i.item_type.startswith('update_')or i.item_type in ('legacy_money_action','reverse_saved_ticket')for i in items):
        raise ValueError('Tickets containing historical edits cannot be soft-deleted; use a compensating correction ticket')
    if any(i.item_type.startswith('finance_')and i.status=='approved'for i in items):
        raise ValueError('Accounting is never undone by hiding it; post a reversing entry instead (it keeps both journals in the books)')
    if any(i.item_type in UNIVERSAL_TYPES and i.status=='approved'for i in items):
        raise ValueError('This save added or changed business types, records or links. Undo is not available for those: edit the record, remove the link, or soft-delete the record with a new ticket (history is kept)')
    models={'project':Project,'task':Task,'site_report':SiteReport,'party':Party,'flexible_record':FlexibleRecord,'schema_design':SchemaDesign,'schema_suggestion':SchemaSuggestion}
    links=db.scalars(select(TicketRecordLink).where(TicketRecordLink.ticket_id==ticket.id).order_by(TicketRecordLink.id)).all()
    if not links:raise ValueError('No reversible creation in this saved ticket')
    entries=[]
    for link in links:
        if link.entity_type in ('cost', 'payment'):
            raise ValueError(BOOKS_ENTRY_MESSAGE)
        model=models.get(link.entity_type)
        obj=db.scalar(select(model).where(model.id==link.entity_id).with_for_update().execution_options(populate_existing=True))if model else None
        if not obj:raise ValueError('Linked original record missing')
        if link.entity_type=='schema_design':
            if obj.status!='approved_design_only':raise ValueError('Schema design was already revoked or is missing')
        elif link.entity_type!='schema_suggestion':
            if getattr(obj,'deleted_at',None):raise ValueError('One or more records were already reversed')
            if link.entity_type in ('project','party'):
                undoing={(l.entity_type,l.entity_id) for l in links}
                still=still_linked(db,link.entity_type,obj.id,undoing)
                if still:
                    what='project' if link.entity_type=='project' else 'contact'
                    raise ValueError(f'Cannot reverse a {what} linked to work or Books entries ({", ".join(still[:4])}). '
                                     'Remove or reverse those first, so nothing points to a hidden record.')
        entries.append((link,obj))
    material=[[link.entity_type,link.entity_id,{c.key:getattr(obj,c.key)for c in inspect(obj).mapper.column_attrs}]for link,obj in entries]
    digest=hashlib.sha256(json.dumps(material,sort_keys=True,default=str,separators=(',',':')).encode()).hexdigest()
    return ticket,entries,digest


def validate(db,data):
    if not isinstance(data,dict)or set(data)!={'original_ticket_id','reason','expected_digest'}:raise ValueError('Original ticket, reason and source fingerprint required')
    if not isinstance(data['reason'],str)or not 10<=len(data['reason'])<=1000:raise ValueError('Reason must have at least10 characters')
    ticket,entries,digest=plan(db,data['original_ticket_id'])
    if digest!=data['expected_digest']:raise ValueError('Original records changed; refresh and propose the undo again')
    return ticket,entries


def apply(db,item,actor):
    from .tickets import log_decision
    user=db.scalar(select(User).where(User.username==actor))
    if not user or user.role!='admin':raise ValueError('Only the owner may undo a saved creation')
    ticket,entries=validate(db,item.after_data);reason=item.after_data['reason']
    for link,obj in entries:
        if link.entity_type=='schema_design':
            obj.status='revoked_design_only';inbox=db.get(NewTypeInbox,obj.inbox_id)
            if inbox:inbox.state='revoked_design_only'
            built=db.scalar(select(RecordType).where(RecordType.source_inbox_id==obj.inbox_id,RecordType.status=='active'))
            if built:built.status='retired'
        elif link.entity_type=='schema_suggestion':obj.status='withdrawn'
        else:
            obj.deleted_at=now()
            if link.entity_type=='project':
                from .budget_models import WorkBudget
                for mirror in db.scalars(select(WorkBudget).where(WorkBudget.project_id==obj.id,WorkBudget.scope=='project',WorkBudget.retired_at.is_(None))):
                    mirror.retired_at=now()   # the Work project budget is the project's own approved budget (G1)
        db.add(TicketRecordEvent(ticket_id=item.ticket_id,item_id=item.id,entity_type=link.entity_type,entity_id=link.entity_id,operation='soft_reverse'))
        add_audit(db,'reverse_ticket',link.entity_type,link.entity_id,f'Approved ticket #{item.ticket_id} undid save #{ticket.id}: '+reason,actor=actor)
    ticket.status='reversed';ticket.reversed_at=now()
    add_audit(db,'reverse_ticket','ticket',ticket.id,f'Approved ticket #{item.ticket_id}: '+reason,actor=actor)
    log_decision(db,ticket,user,'undid this save: '+reason+' (approved ticket #'+str(item.ticket_id)+')')
    db.flush()
    return {'type':'ticket_reversal','id':ticket.id,'item_id':item.id,'soft_deleted':len(entries)}
