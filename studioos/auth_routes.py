"""Sign-in, two-factor, users, passwords and project members.

Moved out of main.py without changing the code, with two mechanical differences: `@app.` became `@router.`,
and `login` reaches `dummy_password_check` through studioos.main at call time (see `_main` below), because
tests patch that name on studioos.main and the split must not edit a test. The router is included in main.py
where its first route used to be, so route order is unchanged. `client_ip` is still importable from
studioos.main because mcp_routes uses it.
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import os
from datetime import timedelta
from io import BytesIO

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import totp
from . import secret_box
from .access import sees_all_projects
from .data_safety import environment
from .db import (SessionLocal, Project, add_audit, User, LoginSession, now, ProjectMember, LoginAttempt, Config)
from .deps import get_db
from .email_notices import address_ok, email_needed, profile_needed
from .roles import role_lists
from .security import (current_user, permit, ROLES, hash_password, password_ok, make_session, rotate_session, user_dict,
                       check_new_password, end_user_sessions, signed_in, admin_needs_2fa, admin_2fa_required, setup_code, passwordless)

router = APIRouter()
PASSWORDS_OFF='Passwords are switched off. Sign in with your passkey.'
# One answer whatever was wrong, so it never tells which accounts exist.
WRONG_SIGN_IN='The email, username or password is not right'
NO_PASSWORD='!no-password-passkey-only'   # not a valid hash: password_ok() can never match it


def _main():
    """studioos.main, looked up at call time. Tests patch these names on studioos.main
    (dummy_password_check), and the split must not edit a test, so the patch point stays there."""
    from . import main
    return main


class LoginIn(BaseModel):
    username: str=Field(min_length=3,max_length=200)   # the username, or the email address on the account
    password: str=Field(max_length=200)
    otp: str=Field(default='',max_length=40)   # 6-digit code or a recovery code


class UserIn(BaseModel):
    username: str=Field(min_length=3,max_length=100,pattern=r'^[a-zA-Z0-9_.-]+$')
    display_name: str=Field(min_length=2,max_length=150)
    password: str | None=Field(default=None,min_length=12,max_length=200)   # leave out to make a passkey-only account
    role: str
    email: str | None = None
    phone: str | None = None
    designation: str | None = None
    department: str | None = None
    joining_date: str | None = None
    custom: dict[str, str] = Field(default_factory=dict, max_length=50)


# v0.6.3: login throttling is stored in the database, so it survives restarts and
# works across workers, and counts failures per username AND per network address.
LOGIN_WINDOW_MINUTES=15


def _limit(name,default,db=None):
    """A sign-in limit: the All settings screen's value when the Admin set one there (read on the caller's session),
    otherwise the server file, otherwise the default."""
    from .settings_catalog import saved_for_env
    saved=saved_for_env(name,db)
    if saved is not None:return max(1,int(saved))
    try:return max(1,int(os.getenv(name,str(default))))
    except ValueError:return default


def _trusted_proxy_networks():
    """STUDIOOS_TRUSTED_PROXIES: addresses or ranges of the proxies in front of the app, e.g. "10.0.0.1, 192.0.2.0/24"."""
    import ipaddress
    nets=[]
    for part in os.getenv('STUDIOOS_TRUSTED_PROXIES','').split(','):
        part=part.strip()
        if not part:continue
        try:nets.append(ipaddress.ip_network(part,strict=False))
        except ValueError:continue   # a bad entry is skipped, never trusted
    return nets


def _in(nets,text):
    import ipaddress
    try:addr=ipaddress.ip_address(text)
    except ValueError:return False
    return any(addr in n for n in nets)


def client_ip(request:Request)->str:
    """The caller's address. The X-Forwarded-For header is believed only when the request itself came from a
    proxy listed in STUDIOOS_TRUSTED_PROXIES; then the real caller is the first address, reading from the right,
    that is not one of those proxies. Without the list the header is never trusted."""
    peer=(request.client.host if request.client else 'unknown')[:120]
    nets=_trusted_proxy_networks()
    if not nets or not _in(nets,peer):return peer
    entries=[e.strip() for e in request.headers.get('x-forwarded-for','').split(',') if e.strip()]
    import ipaddress
    for entry in reversed(entries):
        try:ipaddress.ip_address(entry)
        except ValueError:return peer   # junk in the header: do not guess
        if not _in(nets,entry):return entry[:120]
    return peer


def _recent_failures(db,key_type,key):
    since=now()-timedelta(minutes=LOGIN_WINDOW_MINUTES)
    return db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.key_type==key_type,LoginAttempt.key==key,LoginAttempt.created_at>=since)) or 0


def _record_failure(db,username_key,ip):
    db.add(LoginAttempt(key_type='user',key=username_key));db.add(LoginAttempt(key_type='ip',key=ip));db.commit()


def _login_error(status,detail,**extra):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=status,content={'detail':detail,**extra})


def _session_cookies(response,token,csrf):
    secure=os.getenv('STUDIOOS_SECURE_COOKIE','false').casefold()=='true'
    response.set_cookie('studioos_session',token,httponly=True,secure=secure,samesite='strict',max_age=43200,path='/')
    response.set_cookie('studioos_csrf',csrf,httponly=False,secure=secure,samesite='strict',max_age=43200,path='/')


def _account(db,typed):
    """The active account a person means by what they typed: their username, or else the one account with that email.
    An email that two accounts share names nobody (they sign in with their usernames)."""
    user=db.scalar(select(User).where(User.username==typed,User.active.is_(True)))
    if user is None and '@' in typed:
        found=db.scalars(select(User).where(func.lower(User.email)==typed.strip().lower(),User.active.is_(True)).limit(2)).all()
        user=found[0] if len(found)==1 else None
    return user


@router.post('/api/auth/login')
def login(v:LoginIn, request:Request, response:Response):
    if passwordless():raise HTTPException(403,PASSWORDS_OFF)
    ip=client_ip(request)
    with SessionLocal() as db:
        user=_account(db,v.username)
        # One lock-out count per account, whether the username or the email was typed.
        key=(user.username if user else v.username).casefold()[:120]
        if (_recent_failures(db,'user',key)>=_limit('STUDIOOS_LOGIN_MAX_PER_USER',6,db) or
            _recent_failures(db,'ip',ip)>=_limit('STUDIOOS_LOGIN_MAX_PER_IP',30,db)):
            raise HTTPException(429,f'Too many failed sign-ins. Try again in {LOGIN_WINDOW_MINUTES} minutes.')
        db.execute(delete(LoginAttempt).where(LoginAttempt.created_at<now()-timedelta(days=1)));db.commit()
        # Always run a full password hash BEFORE taking a row lock, including for unknown/disabled users,
        # so response time does not reveal usernames and PBKDF2 CPU does not hold a DB row lock.
        if not user:
            _main().dummy_password_check(v.password)
        if not user or not password_ok(v.password,user.password_hash):
            _record_failure(db,key,ip)
            raise HTTPException(401,WRONG_SIGN_IN)
        user=db.scalar(select(User).where(User.id==user.id,User.active.is_(True)).with_for_update())
        if not user:
            raise HTTPException(401,WRONG_SIGN_IN)
        if user.totp_enabled:
            if not v.otp.strip():
                # Password correct; ask for the second factor. Nothing is counted or issued.
                return _login_error(401,'Enter the 6-digit code from your authenticator app.',otp_required=True)
            step=totp.verify(_secret_or_503(user),v.otp,user.totp_last_step)
            if step is not None:
                user.totp_last_step=step
            else:
                hashed=totp.hash_recovery_code(v.otp)
                codes=list(user.recovery_code_hashes or [])
                if hashed in codes:
                    codes.remove(hashed);user.recovery_code_hashes=codes
                    add_audit(db,'recovery_code_used','user',user.id,f'{user.username} signed in with a recovery code; {len(codes)} left',actor=user.username)
                else:
                    _record_failure(db,key,ip)
                    return _login_error(401,'That two-factor code is not valid. Try the newest code.',otp_required=True)
        db.execute(delete(LoginAttempt).where(LoginAttempt.key_type=='user',LoginAttempt.key==key))
        token,csrf=make_session(db,user)
        _session_cookies(response,token,csrf)
        return {'user':signed_in(user),'two_factor_setup_required':admin_needs_2fa(user), 'email_needed':email_needed(user), 'profile_needed':profile_needed(user), 'roles': role_lists()}


# ---- first-time owner setup ---------------------------------------------------
class OwnerSetupIn(BaseModel):
    setup_code: str = Field(min_length=1,max_length=200)
    username: str = Field(min_length=3,max_length=100,pattern=r'^[a-zA-Z0-9_.-]+$')
    display_name: str = Field(min_length=2,max_length=150)
    password: str | None = Field(default=None,min_length=12,max_length=200)   # not used while passwords are switched off


def _setup_open(db):
    return bool(setup_code()) and db.scalar(select(User.id).limit(1)) is None


@router.get('/api/auth/setup')
def owner_setup_status():
    with SessionLocal() as db:
        return {'needed':_setup_open(db)}


@router.post('/api/auth/setup')
def owner_setup(v:OwnerSetupIn,request:Request,response:Response):
    """Create the owner account once, on a StudioOS with no accounts, using STUDIOOS_SETUP_CODE."""
    ip=client_ip(request)
    with SessionLocal() as db:
        if not _setup_open(db):
            raise HTTPException(409,'StudioOS is already set up. Sign in instead.')
        if _recent_failures(db,'setup-ip',ip)>=_limit('STUDIOOS_LOGIN_MAX_PER_IP',30,db):
            raise HTTPException(429,f'Too many wrong setup codes. Try again in {LOGIN_WINDOW_MINUTES} minutes.')
        if not hmac.compare_digest(v.setup_code.strip().encode(),setup_code().encode()):
            db.add(LoginAttempt(key_type='setup-ip',key=ip));db.commit()
            raise HTTPException(403,'That setup code is not right.')
        if passwordless():
            if v.password is not None:raise HTTPException(400,PASSWORDS_OFF)
            password_hash=NO_PASSWORD
        else:
            if v.password is None:raise HTTPException(400,'Choose a password (12 or more characters).')
            try:check_new_password(v.password,v.username)
            except ValueError as e:raise HTTPException(400,str(e))
            if environment()=='production' and len(v.password)<16:
                raise HTTPException(400,'For live data the owner password must be at least 16 characters')
            password_hash=hash_password(v.password)
        owner=User(username=v.username,display_name=v.display_name,role='admin',password_hash=password_hash)
        try:
            # The fixed key can be inserted only once, so two people cannot both become the owner.
            db.add(Config(key='owner_setup_done',value=v.username));db.add(owner);db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409,'StudioOS is already set up. Sign in instead.')
        add_audit(db,'owner_setup','user',owner.id,f'Owner account {owner.username} created on the first-time setup screen',actor=owner.username)
        if passwordless():
            # No password to sign in with yet: hand over a one-time link to create the first passkey.
            from .passkey_enrol_routes import issue_link, link_url
            token,expires=issue_link(db,owner,'first_passkey','Owner setup',owner.username)
            db.commit()
            return {'enrolment_link':link_url(token),'enrolment_expires_at':expires.isoformat()}
        token,csrf=make_session(db,owner)
        _session_cookies(response,token,csrf)
        return {'user':signed_in(owner),'two_factor_setup_required':admin_needs_2fa(owner), 'email_needed':email_needed(owner), 'profile_needed':profile_needed(owner), 'roles': role_lists()}


# ---- forgot password ----------------------------------------------------------
class ForgotPasswordIn(BaseModel):
    username: str = Field(min_length=3,max_length=200)
    code: str = Field(min_length=6,max_length=10)            # current code from the authenticator app
    recovery_code: str = Field(min_length=6,max_length=40)   # one saved recovery code
    new_password: str = Field(min_length=12,max_length=200)


FORGOT_REFUSED=('Those details do not match. Check the username, the newest code on your phone and an unused recovery code. '
                'This works only if two-factor login was already on.')


@router.post('/api/auth/forgot-password')
def forgot_password(v:ForgotPasswordIn,request:Request):
    """Set a new password without the old one. Needs BOTH the phone code and a saved recovery code.
    Every refusal says the same thing, so it does not reveal which usernames exist."""
    if passwordless():raise HTTPException(403,PASSWORDS_OFF)
    ip=client_ip(request)
    with SessionLocal() as db:
        found=_account(db,v.username)
        key=(found.username if found else v.username).casefold()[:120]
        if (_recent_failures(db,'reset-usr',key)>=_limit('STUDIOOS_LOGIN_MAX_PER_USER',6,db) or
            _recent_failures(db,'reset-ip',ip)>=_limit('STUDIOOS_LOGIN_MAX_PER_IP',30,db)):
            raise HTTPException(429,f'Too many failed attempts. Try again in {LOGIN_WINDOW_MINUTES} minutes.')
        # Checked first, from what was typed only, so a rejected password spends no code.
        try:check_new_password(v.new_password,found.username if found else v.username)
        except ValueError as e:raise HTTPException(400,str(e))
        user=db.scalar(select(User).where(User.id==found.id,User.active.is_(True)).with_for_update()) if found else None
        step=None;codes=[];hashed=totp.hash_recovery_code(v.recovery_code)
        if user and user.totp_enabled:
            step=totp.verify(_secret_or_503(user),v.code,user.totp_last_step)
            codes=list(user.recovery_code_hashes or [])
        if step is None or hashed not in codes:
            db.add_all([LoginAttempt(key_type='reset-usr',key=key),LoginAttempt(key_type='reset-ip',key=ip)]);db.commit()
            raise HTTPException(403,FORGOT_REFUSED)
        codes.remove(hashed)
        user.recovery_code_hashes=codes;user.totp_last_step=step
        user.password_hash=hash_password(v.new_password)
        ended=end_user_sessions(db,user.id)
        db.execute(delete(LoginAttempt).where(LoginAttempt.key_type.in_(('user','reset-usr')),LoginAttempt.key==key))
        add_audit(db,'forgot_password_reset','user',user.id,
                  f'{user.username} set a new password with two-factor codes; {len(codes)} recovery codes left; {ended} sessions ended',actor=user.username)
        db.commit()
        return {'ok':True,'recovery_codes_left':len(codes)}


@router.get('/api/auth/me')
def whoami(user:User=Depends(current_user)):
    return {'user':signed_in(user),'two_factor_setup_required':admin_needs_2fa(user), 'email_needed':email_needed(user), 'profile_needed':profile_needed(user), 'roles': role_lists()}


class MyEmailIn(BaseModel):
    email: str = Field(min_length=3,max_length=200)


@router.post('/api/auth/email')
def save_my_email(v:MyEmailIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """The email address asked for after sign-in. It only fills in a missing one: changing an address that already
    works goes through the person's details in People, as before."""
    me=_locked_me(db,user);address=v.email.strip()
    if not address_ok(address):raise HTTPException(400,'That does not look like an email address. Check it and try again.')
    if not email_needed(me):raise HTTPException(409,'Your account already has an email address. Change it in your details under People.')
    if db.scalar(select(User.id).where(func.lower(User.email)==address.lower(),User.id!=me.id).limit(1)):
        raise HTTPException(409,'Another account already uses that email address. Use your own.')
    me.email=address
    add_audit(db,'email_added','user',me.id,f'{me.username} added their email address after signing in',actor=me.username)
    db.commit()
    return {'ok':True}


# ---- v0.6.3 two-factor login (TOTP) -------------------------------------------
class TwoFactorSetupIn(BaseModel):
    password: str = Field(default='',max_length=200)
    code: str | None = Field(default=None,min_length=6,max_length=40)
    passkey: dict | None = None   # a fresh passkey answer instead of password and code


class TwoFactorCodeIn(BaseModel):
    code: str = Field(min_length=6,max_length=40)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=5,max_length=300)


class TwoFactorConfirmIn(BaseModel):
    password: str = Field(default='',max_length=200)
    code: str | None = Field(default=None,min_length=6,max_length=40)
    passkey: dict | None = None   # a fresh passkey answer instead of password and code


def _me(db,user):
    me=db.get(User,user.id)
    if not me:raise HTTPException(401,'Account not found')
    return me


def _locked_me(db,user):
    me=db.get(User,user.id,with_for_update=True)
    if not me or not me.active:
        raise HTTPException(401,'Account not found')
    return me


def _session_hash(request):
    return hashlib.sha256(request.cookies.get('studioos_session','').encode()).hexdigest()


def _check_password(me,password):
    if not password_ok(password,me.password_hash):raise HTTPException(403,'Password is incorrect')


def _secret_or_503(user,pending=False):
    """The person's secret, or a plain 503 when its key file is missing or does not match."""
    try:return secret_box.read_pending(user) if pending else secret_box.read_secret(user)
    except secret_box.KeyProblem as e:raise HTTPException(503,str(e))


def _check_current_code(db,me,code):
    """Accept a current authenticator code (not reused) or an unused recovery code."""
    step=totp.verify(_secret_or_503(me),code,me.totp_last_step)
    if step is not None:
        me.totp_last_step=step;return
    hashed=totp.hash_recovery_code(code);codes=list(me.recovery_code_hashes or [])
    if hashed in codes:
        codes.remove(hashed);me.recovery_code_hashes=codes;return
    raise HTTPException(403,'Two-factor code is not valid')


def check_sensitive_attempt(db, user, request):
    key, ip = user.username.casefold(), client_ip(request)
    if (_recent_failures(db,'verify-usr',key)>=_limit('STUDIOOS_LOGIN_MAX_PER_USER',6,db) or
        _recent_failures(db,'verify-ip',ip)>=_limit('STUDIOOS_LOGIN_MAX_PER_IP',30,db)):
        raise HTTPException(429,f'Too many failed checks. Try again in {LOGIN_WINDOW_MINUTES} minutes.')


def record_sensitive_failure(db, user, request):
    key, ip = user.username.casefold(), client_ip(request)
    db.add_all([LoginAttempt(key_type='verify-usr',key=key),LoginAttempt(key_type='verify-ip',key=ip)])
    db.commit()


def confirm_sensitive_action(db, user, request, password, code, passkey=None):
    """Re-check the person before a sensitive action: a fresh passkey answer, or else password (and 2FA code)."""
    check_sensitive_attempt(db,user,request)
    try:
        if passkey is not None:
            from .passkey_routes import verify_confirmation
            verify_confirmation(db,user,passkey)
            return
        if passwordless():raise HTTPException(403,'Passwords are switched off. Confirm with your passkey.')
        _check_password(user,password)
        if user.totp_enabled:
            if not code:
                raise HTTPException(403,'Enter a code from your current authenticator or use a recovery code.')
            _check_current_code(db,user,code)
    except HTTPException as error:
        if error.status_code==403:
            record_sensitive_failure(db,user,request)
        raise


@router.get('/api/auth/2fa')
def two_factor_status(user:User=Depends(current_user),db:Session=Depends(get_db)):
    me=_me(db,user)
    return {'enabled':bool(me.totp_enabled),'setup_in_progress':secret_box.has_pending(me),
            'required':admin_needs_2fa(me) or (me.role=='admin' and admin_2fa_required()),
            'recovery_codes_left':len(me.recovery_code_hashes or []) if me.totp_enabled else 0}


@router.post('/api/auth/2fa/setup')
def two_factor_setup(v:TwoFactorSetupIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Start (or restart, for a new phone) setup. Returns the secret ONCE."""
    me=_locked_me(db,user)
    confirm_sensitive_action(db,me,request,v.password,v.code,v.passkey)
    secret=totp.new_secret();secret_box.write_pending(me,secret)
    me.totp_pending_session_hash=_session_hash(request)
    uri=totp.provisioning_uri(secret,me.username)
    import qrcode
    image=BytesIO()
    qrcode.make(uri).save(image,format='PNG')
    add_audit(db,'2fa_setup_started','user',me.id,f'{me.username} started two-factor setup',actor=me.username)
    db.commit()
    return {'secret':secret,'otpauth_uri':uri,'qr_png':base64.b64encode(image.getvalue()).decode('ascii'),
            'instructions':'Add this key to an authenticator app (tap the link on your phone, or type the key), then enter the 6-digit code to finish.'}


@router.post('/api/auth/2fa/enable')
def two_factor_enable(v:TwoFactorCodeIn,request:Request,response:Response,user:User=Depends(current_user),db:Session=Depends(get_db)):
    me=_locked_me(db,user)
    check_sensitive_attempt(db,me,request)
    keep=_session_hash(request)
    if not secret_box.has_pending(me) or not hmac.compare_digest(me.totp_pending_session_hash or '',keep):
        raise HTTPException(409,'Start two-factor setup on this device first')
    pending=_secret_or_503(me,pending=True)
    step=totp.verify(pending,v.code)
    if step is None:
        record_sensitive_failure(db,me,request)
        raise HTTPException(400,'That code does not match. Check the time on your phone and try the newest code.')
    codes=totp.new_recovery_codes()
    secret_box.write_secret(me,pending);secret_box.write_pending(me,None)
    me.totp_enabled=True;me.totp_last_step=step
    me.recovery_code_hashes=[totp.hash_recovery_code(c) for c in codes]
    ended=end_user_sessions(db,me.id,keep_token_hash=keep)
    token,csrf=rotate_session(db,me,keep)
    add_audit(db,'2fa_enabled','user',me.id,f'{me.username} turned on two-factor login; {ended} other sessions ended',actor=me.username)
    db.commit()
    _session_cookies(response,token,csrf)
    return {'enabled':True,'recovery_codes':codes,'other_sessions_ended':ended,
            'note':'Save these recovery codes somewhere safe. Each works once if you lose your phone. They will not be shown again.'}


@router.post('/api/auth/2fa/recovery-codes')
def two_factor_new_codes(v:TwoFactorConfirmIn,request:Request,user:User=Depends(current_user),db:Session=Depends(get_db)):
    me=_locked_me(db,user)
    if not me.totp_enabled:raise HTTPException(409,'Two-factor login is not on')
    confirm_sensitive_action(db,me,request,v.password,v.code,v.passkey)
    codes=totp.new_recovery_codes();me.recovery_code_hashes=[totp.hash_recovery_code(c) for c in codes]
    add_audit(db,'2fa_recovery_codes','user',me.id,f'{me.username} replaced their recovery codes',actor=me.username)
    db.commit();return {'recovery_codes':codes}


@router.post('/api/auth/2fa/disable')
def two_factor_disable(v:TwoFactorConfirmIn,request:Request,response:Response,user:User=Depends(current_user),db:Session=Depends(get_db)):
    me=_locked_me(db,user)
    if not me.totp_enabled:raise HTTPException(409,'Two-factor login is not on')
    if me.role=='admin' and admin_2fa_required():
        raise HTTPException(409,'Two-factor login is required for the Admin. To move to a new phone, run setup again instead.')
    confirm_sensitive_action(db,me,request,v.password,v.code,v.passkey)
    me.totp_enabled=False;secret_box.clear(me);me.recovery_code_hashes=None
    keep=_session_hash(request)
    end_user_sessions(db,me.id,keep_token_hash=keep)
    token,csrf=rotate_session(db,me,keep)
    add_audit(db,'2fa_disabled','user',me.id,f'{me.username} turned off two-factor login',actor=me.username)
    db.commit()
    _session_cookies(response,token,csrf)
    return {'enabled':False}


@router.post('/api/users/{user_id}/reset-2fa')
def reset_user_two_factor(user_id:int,v:ReasonIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Admin clears an employee's two-factor login (e.g. lost phone) and signs them out."""
    target=_managed_user(db,user_id,user)
    target.totp_enabled=False;secret_box.clear(target);target.recovery_code_hashes=None
    ended=end_user_sessions(db,target.id)
    add_audit(db,'2fa_reset','user',target.id,f'Two-factor login reset for {target.username}: {v.reason}',actor=user.username)
    db.commit();return {'ok':True,'sessions_ended':ended}


@router.post('/api/auth/logout')
def logout(request:Request,response:Response,user:User=Depends(current_user)):
    token=request.cookies.get('studioos_session','')
    with SessionLocal() as db:
        item=db.get(LoginSession,hashlib.sha256(token.encode()).hexdigest())
        if item: db.delete(item);db.commit()
    response.delete_cookie('studioos_session',path='/');response.delete_cookie('studioos_csrf',path='/')
    return {'ok':True}


@router.get('/api/users')
def get_users(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .form_fields import PERSON_FIELDS, person_values, record_details

    members={}
    for m in db.scalars(select(ProjectMember)).all():members.setdefault(m.user_id,[]).append(m.project_id)
    from .time_rules import salary_of

    custom = person_values(db)
    from .people_rules import jobs_in_force
    jobs = jobs_in_force(db)   # People owns the job: the designation and department in force today, not as first saved
    # Owner only (this route is Admin only): the salary in force and the hourly cost it gives.
    return [{**user_dict(u), **record_details(u, PERSON_FIELDS),
             'designation': jobs[u.id]['designation'], 'department': jobs[u.id]['department'],
             'project_ids':sorted(members.get(u.id,[])),
             'sees_all_projects':sees_all_projects(u), 'custom_fields': custom.get(u.id, []),
             'salary': salary_of(db, u.id)}
            for u in db.scalars(select(User).order_by(User.username)).all()]


@router.post('/api/users')
def add_user(v:UserIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .form_fields import PERSON_FIELDS, PERSON_VALUES_TYPE, checked_custom_values, details

    if v.role not in ROLES: raise HTTPException(400,'Invalid role')
    if v.role=='admin': raise HTTPException(403,'The admin role is reserved for the existing owner account')
    if v.password is not None and passwordless(): raise HTTPException(400,'Passwords are switched off. Leave the password out; a one-time sign-in link is made for the person.')
    if db.scalar(select(User).where(User.username==v.username)): raise HTTPException(409,'Username already exists')
    try:
        if v.password is not None:check_new_password(v.password, v.username)
        data = v.model_dump(exclude={'password'})
        fields = details(data, PERSON_FIELDS)
        custom = checked_custom_values(db, 'person', {**data, **fields, 'password': True})
    except ValueError as e:raise HTTPException(400,str(e))
    if v.password is None:
        # A passkey-only account: no password exists, so no password can ever match. The Admin hands over a one-time link.
        from .passkey_enrol_routes import issue_link, link_url
        from .passkey_routes import _config
        _config()   # a plain 'passkeys are not set up' answer before anything is created
        created=User(username=v.username,display_name=v.display_name,role=v.role,password_hash=NO_PASSWORD,**fields)
        db.add(created);db.flush();add_audit(db,'create','user',created.id,f'Created {v.role} user {v.username} (passkey only)',actor=user.username)
        token,expires=issue_link(db,created,'first_passkey','New person added without a password',user.username)
        db.commit();return {**user_dict(created),'enrolment_link':link_url(token),'enrolment_expires_at':expires.isoformat()}
    created=User(username=v.username,display_name=v.display_name,role=v.role,password_hash=hash_password(v.password), **fields)
    db.add(created);db.flush();add_audit(db,'create','user',created.id,f'Created {v.role} user {v.username}',actor=user.username)
    if custom:
        from .main import _manual_draft

        draft = _manual_draft(db, user, PERSON_VALUES_TYPE, {'user_id': created.id, 'custom': custom},
                              evidence='Extra staff details submitted from the person form')
        return {**user_dict(created), 'ticket_id': draft['ticket_id']}
    db.commit()
    return user_dict(created)


class ActiveIn(BaseModel):
    active: bool
    reason: str = Field(min_length=5,max_length=300)


class RoleIn(BaseModel):
    role: str = Field(min_length=3,max_length=30)
    reason: str = Field(min_length=5,max_length=300)


class PasswordResetIn(BaseModel):
    new_password: str = Field(min_length=12,max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1,max_length=200)
    new_password: str = Field(min_length=12,max_length=200)


def _managed_user(db,user_id,actor):
    """A non-owner account the Admin may manage. The owner account is never managed here."""
    target=db.get(User,user_id)
    if not target:raise HTTPException(404,'User not found')
    if target.id==actor.id:raise HTTPException(409,'Use Change password for your own account; you cannot deactivate yourself')
    if target.role=='admin':raise HTTPException(403,'The owner (admin) account cannot be changed here')
    return target


@router.patch('/api/users/{user_id}/active')
def set_user_active(user_id:int,v:ActiveIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Deactivate or reactivate an employee. Deactivation signs them out everywhere."""
    target=_managed_user(db,user_id,user)
    if target.active==v.active:raise HTTPException(409,'Account already '+('active' if v.active else 'deactivated'))
    target.active=v.active
    ended=0 if v.active else end_user_sessions(db,target.id)
    add_audit(db,'activate' if v.active else 'deactivate','user',target.id,
              f"{'Reactivated' if v.active else 'Deactivated'} {target.username}: {v.reason}",actor=user.username)
    db.commit();return {**user_dict(target),'sessions_ended':ended}


@router.patch('/api/users/{user_id}/role')
def set_user_role(user_id:int,v:RoleIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """The owner moves a person to another role. They are signed out, so the new role starts at their next sign-in."""
    target=_managed_user(db,user_id,user)
    if v.role not in ROLES:raise HTTPException(400,'Choose a role from the list')
    if v.role=='admin':raise HTTPException(403,'The admin role is reserved for the existing owner account')
    if target.role==v.role:raise HTTPException(409,'They already have this role')
    before,target.role=target.role,v.role
    ended=end_user_sessions(db,target.id)
    add_audit(db,'role','user',target.id,f'Role of {target.username} changed from {before} to {v.role}: {v.reason}',actor=user.username)
    db.commit();return {**user_dict(target),'sessions_ended':ended}


@router.post('/api/users/{user_id}/reset-password')
def reset_user_password(user_id:int,v:PasswordResetIn,after:BackgroundTasks,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Admin sets a new password for an employee and signs them out everywhere."""
    if passwordless():raise HTTPException(409,'Passwords are switched off. Use Sign-in link or Lost device instead.')
    target=_managed_user(db,user_id,user)
    try:check_new_password(v.new_password,target.username)
    except ValueError as e:raise HTTPException(400,str(e))
    target.password_hash=hash_password(v.new_password)
    ended=end_user_sessions(db,target.id)
    add_audit(db,'reset_password','user',target.id,f'Password reset for {target.username}; {ended} sessions ended',actor=user.username)
    db.commit()
    from .password_reset_routes import tell_changed
    after.add_task(tell_changed,target.id,f'{user.display_name or user.username} set a new password for you')
    return {'ok':True,'sessions_ended':ended}


@router.post('/api/auth/change-password')
def change_own_password(v:PasswordChangeIn,request:Request,after:BackgroundTasks,response:Response,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Any user changes their own password; their other sessions are signed out."""
    if passwordless():raise HTTPException(409,PASSWORDS_OFF)
    me=_locked_me(db,user)
    if me:check_sensitive_attempt(db,me,request)
    if not me or not password_ok(v.current_password,me.password_hash):
        if me:record_sensitive_failure(db,me,request)
        raise HTTPException(403,'Current password is incorrect')
    if password_ok(v.new_password,me.password_hash):raise HTTPException(400,'New password must be different')
    try:check_new_password(v.new_password,me.username)
    except ValueError as e:raise HTTPException(400,str(e))
    me.password_hash=hash_password(v.new_password)
    keep=_session_hash(request)
    ended=end_user_sessions(db,me.id,keep_token_hash=keep)
    token,csrf=rotate_session(db,me,keep)
    add_audit(db,'change_password','user',me.id,f'{me.username} changed their password; {ended} other sessions ended',actor=me.username)
    db.commit()
    _session_cookies(response,token,csrf)
    from .password_reset_routes import tell_changed
    after.add_task(tell_changed,me.id,'Your password was changed in My account')
    return {'ok':True,'other_sessions_ended':ended}


class MembersIn(BaseModel):
    user_ids: list[int] = Field(default_factory=list,max_length=500)


def _members_out(db,project_id):
    rows=db.scalars(select(ProjectMember).where(ProjectMember.project_id==project_id)).all()
    users={u.id:u for u in db.scalars(select(User)).all()}
    return {'project_id':project_id,'members':[{'user_id':m.user_id,'username':users[m.user_id].username,
             'display_name':users[m.user_id].display_name,'role':users[m.user_id].role} for m in rows if m.user_id in users],
            'note':'The owner, managers and accounts see every project without being listed here.'}


@router.get('/api/projects/{project_id}/members')
def get_project_members(project_id:int,user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    p=db.get(Project,project_id)
    if not p or p.deleted_at:raise HTTPException(404,'Project not found')
    return _members_out(db,project_id)


@router.put('/api/projects/{project_id}/members')
def set_project_members(project_id:int,v:MembersIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Replace the list of staff assigned to a project (Admin only, audited)."""
    p=db.get(Project,project_id,with_for_update=True,populate_existing=True)
    if not p or p.deleted_at:raise HTTPException(404,'Project not found')
    wanted=set(v.user_ids)
    found={u.id:u for u in db.scalars(select(User).where(User.id.in_(wanted or {-1}))).all()}
    if set(found)!=wanted:raise HTTPException(400,'One or more users do not exist')
    current={m.user_id:m for m in db.scalars(select(ProjectMember).where(ProjectMember.project_id==project_id)).all()}
    added=sorted(wanted-set(current));removed=sorted(set(current)-wanted)
    names={u.id:u.username for u in db.scalars(select(User)).all()}
    for uid in removed:db.delete(current[uid])
    for uid in added:db.add(ProjectMember(project_id=project_id,user_id=uid,added_by=user.username))
    if added or removed:
        add_audit(db,'project_members','project',project_id,
            f"Members of {p.name}: added {[names.get(u,u) for u in added]}, removed {[names.get(u,u) for u in removed]}",actor=user.username)
    db.commit()
    return _members_out(db,project_id)
