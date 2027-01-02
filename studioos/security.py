"""StudioOS authentication and authorization. No AI provider has direct database access."""
from __future__ import annotations
import hashlib
import os
import secrets
from datetime import timedelta, timezone
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select, delete, update
from sqlalchemy.orm import Session
from .db import SessionLocal, User, LoginSession, now, add_audit

from .roles import ALL_ROLES as ROLES
from .roles import MONEY_READ_ROLES as FINANCE_READ
from .roles import MONEY_WRITE_ROLES as FINANCE_WRITE
from .roles import APPROVER_ROLES as APPROVERS
MIN_PASSWORD_LENGTH = 12
# Money items need a second person: a non-Admin approver may not approve
# money items in a ticket they submitted themselves (see main._item_for_review).
MONEY_ITEM_TYPES = ('record_cost','update_cost','record_payment','legacy_money_action','reverse_saved_ticket',
                    'finance_setup','finance_po','finance_bill','finance_payment',
                    'finance_reverse_payment','finance_reverse_bill','finance_close_period',
                    'finance_reverse_advance_allocation','finance_reverse_advance',
                    'finance_enable_advances','finance_advance','finance_allocate_advance',
                    'finance_enable_inventory','finance_goods_receipt','finance_inventory_bill','finance_material_issue','finance_bank_statement_line','finance_reconcile_bank',
                    'finance_move_entries','finance_merge_accounts','finance_chart_settings','finance_default_account','finance_account_alias','finance_install_chart','finance_open_account','finance_open_bank_account','finance_update_account','finance_text_entry','finance_reverse_text_entry','finance_opening_balances',
                    'finance_open_petty_cash','finance_enable_cash','finance_project_company','finance_expense','finance_reverse_expense','finance_correct_expense',
                    'finance_reimburse_staff','finance_reverse_staff_payment',
                    'finance_migrate_expenses','finance_reverse_expense_migration',
                    'finance_pay_legacy_balance','finance_reverse_legacy_balance_payment',
                    'finance_petty_cash_topup','finance_reverse_petty_cash_topup','finance_expense_category','finance_expense_category_retire','finance_item','finance_item_retire',
                    'finance_direct_bill','finance_reverse_direct_bill',
                    'finance_direct_bill_payment','finance_reverse_direct_bill_payment','finance_allocate_direct_bill','finance_reverse_direct_bill_allocation',
                    'finance_transfer','finance_reverse_transfer','finance_manual_journal','finance_reverse_manual_journal',
                    'finance_bank_rule','finance_unreconcile_bank','finance_bank_match','finance_bank_unmatch','finance_bank_line_exclude','finance_bank_line_restore','finance_bank_period_reconcile','finance_bank_period_unreconcile','finance_deposit','finance_bank_access','finance_tag_define','finance_tag_assign','finance_asset_register','finance_asset_depreciate','finance_asset_dispose','finance_attach_document',
                    'sales_quote','sales_accept_quote','sales_decline_quote','sales_invoice','sales_reverse_invoice',
                    'sales_receipt','sales_reverse_receipt','sales_advance','sales_allocate_advance','sales_reverse_advance_allocation','sales_reverse_advance',
                    'finance_vendor_credit','finance_reverse_vendor_credit','sales_credit_note','sales_reverse_credit_note',
                    'finance_tax_setting','finance_recurring_entry','finance_account_budget',
                    'finance_stop_bank_rule','finance_stop_recurring_entry','finance_close_po','sales_client_refund','sales_reverse_client_refund','finance_supplier_refund','finance_reverse_supplier_refund','sales_apply_credit_note','sales_reverse_credit_note_allocation',
                    'sales_write_off','sales_reverse_write_off','finance_clear_account_budget')

def admin_2fa_required() -> bool:
    """STUDIOOS_REQUIRE_ADMIN_2FA=true makes two-factor login mandatory for Admin."""
    return os.getenv('STUDIOOS_REQUIRE_ADMIN_2FA','false').casefold()=='true'

def _flag(name: str) -> bool:
    return os.getenv(name,'false').strip().casefold()=='true'

def passwordless() -> bool:
    """STUDIOOS_PASSWORDLESS=true: staff sign in only with a passkey. Passwords, the forgot-password page and
    password changes are switched off. Set back to false to bring password sign-in back for anyone who still has a password."""
    return _flag('STUDIOOS_PASSWORDLESS')

def portal_passwordless() -> bool:
    """STUDIOOS_PORTAL_PASSWORDLESS=true: clients sign in to the portal only with a passkey; no emailed or texted codes."""
    return _flag('STUDIOOS_PORTAL_PASSWORDLESS')

def admin_needs_2fa(user) -> bool:
    """True while the Admin must still finish two-factor setup before working.
    With passwords off, a passkey (fingerprint, face or PIN on the device) is the only way in, so it counts as strong enough."""
    if passwordless():return False
    return bool(user and user.role=='admin' and admin_2fa_required() and not user.totp_enabled)

# While setup is pending, the Admin may only reach these paths.
TWO_FACTOR_SETUP_PATHS = ('/api/auth/me','/api/auth/logout','/api/auth/change-password','/api/auth/2fa','/api/auth/email')

def idle_minutes(db=None) -> int:
    """Sign out after this many minutes without a request (default 30). The All settings screen can change it
    (given the request's own database session); otherwise the server file decides."""
    from .settings_catalog import saved_for_env
    value=saved_for_env('STUDIOOS_IDLE_MINUTES',db)
    if value is None:
        try:value=int(os.getenv('STUDIOOS_IDLE_MINUTES','30'))
        except ValueError:value=30
    return min(max(int(value),5),720)

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    rounds = 480_000
    digest = hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),salt,rounds)
    return f'pbkdf2_sha256${rounds}${salt.hex()}${digest.hex()}'

def password_ok(password: str, encoded: str) -> bool:
    try:
        algo, rounds, salt, digest = encoded.split('$')
        if algo != 'pbkdf2_sha256': return False
        actual = hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),bytes.fromhex(salt),int(rounds))
        return secrets.compare_digest(actual, bytes.fromhex(digest))
    except (ValueError,TypeError): return False

_DUMMY_HASH=None
def dummy_password_check(password: str) -> None:
    """Spend the same hashing time for unknown usernames, so login timing does
    not reveal which usernames exist."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:_DUMMY_HASH=hash_password(secrets.token_urlsafe(24))
    password_ok(password,_DUMMY_HASH)

# What people type first when asked for a password. Checked without its digits and signs, so "Password@1234" is one of them.
EASY_WORDS = frozenset('password passwords passw0rd qwerty qwertyuiop asdfghjkl letmein welcome admin administrator studioos sensestudios iloveyou changeme '
                       'default secret abcdef abcdefgh abcdefghijkl'.split())


def easily_guessed(password: str) -> bool:
    """One thing typed again and again, a run of numbers or letters, or a word everybody tries first."""
    text = password.casefold()
    if any(len(text) % size == 0 and text == text[:size] * (len(text) // size) for size in range(1, len(text) // 2 + 1)):
        return True
    steps = {ord(b) - ord(a) for a, b in zip(text, text[1:])}
    if steps in ({1}, {-1}) or text in '12345678901234567890' or text in '09876543210987654321':
        return True
    letters = ''.join(c for c in text if c.isalpha())
    return letters in EASY_WORDS or any(letters == word * (len(letters) // len(word)) for word in EASY_WORDS if letters)


def check_new_password(password: str, username: str = '') -> None:
    if not isinstance(password,str) or len(password)<MIN_PASSWORD_LENGTH:
        raise ValueError(f'Password must be at least {MIN_PASSWORD_LENGTH} characters')
    if len(password)>200:raise ValueError('Password is too long')
    if username and username.casefold() in password.casefold():
        raise ValueError('Password must not contain the username')
    if easily_guessed(password):
        raise ValueError('That password is easy to guess. Use a few words that do not belong together, or a sentence only you would think of')

def end_user_sessions(db: Session, user_id: int, keep_token_hash: str | None = None) -> int:
    """Sign a user out everywhere (optionally keeping the current session)."""
    stmt=delete(LoginSession).where(LoginSession.user_id==user_id)
    if keep_token_hash:stmt=stmt.where(LoginSession.token_hash!=keep_token_hash)
    ended=db.execute(stmt).rowcount or 0
    # v0.9.5 (review F23): signing someone out everywhere also stops their AI connector keys.
    from .db import ConnectorToken, now as _now
    from sqlalchemy import update as _update
    ended+=db.execute(_update(ConnectorToken).where(ConnectorToken.user_id==user_id,ConnectorToken.revoked_at.is_(None))
                      .values(revoked_at=_now())).rowcount or 0
    return ended

def _naive(value):
    return value.astimezone(timezone.utc).replace(tzinfo=None) if value is not None and value.tzinfo is not None else value

MIN_SETUP_CODE_LENGTH = 12

def setup_code() -> str:
    """STUDIOOS_SETUP_CODE lets the owner choose their username and password on screen, once.
    A code shorter than 12 characters is ignored."""
    code=os.getenv('STUDIOOS_SETUP_CODE','').strip()
    return code if len(code)>=MIN_SETUP_CODE_LENGTH else ''

def ensure_admin():
    from sqlalchemy.exc import IntegrityError
    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)) is not None: return
        name=os.getenv('STUDIOOS_ADMIN_USERNAME','admin').strip()
        password=os.getenv('STUDIOOS_ADMIN_PASSWORD','')
        if not password and setup_code(): return   # the owner creates the account on the first-time setup screen
        if passwordless() and not password:
            # No password exists. The owner gets a first passkey link with: python -m studioos.passkey_recover --user NAME
            db.add(User(username=name,display_name='StudioOS Administrator',role='admin',password_hash='!no-password-passkey-only'))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
            return
        if len(password)<12 or len(name)<3 or password.startswith('CHANGE_TO_') or password.startswith('replace-'):
            raise RuntimeError('Set STUDIOOS_ADMIN_PASSWORD (12+ characters) and optional STUDIOOS_ADMIN_USERNAME in .env before starting, or leave the password empty and set STUDIOOS_SETUP_CODE (12+ characters) to create the account on screen. No default credentials are provided.')
        db.add(User(username=name,display_name='StudioOS Administrator',role='admin',password_hash=hash_password(password)))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()

def _new_session(db: Session, user: User) -> tuple[str,str]:
    raw=secrets.token_urlsafe(48)
    csrf=secrets.token_urlsafe(32)
    db.add(LoginSession(token_hash=hashlib.sha256(raw.encode()).hexdigest(),user_id=user.id,
                        csrf_hash=hashlib.sha256(csrf.encode()).hexdigest(),expires_at=now()+timedelta(hours=12),
                        last_seen_at=now()))
    return raw,csrf

def make_session(db: Session, user: User) -> tuple[str,str]:
    raw,csrf=_new_session(db,user)
    add_audit(db,'login','user',user.id,f'Logged in: {user.username}',actor=user.username)
    db.commit()
    return raw,csrf

def rotate_session(db: Session, user: User, token_hash: str) -> tuple[str,str]:
    old=db.get(LoginSession,token_hash)
    if not old or old.user_id!=user.id:
        raise HTTPException(401,'Session expired. Sign in again.')
    db.delete(old)
    return _new_session(db,user)

def session_from_request(request: Request, db: Session) -> tuple[User,LoginSession]:
    token=request.cookies.get('studioos_session','')
    if not token: raise HTTPException(status_code=401, detail='Sign in to continue')
    token_hash=hashlib.sha256(token.encode()).hexdigest()
    session=db.get(LoginSession,token_hash)
    current=_naive(now())
    if not session or _naive(session.expires_at)<current:
        raise HTTPException(status_code=401,detail='Session expired. Sign in again.')
    last=_naive(session.last_seen_at or session.created_at)
    idle=idle_minutes(db)
    if last is not None and current-last>timedelta(minutes=idle):
        # Idle timeout: remove the session on the current connection (never open a nested SessionLocal).
        db.execute(delete(LoginSession).where(LoginSession.token_hash==token_hash))
        db.commit()
        raise HTTPException(status_code=401,detail=f'Signed out after {idle} minutes of inactivity. Sign in again.')
    user=db.get(User,session.user_id)
    if not user or not user.active: raise HTTPException(status_code=401,detail='Account disabled')
    if admin_needs_2fa(user) and not request.url.path.startswith(TWO_FACTOR_SETUP_PATHS):
        raise HTTPException(status_code=403,detail='Set up two-factor login (My account) before using StudioOS.')
    if last is None or current-last>timedelta(seconds=60):
        # Record activity at most once a minute on the current connection (avoids nested pool self-deadlock).
        db.execute(update(LoginSession).where(LoginSession.token_hash==token_hash).values(last_seen_at=now()))
        db.commit()
    if request.method not in ('GET','HEAD','OPTIONS'):
        csrf=request.headers.get('X-CSRF-Token','')
        if not csrf or not secrets.compare_digest(hashlib.sha256(csrf.encode()).hexdigest(),session.csrf_hash):
            raise HTTPException(status_code=403,detail='Invalid or missing CSRF token')
    return user,session

def current_user(request:Request):
    cached = getattr(request.state, 'authenticated_user', None)
    if cached is not None:
        return cached
    with SessionLocal() as db:
        user,_ = session_from_request(request,db)
        db.expunge(user)
        return user

def permit(*roles: str):
    def authorize(user: User=Depends(current_user)):
        if user.role not in roles: raise HTTPException(status_code=403,detail='You do not have permission for this action')
        return user
    return authorize

def signed_in(user: User) -> dict:
    """The person's own sign-in: their account, and whether the owner made a dashboard for their role, so the menu can offer it."""
    from sqlalchemy.orm import object_session
    from .views_core import dashboard_for
    from .views_wiring import latest
    db = object_session(user)
    return {**user_dict(user), 'dashboard': bool(db and dashboard_for(user.role, list(latest(db, 'dashboard').values())))}


def user_dict(user: User):
    return {'id':user.id,'username':user.username,'display_name':user.display_name,'role':user.role,
            'active':user.active,'two_factor':bool(getattr(user,'totp_enabled',False))}
