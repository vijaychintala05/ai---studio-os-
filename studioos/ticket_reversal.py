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


def still_linked(db, entity_type, entity_id, undoing=frozenset()):
    """Plain names of saved records that still point at this project ('project') or contact ('party').
    Rows that this same undo hides are not counted."""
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
    # A draft still waiting for approval does not block an undo: every draft is checked again when it is approved, and
    # one that names a hidden project or contact is refused then, so it can never point at the hidden record.
    return list(dict.fromkeys(found))


TIME_UNDO_BLOCKED={'view_create','view_change','view_rollback','tax_rule_add','tax_rule_retire','budget_set','budget_retire','budget_ack','budget_setting','period_area_lock','period_area_reopen','legal_hold_place','legal_hold_release','party_tax_profile','time_log','time_edit','time_submit','time_approve','time_reject','time_send_back','leave_record','leave_cancel','holiday_add','holiday_remove','rate_set','task_estimate','time_setting','staff_salary_set','person_profile_set','person_job_change','people_team_create','people_states_set','people_leave_policy_set','people_leave_request','people_leave_adjust','people_attendance_fix'}   # v0.18: corrected by the review steps, never hidden


# Where a saved money entry is put right. The books keep both entries, so none of these is taken back from its request.
_STOCK = {'finance_goods_receipt', 'finance_material_issue', 'finance_inventory_bill'}
_SETTINGS = {'finance_setup', 'finance_install_chart', 'finance_open_account', 'finance_chart_settings', 'finance_default_account', 'finance_merge_accounts',
             'finance_tax_setting', 'finance_enable_inventory', 'finance_enable_advances', 'finance_enable_cash', 'finance_expense_category',
             'finance_expense_category_retire', 'finance_item', 'finance_item_retire', 'finance_project_company', 'finance_bank_access',
             'finance_tag_define', 'finance_tag_assign', 'finance_account_budget', 'finance_clear_account_budget', 'finance_recurring_entry',
             'finance_stop_recurring_entry', 'finance_bank_rule', 'finance_stop_bank_rule', 'finance_attach_document'}


def _money_note(kind):
    if '_reverse_' in kind or '_undo_' in kind:
        return 'This request already undid an entry. To bring the entry back, enter it again.'
    if kind in _SETTINGS:
        return 'This changed a setting in Money, so there is no entry to undo. Change it again where you set it.'
    if kind in _STOCK:
        return 'This is in the accounts. To correct it, open Money, Stock and purchases, Stock on orders and press Undo beside it.'
    if kind in ('finance_expense', 'finance_correct_expense'):
        return 'This is in the accounts. To correct it, open the expense in Money, Expenses and reverse it there.'
    if kind.startswith('sales_'):
        return 'This is in the accounts. To correct it, open it in Money, Sales and reverse it there.'
    if kind.startswith(('finance_transfer', 'finance_manual_journal')):
        return 'This is in the accounts. To correct it, open Money, press “Past journals & moves” and then Reverse beside the entry.'
    if kind == 'finance_po':
        return 'An approved purchase order stays as it is. To change, cancel or close it, open Money, Purchase orders and use the buttons beside the order.'
    if kind == 'finance_close_po':
        return 'An order that was cancelled or closed is not opened again. Make a new order in Money, Purchase orders.'
    if 'bill' in kind or 'payment' in kind or 'advance' in kind or 'credit' in kind or 'refund' in kind:
        return 'This is in the accounts. To correct it, open the supplier in Money and reverse it there.'
    return 'This is in the accounts, so it is never hidden. Correct it in Money with an entry that reverses it.'


def undo_note(db, ticket, items):
    """'' when the owner can undo this saved request here, else one plain sentence on how to put it right instead."""
    from .tickets import UNIVERSAL_TYPES
    kinds = [i.item_type for i in items if i.status == 'approved']
    for kind in kinds:
        if kind.startswith(('finance_', 'sales_')):
            return _money_note(kind)
    if any(k == 'reverse_saved_ticket' for k in kinds):
        return 'This request was itself an undo.'
    if any(k.startswith('update_') for k in kinds):
        return 'This changed something that was already there. To put it back, open it and change it again.'
    if any(k in UNIVERSAL_TYPES or k in TIME_UNDO_BLOCKED or k.startswith(('work_', 'sitework_')) for k in kinds):
        return 'This is not undone here. Open what it changed, and change or remove it there.'
    try:
        plan(db, ticket.id, lock=False)
    except ValueError as error:
        words = str(error)
        if words.startswith('Cannot reverse a '):
            return words.replace('Cannot reverse a ', 'You cannot undo this yet: the ', 1).replace(' linked to ', ' is used in ', 1)
        return 'There is nothing left to undo.' if 'already' in words else 'This is not undone here. Open what it changed, and change or remove it there.'
    return ''


def plan(db,ticket_id,lock=True):
    from .project_parties import FIELDS as project_party_fields
    from .tickets import RETIRED_TRACKER_KINDS, UNIVERSAL_TYPES
    if type(ticket_id)is not int:raise ValueError('Original saved ticket required')
    def read(query):return query.with_for_update().execution_options(populate_existing=True)if lock else query
    ticket=db.scalar(read(select(ApprovalTicket).where(ApprovalTicket.id==ticket_id)))
    if not ticket or ticket.status!='committed':raise ValueError('Only committed tickets can be reversed')
    items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id)).all()
    if any(item.item_type in RETIRED_TRACKER_KINDS and item.status == 'approved' for item in items):
        raise ValueError(BOOKS_ENTRY_MESSAGE)
    if any(item.item_type in project_party_fields and item.status == 'approved' for item in items):
        raise ValueError('Change project contact links with a new approval request.')
    if any(i.item_type in {'metadata_document','metadata_document_revision','metadata_document_issue','metadata_document_withdraw'}for i in items):
        raise ValueError('Document metadata and issued snapshots are append-only; use an approved document revision or withdrawal ticket, not generic undo')
    if any(i.item_type.startswith(('work_','sitework_'))or i.item_type in TIME_UNDO_BLOCKED for i in items):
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
        obj=db.scalar(read(select(model).where(model.id==link.entity_id)))if model else None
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
