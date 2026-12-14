"""Project ownership and client links used by approved project changes."""
from sqlalchemy import or_, select

from .db import (
    AccountingEntity, FinanceDirectBillLine, FinanceExpense, FinancePurchaseOrder,
    FinanceSupplierAdvance, FinanceSupplierCashAdvance, FinanceTextEntry, FinanceVendorCredit,
    GLLine, Party, Project, SalesAdvance, SalesCreditNote, SalesInvoice, SalesQuote,
)


# Which contact kinds count as a client or a supplier. The one list (BOOKS_PROJECTS_GAPS A8): import it, never retype it.
CLIENT_KINDS = ('client', 'customer', 'both')
VENDOR_KINDS = ('vendor', 'both')


def company_options(db):
    return db.scalars(select(AccountingEntity.id).order_by(AccountingEntity.id).limit(2)).all()


def projects_for_first_company(db):
    if company_options(db):
        return []
    return db.scalars(select(Project).where(
        Project.deleted_at.is_(None), Project.company_id.is_(None),
    ).order_by(Project.name)).all()


def client_record(db, client_id):
    party = db.get(Party, client_id) if type(client_id) is int else None
    if party is None or party.deleted_at or party.kind not in CLIENT_KINDS:
        raise ValueError('Choose a client from your contacts.')
    return party


def matching_clients(db, name):
    return db.scalars(select(Party).where(
        Party.kind.in_(CLIENT_KINDS), Party.name == name, Party.deleted_at.is_(None),
    ).limit(2)).all()


def validate_project_links(db, data, project=None):
    current = project.company_id if project else None
    company_id = data.get('company_id', current)
    if company_id is None:
        if company_options(db):
            raise ValueError('Choose the company for this project.')
    elif type(company_id) is not int or db.get(AccountingEntity, company_id) is None:
        raise ValueError('Choose a company from Books.')

    if project and company_id != current:
        models = (
            GLLine, FinanceExpense, FinancePurchaseOrder, FinanceDirectBillLine,
            FinanceSupplierAdvance, FinanceSupplierCashAdvance, FinanceTextEntry,
            FinanceVendorCredit, SalesQuote, SalesInvoice, SalesAdvance, SalesCreditNote,
        )
        if db.scalar(select(or_(*(select(model.id).where(model.project_id == project.id).exists()
                                 for model in models)))):
            raise ValueError("This project already has money or sales entries. Its company can't change.")

    if project and 'client_id' in data and project.client_id is not None and data['client_id'] != project.client_id:
        # Quotes, invoices, advances and credit notes carry the client they were raised to. A new client on the
        # project would leave Books and the project page naming two different clients for the same sales.
        sales = (SalesQuote, SalesInvoice, SalesAdvance, SalesCreditNote)
        if db.scalar(select(or_(*(select(model.id).where(model.project_id == project.id).exists() for model in sales)))):
            raise ValueError("This project already has quotes or invoices raised to its client. Its client can't change.")

    if data.get('client_id') is not None:
        client_record(db, data['client_id'])
    elif project and project.client_id and 'client_id' not in data and 'client' in data:
        if data['client'] != project.client:
            raise ValueError('Choose the new client from your contacts.')
    elif data.get('client') and (('client_id' not in data and (project is None or project.client_id is None))
                                 or (project is not None and 'client_id' in data)):   # an edit that picks a new client by name
        if len(matching_clients(db, data['client'])) > 1:
            raise ValueError('More than one client has this name. Choose a client from your contacts.')


def project_link_values(db, project_ids, *, include_company):
    fields = [Project.id, Project.client, Party.id.label('client_id'), Party.name.label('client_name')]
    if include_company:
        fields += [Project.company_id, AccountingEntity.name.label('company_name')]
    statement = select(*fields).outerjoin(
        Party, (Party.id == Project.client_id) & Party.deleted_at.is_(None),
    ).where(Project.id.in_(project_ids))
    if include_company:
        statement = statement.outerjoin(AccountingEntity, AccountingEntity.id == Project.company_id)
    values = {}
    for row in db.execute(statement).mappings():
        details = dict(row)
        project_id = details.pop('id')
        details['client_name'] = details['client_name'] or details['client']
        details['client'] = details['client_name']
        values[project_id] = details
    return values


def require_project_company(db, project, company_id):
    if project.company_id is None:
        raise ValueError('Choose a company on this project before recording money.')
    if project.company_id != company_id:
        company = db.get(AccountingEntity, project.company_id)
        raise ValueError(f'This project belongs to {company.name}. Choose that company.')


def project_for_company(db, project_id, company_id, actor=None):
    if project_id is None:
        return None
    project = db.get(Project, project_id) if type(project_id) is int else None
    if project is None or project.deleted_at:
        raise ValueError('Choose an active project.')
    if actor is not None:
        from .access import require_project_access
        require_project_access(db, actor, project.id)
    require_project_company(db, project, company_id)
    return project


def project_client(db, project, client_id):
    """The client for a Books entry on this project. Once a project has a client, only that client can be billed on it.
    A project with no linked client takes the first one billed (see adopt_client), so it never has two."""
    linked = project.client_id if project is not None else None
    if client_id is None:
        client_id = linked
    client = client_record(db, client_id)
    if linked is not None and client.id != linked:
        expected = db.get(Party, linked)
        raise ValueError(f"This project's client is {expected.name}. Choose that client or leave the project blank.")
    typed = (project.client or '').strip() if project is not None and linked is None else ''
    if typed and typed.casefold() != client.name.strip().casefold():
        raise ValueError(f"This project's client is written as {typed}. Link that client on the project first "
                         '(Change company or client), then bill them.')
    return client


def adopt_client(db, project_id, client_id, actor=''):
    """Called when an approved Books entry bills a client on a project: a project with no linked client gets that
    client, so Projects and Books name the same client (BOOKS_PROJECTS_GAPS A1, A2)."""
    from .db import add_audit

    if project_id is None or client_id is None:
        return
    project = db.get(Project, project_id)
    if project is None or project.client_id is not None:
        return
    client = client_record(db, client_id)
    project.client_id = client.id
    project.client = client.name
    if not project.client_phone and client.phone:
        project.client_phone = client.phone
    link_portal_contacts(db, project)
    add_audit(db, 'link_client', 'project', project.id,
              f'{client.name} became the client of {project.name} when they were first billed on it', actor=str(actor or ''))


def link_portal_contacts(db, project):
    """Client portal sign-ins of this project that are not yet tied to a contact belong to its client (H2)."""
    from .client_portal_models import ClientContact

    if project.client_id is None:
        return
    for contact in db.scalars(select(ClientContact).where(ClientContact.project_id == project.id,
                                                          ClientContact.party_id.is_(None))):
        contact.party_id = project.client_id
