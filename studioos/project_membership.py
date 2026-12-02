"""One project assignment at a time through an owner-approved ticket."""
from sqlalchemy import select

from .db import ApprovalTicket, Project, ProjectMember, TicketRecordEvent, User, add_audit

TYPE = 'project_member_change'
FIELDS = {'project_id', 'user_id', 'change'}


def _details(db, item, *, lock=False):
    data = item.after_data or {}
    if not isinstance(data, dict) or set(data) != FIELDS or data['change'] not in ('assign', 'remove'):
        raise ValueError('Choose whether to assign or remove one staff member.')
    if any(type(data[field]) is not int or data[field] < 1 for field in ('project_id', 'user_id')):
        raise ValueError('Choose a project and a staff member.')
    project = db.get(Project, data['project_id'], with_for_update=lock, populate_existing=lock)
    staff = db.get(User, data['user_id'])
    if project is None or project.deleted_at or staff is None or (data['change'] == 'assign' and not staff.active):
        raise ValueError('Choose an available project and staff member.')
    member = db.scalar(select(ProjectMember).where(ProjectMember.project_id == project.id,
                                                  ProjectMember.user_id == staff.id))
    if (member is not None) == (data['change'] == 'assign'):
        raise ValueError('This project assignment is already in the requested state.')
    return project, staff, member


def validate(db, item):
    ticket = db.get(ApprovalTicket, item.ticket_id)
    submitter = db.get(User, ticket.submitter_id) if ticket else None
    if submitter is None or not submitter.active or submitter.role != 'admin':
        raise ValueError('Only the owner can propose a project assignment.')
    return _details(db, item)


def display_values(db, data):
    project = db.get(Project, data['project_id']) if type(data.get('project_id')) is int else None
    staff = db.get(User, data['user_id']) if type(data.get('user_id')) is int else None
    labels = {}
    if project:
        labels['project_id'] = project.name
    if staff:
        labels['user_id'] = staff.display_name or staff.username
    return labels


def apply(db, item, actor):
    approver = db.get(User, item.decided_by) if item.decided_by else None
    if approver is None or not approver.active or approver.role != 'admin':
        raise ValueError('Only the owner can approve a project assignment.')
    project, staff, member = _details(db, item, lock=True)
    if member is None:
        db.add(ProjectMember(project_id=project.id, user_id=staff.id, added_by=actor))
        change = 'assigned'
    else:
        db.delete(member)
        change = 'removed'
    db.add(TicketRecordEvent(ticket_id=item.ticket_id, item_id=item.id, entity_type='project',
                             entity_id=project.id, operation='update'))
    add_audit(db, 'project_members', 'project', project.id,
              f'Ticket #{item.ticket_id}: {change} {staff.username} on {project.name}', actor=actor)
    db.flush()
    return {'type': 'project', 'id': project.id, 'item_id': item.id}
