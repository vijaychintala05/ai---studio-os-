"""Project-scoped inputs for petty cash expenses drafted from the site screen."""
from sqlalchemy import select

from .access import require_project_access, visible_project_ids
from .db import (
    AccountingEntity, AccountingPolicy, Document, FinanceExpense, FinancePettyCashAccount,
    FinancePurchaseOrder, GLAccount, IntakeItem, Party, Project,
)
from .money_rules import books_configured
from .paid_through import expense_source
from .party_access import visible_party_ids
from .ticket_intelligence import SPLIT_LIMIT_PAISE

from .roles import SITE_EXPENSE_ROLES as SITE_ROLES
SITE_DRAFT_EVIDENCE = 'Site expense drafted from site'


def project_for(db, user, project_id):
    if project_id is None:
        assigned = visible_project_ids(db, user)
        if assigned is None or len(assigned) != 1:
            raise ValueError('Choose the project for this expense.')
        project_id = next(iter(assigned))
    require_project_access(db, user, project_id)
    project = db.get(Project, project_id)
    if project is None or project.deleted_at:
        raise ValueError('Project not found')
    return project


def _project_company(db, project_id, user=None):
    company = db.scalar(select(Project.company_id).where(
        Project.id == project_id, Project.deleted_at.is_(None),
    ))
    if company is None:
        if not books_configured(db):
            if user is not None and user.role != 'admin':
                raise ValueError('The owner needs to set up the company in Books before site expenses can be sent. Ask them, then try again.')
            raise ValueError('Set up the company in Books first.')
        raise ValueError('Choose a company on this project before recording money.')
    return company


def site_claim_account(db, user, project_id):
    company = _project_company(db, project_id, user)
    policy = select(AccountingPolicy).where(AccountingPolicy.entity_id == company)
    candidates = db.scalars(policy.limit(2)).all()
    if len(candidates) != 1:
        raise ValueError('Ask accounts to choose the company for this project’s expense.')
    return candidates[0].expense_account_id


def site_accounts(db, user, project_id):
    company = _project_company(db, project_id, user)
    assignments = select(FinancePettyCashAccount).where(
        FinancePettyCashAccount.user_id == user.id, FinancePettyCashAccount.entity_id == company,
    )
    matches = db.scalars(assignments.limit(2)).all()
    if len(matches) != 1:
        raise ValueError('Ask accounts to set up your petty cash account for this project.')
    assignment = matches[0]
    source = expense_source(db, assignment.account_id, user)
    policy = db.scalar(select(AccountingPolicy).where(AccountingPolicy.entity_id == assignment.entity_id))
    if policy is None:
        raise ValueError('Ask accounts to set up the expense account for this project.')
    return source, policy.expense_account_id


# Accounts a site person never pays from the site, so they are left out of the list of kinds.
OFFICE_ONLY = ('bad debt', 'depreciation', 'round', 'bank charge', 'bank fee', 'salar', 'salary', 'interest', 'discount',
               '(office)', 'office rent', 'professional', 'software', 'marketing', 'to review', 'loss on', 'gain', 'audit', 'forfeit', 'penalt', 'income tax', 'write off', 'written off')


def site_kinds(db, entity_id):
    """The kinds of cost a site person can choose when the firm has made no expense categories: its own cost accounts."""
    from .chart_rules import postable_clause

    rows = db.execute(select(GLAccount.id, GLAccount.name).where(
        GLAccount.entity_id == entity_id, GLAccount.kind == 'expense', postable_clause()).order_by(GLAccount.name)).all()
    return [{'id': ident, 'name': name} for ident, name in rows if not any(word in name.casefold() for word in OFFICE_ONLY)]


def account_for_kind(db, default_id, kind_id):
    """The chosen kind's own cost account, or the project's usual one when none was chosen."""
    if kind_id is None:
        return default_id
    default = db.get(GLAccount, default_id)
    if default is None or kind_id not in {row['id'] for row in site_kinds(db, default.entity_id)}:
        raise ValueError('Choose a kind of cost from the list.')
    return kind_id


def expense_account_for_category(db, default_id, category_id):
    if category_id is None:
        return default_id
    from .expense_categories import resolve

    default = db.get(GLAccount, default_id)
    if default is None:
        raise ValueError('Ask accounts to set up the expense account for this project.')
    return resolve(db, default.entity_id, category_id).expense_account_id


def scoped_vendors(db, project_id):
    allowed = visible_party_ids(db, allowed={project_id})
    return db.execute(select(Party.id, Party.name).where(
        Party.id.in_(allowed), Party.kind == 'vendor', Party.deleted_at.is_(None),
    ).order_by(Party.name, Party.id)).all()


def receipt_photo(db, data, user):
    from .intake_wiring import validate_file_accept

    ident = data.get('receipt_intake_id')
    photo = db.get(IntakeItem, ident) if type(ident) is int else None
    if (data.get('site_expense') is not True or data.get('receipt_id') is not None
            or not photo or photo.uploaded_by != user.id or photo.source != 'upload'
            or photo.media_type not in ('image/jpeg', 'image/png', 'application/pdf')):
        raise ValueError('Choose one receipt: your own JPG, PNG or PDF file, or a receipt already filed on the project.')
    return validate_file_accept(db, {'intake_id': ident, 'project_id': data['project_id']}, actor=user)


def options(db, user, project_id):
    from .chart_of_accounts import local_today
    from .expense_categories import categories

    project = project_for(db, user, project_id)
    default_id = site_claim_account(db, user, project.id)
    default = db.get(GLAccount, default_id)
    try:
        source, _ = site_accounts(db, user, project.id)
    except ValueError:
        source = None
    paid_through_info = None
    petty_balance = None
    if source is not None:
        from sqlalchemy import case, func
        from .db import GLJournal, GLLine
        net = case((GLLine.side == 'debit', GLLine.amount_paise), else_=-GLLine.amount_paise)
        bal = db.scalar(
            select(func.sum(net)).join(GLJournal, GLJournal.id == GLLine.journal_id)
            .where(GLLine.account_id == source.id, GLJournal.status == 'posted')
        )
        paid_through_info = {'id': source.id, 'name': 'Your petty cash'}
        petty_balance = int(bal or 0)
    named = categories(db, default.entity_id, site=True) if default else []
    receipts = db.execute(select(Document.id, Document.name).where(
        Document.project_id == project.id, Document.relative_path.like('intake/%'),
    ).order_by(Document.id.desc()).limit(100))
    return {
        'project_id': project.id,
        'company_name': db.get(AccountingEntity, project.company_id).name,
        'today': local_today().isoformat(),
        'paid_through': paid_through_info,
        'petty_cash_balance_paise': petty_balance,
        'vendors': [{'id': ident, 'name': name} for ident, name in scoped_vendors(db, project.id)],
        'categories': named,
        'kinds': [] if named or default is None else site_kinds(db, default.entity_id),
        'usual_kind_id': default_id,
        'receipts': [{'id': ident, 'name': name} for ident, name in receipts],
    }


def _account_allowed(db, usual_id, debit, data):
    if data.get('category_id') is not None:
        return debit.id == expense_account_for_category(db, usual_id, data['category_id'])
    return debit.id == usual_id or debit.id in {row['id'] for row in site_kinds(db, debit.entity_id)}


def validate_site(db, user, data, source, debit, project_id):
    if user.role not in SITE_ROLES or project_id is None:
        raise ValueError('Choose an assigned project for this site expense.')
    if data['amount_paise'] > SPLIT_LIMIT_PAISE:
        raise ValueError(f'Site expenses are limited to ₹{SPLIT_LIMIT_PAISE//100:,} each. Ask accounts to record larger ones.')
    if data.get('personal_payment') is True:
        default = site_claim_account(db, user, project_id)
        if not _account_allowed(db, default, debit, data):
            raise ValueError('Choose the approved expense account for this project.')
    else:
        allowed_source, allowed_debit = site_accounts(db, user, project_id)
        if source.id != allowed_source.id:
            raise ValueError('Pay through your own petty cash account for this project.')
        if not _account_allowed(db, allowed_debit, debit, data):
            raise ValueError('Choose the approved expense account for this project.')
    if data.get('vendor_id') is not None and data['vendor_id'] not in {
        ident for ident, _ in scoped_vendors(db, project_id)
    }:
        raise ValueError('Choose a supplier already linked to this project or ask accounts to add the supplier.')
