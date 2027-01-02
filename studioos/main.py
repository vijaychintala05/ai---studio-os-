"""StudioOS prototype API. Run: uvicorn studioos.main:app --host 127.0.0.1 --port 8000"""
from __future__ import annotations
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from decimal import Decimal
from functools import lru_cache
from typing import Literal
import anyio.to_thread
from fastapi import FastAPI, HTTPException, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field, StrictInt, field_validator
from sqlalchemy import case, select, func, or_, text, delete
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased
from .activity_words import _plain_audit, _said_of_items, everybody, sender_names
from .roles import PERSONAL_TASK_ROLES
from .db import (SessionLocal, init_db, Project, Task, Cost, Payment, SiteReport,
                 Document, Audit, ChatBlockSnapshot, ChatFeedback, ChatFigureSnapshot, ChatRevision, ChatSession, Config, SchemaSuggestion, add_audit,
                 User, LoginSession, FinancialAdjustment, PaymentReversal, ChatMessage, ContextSummary, WriteJournal, now,
                 ApprovalTicket, ApprovalTicketItem, TicketRecordLink, TicketRecordEvent, Party, FlexibleRecord, NewTypeInbox, SchemaDesign, DataDictionaryEntry,
                 ProjectMember, LoginAttempt)
from .security import ensure_admin, current_user, permit, ROLES, FINANCE_READ, FINANCE_WRITE, APPROVERS, session_from_request, dummy_password_check, MONEY_ITEM_TYPES
from . import totp
from .two_person import is_own_entry, is_owner_self_approval, OWN_TICKET_MESSAGE, SUBMITTER_APPROVED_MESSAGE   # the one two-person check
from .work_rules_core import CLOSED_TASK_STATUSES   # the one list of finished task states
from .roles import BOOKS_ROLES, MONEY_WRITE_ROLES
from . import chat_ux
from . import form_fields
from . import project_budget
from . import task_panel
import hashlib
import secrets
from sqlalchemy.exc import OperationalError
from .providers import parse_money, detect_money, project_match, vendor_match, extract, ENV_KEY_NAMES
from .agent_runtime import list_agents, run_review, financial_review, AGENT_NAMES
from .hooks import status as hook_status
from .context_manager import ACTION_SCOPE_MARK, CHAT_WINDOW, LINKS_MARK, maybe_compact, context_for_model, pin_scope, redact_words
from .ticket_intelligence import SIMILAR_CLIENT, similarity, source_evidence, review_flags
from .tickets import FINANCE_TYPES, ITEM_TYPES, ALLOWED_FIELDS, RETIRED_TRACKER_KINDS, add_proposal, apply_item, public_ticket, policy, can_review, validate_item, log_decision, item_changes, item_title, record_content_fingerprint, approved_content_digest, review_fingerprint, can_direct_save_operational, has_blocking_flags, over_limit_words
from . import record_types as rtypes
from . import chart_of_accounts as coa
from . import chain
from .db import RecordType
from .access import (person_keys, visible_project_ids, can_access_project, require_project_access, filter_projects,
                     sees_all_projects, ALL_PROJECT_ROLES, can_access_task, task_visible)

@asynccontextmanager
async def lifespan(_app):
    # v0.7.0: with real data (STUDIOOS_ENV=production) refuse to start unless the
    # safety settings are in place. Nothing is written before this check.
    from .data_safety import environment, production_problems
    if environment()=='production':
        problems=production_problems()
        if problems:
            raise RuntimeError('StudioOS will not start with live data until these are fixed:\n - '+'\n - '.join(problems))
        from .secret_box import validate_configuration
        validate_configuration()
    init_db()
    if environment()=='production':
        # v0.16.1: the books are protected by database rules the owner login could switch off.
        from .data_safety import database_role_problems
        from .db import engine as _engine
        problems=database_role_problems(_engine)
        if problems:
            raise RuntimeError('StudioOS will not start with live data until these are fixed:\n - '+'\n - '.join(problems))
    ensure_admin()
    from .passkey_readiness import ensure_ready_at_start
    ensure_ready_at_start()   # refuses STUDIOOS_PASSWORDLESS=true until everyone has passkeys (PASSKEY_PLAN.md)
    # v0.9.0: after every upgrade, check the waiting area against the built record
    # types and draft whatever can now be added. Drafts still need approval.
    try:
        with SessionLocal() as db:
            run_waiting_check(db,None)
    except Exception as error:  # never block start-up
        print('StudioOS: waiting-area check skipped:',str(error)[:200])
    # v0.15.0: the server-side scheduler (daily rules, e-mail, summaries, weekly suggestions).
    from .improve_wiring import start_scheduler, stop_scheduler
    start_scheduler()
    from . import turn_worker
    turn_worker.start()          # runs stored chat turns
    try:
        yield
    finally:
        turn_worker.stop()
        stop_scheduler()

APP_VERSION="0.40.0"
app = FastAPI(title="StudioOS - Provider-neutral Architecture Operations", version=APP_VERSION, lifespan=lifespan)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
from .save_errors import RemoveHiddenNul, plain_answer
from . import send_checks
app.add_middleware(RemoveHiddenNul)   # innermost: runs after sign-in checks


@app.exception_handler(send_checks.CheckFirst)
async def _check_first(_request, question):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=409, content=question.body())


app.add_middleware(GZipMiddleware,minimum_size=1000,compresslevel=5)   # v0.26: faster screens, big responses are compressed. Level 5: nearly as small as 9 for a fraction of the work

from .new_type_routes import router as new_type_router
app.include_router(new_type_router)
from .universal_routes import router as universal_router, finance as finance_router
app.include_router(universal_router)
app.include_router(finance_router)
from .graph_routes import router as graph_router   # v0.10.0: records, links, reports, packs, notices
app.include_router(graph_router)
from .ai_routes import router as ai_router   # v0.11.0: AI reader settings and call log (Admin)
app.include_router(ai_router)
from .views_routes import router as views_router   # v0.12.0: questions, displays, dashboards, layouts
app.include_router(views_router)
from .restructure_routes import router as restructure_router   # v0.13.0: safe type changes (Admin)
app.include_router(restructure_router)
from .intake_routes import router as intake_router   # v0.14.0: inbox, files, imports, WhatsApp and e-mail intake
app.include_router(intake_router)
from .expense_images import router as expense_image_router
app.include_router(expense_image_router)
from .improve_routes import router as improve_router   # v0.15.0: suggestions, summaries, reviews, self-check
app.include_router(improve_router)
from .work_routes import router as work_router   # v0.17.0: stages, links, workflows, templates, recycle list
app.include_router(work_router)
from .time_routes import router as time_router   # v0.18.0: time, calendar, rates, timer, workload
app.include_router(time_router)
from .people_routes import router as people_router   # People tab phase 1: directory, person record, work calendar
app.include_router(people_router)
from .attendance_routes import router as attendance_router   # checking in from a phone, approvals, who is in today
app.include_router(attendance_router)
from .rhythm_routes import router as rhythm_router   # v0.19.0: morning list, project health
app.include_router(rhythm_router)
from .period_routes import router as period_router   # v0.20.0: area locks, legal holds, tax profile
app.include_router(period_router)
from .notification_routes import router as notification_router   # v0.31 R1: in-app notices, read receipts, quiet hours
app.include_router(notification_router)
from .announcement_routes import router as announcement_router   # Message everyone: Admin sends, everyone reads their own
app.include_router(announcement_router)
from .calendar_routes import router as calendar_router   # private calendar links (Google Calendar "From URL")
app.include_router(calendar_router)
from .google_routes import router as google_router   # sign in with Google, task reminders in Google Calendar
app.include_router(google_router)
from .todoist_routes import router as todoist_router   # each person's tasks in their own Todoist
app.include_router(todoist_router)
from .profile_invite_routes import router as profile_invite_router   # "My profile" and the owner's email invitations
app.include_router(profile_invite_router)
from .password_reset_routes import router as password_reset_router   # "Forgot password" by email
app.include_router(password_reset_router)
from .budget_routes import router as budget_router   # v0.21.0: budgets, forecast, health, money view
app.include_router(budget_router)
from .taxdata_routes import router as taxdata_router   # v0.22.0: tax rule data store (empty)
app.include_router(taxdata_router)
from .books_routes import router as books_router   # Books home and the Party page (read-only)
app.include_router(books_router)
from .sales_routes import router as sales_router   # M3: Quotes, Invoices, Receipts, Credit/Debit Notes
app.include_router(sales_router)
from .pdf_routes import router as pdf_branding_router   # how PDFs look + payment history toggle
app.include_router(pdf_branding_router)
from .settings_routes import router as all_settings_router   # Settings > All settings (Admin)
app.include_router(all_settings_router)
from .viewspec_routes import router as viewspec_router   # UI-1: stored views, versions, dry-run check
app.include_router(viewspec_router)
from .project_page import router as project_page_router   # one project's home: sections by role
app.include_router(project_page_router)
from .projectchat import router as project_chat_router   # one shared chat per project
app.include_router(project_chat_router)
from .snag_photos import router as snag_photos_router   # photos of defects, kept as evidence
app.include_router(snag_photos_router)
from .sitework_routes import router as sitework_router   # site work: the switch, snags in two steps, checklists, reports
app.include_router(sitework_router)
from .client_portal_routes import is_portal_host   # client portal (own address per project); its routers are included at the end of this file
from .search_routes import router as search_router   # search overlay: scoped and role-safe
app.include_router(search_router)
from .home_routes import router as home_router   # Home by role
app.include_router(home_router)
from .mywork_routes import router as mywork_router   # Inbox › My work & unified daily brief
app.include_router(mywork_router)

from .deps import get_db   # moved to deps.py so routers can share it without importing this module

# Moved to finance_helpers.py: money formatting, amount parsing, payment and cost totals, project lookups.
# Re-exported here because other modules import these names from studioos.main.
from .finance_helpers import ASK_MONEY_KIND, BOOKS_BILL_PAYMENT_KINDS, BOOKS_ENTRY_MESSAGE, money, parse_amount, payment_sums, cost_net, start_finance_lock, project_dict, project_data, resolve_project, cost_totals


class ProjectIn(BaseModel):
    project_plan: dict | None = None
    milestones: list[str] | None = Field(default=None, max_length=30)   # names, in order
    name: str = Field(min_length=2,max_length=200)
    client: str = Field(default="",max_length=200)
    company_id: int | None = Field(default=None, strict=True)

    @field_validator('company_id', 'client_id', mode='before')
    @classmethod
    def _blank_means_not_chosen(cls, value):
        return None if value in ('', None) else value
    client_id: int | None = Field(default=None, strict=True)
    stage: str = Field(default="",max_length=100)   # blank: the firm's default stage for new projects (Settings)
    budget: str | float | int | None = None
    budget_status: str | None = None
    contract_value: str | float | int | None = None
    contract_status: str | None = None
    service_type: str | None = None
    cost_centre: str | None = None
    location: str = Field(default="", max_length=200)
    client_phone: str = Field(default="", max_length=20)
    client_details: dict | None = None   # a new client filled in from this form: the rest of its contact fields
    start_date: str | None = None
    end_date: str | None = None
    project_code: str | None = None
    project_type: str | None = None
    manager: str | None = None
    description: str | None = None
    custom: dict[str, str] = Field(default_factory=dict)
    request_key: str | None = Field(default=None,min_length=12,max_length=100)


class ProjectBudgetFromInvoiceIn(BaseModel):
    invoice_id: int = Field(gt=0, strict=True)
    basis: str = "after_target_margin"
    margin_bps: int | None = None
    reason: str = ""
    request_key: str | None = Field(default=None, min_length=12, max_length=100)


class ProjectControlsIn(BaseModel):
    dashboard_layouts: dict[str, list[dict]] | None = None
    budget_from_invoice_only: bool | None = None
    payments_require_invoice: bool | None = None
    remind_no_project_budget: bool | None = None
    default_margin_bps: int | None = None
    default_project_stage: str | None = None
    project_code_prefix: str | None = None

class TaskIn(BaseModel):
    room: str = Field(default='', max_length=80)
    trade: str = Field(default='', max_length=80)
    workflow_key: str | None = None
    workflow_version: int | None = None
    project_id: int | None = None
    title: str = Field(min_length=2,max_length=400)
    assignee: str = ""
    due_date: str = ""
    priority: str | None = None
    start_date: str | None = None
    description: str | None = None
    task_type: str = "general"
    visibility: str | None = None
    stage_id: int | None = None
    collaborators: list[str] = Field(default_factory=list)
    estimated_minutes: int | None = None
    status: str | None = None
    subtasks: list = Field(default_factory=list)
    checklist: list = Field(default_factory=list)
    dependencies: list = Field(default_factory=list)
    review_requirement: str = "none"
    reviewer: str = ""
    client_reviewer: str = ""
    attachments: list = Field(default_factory=list)
    links: list = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    recurrence: dict | None = None
    reminders: list = Field(default_factory=list)
    type_fields: dict[str, str] = Field(default_factory=dict)
    branch: str = ""
    custom: dict[str, str] = Field(default_factory=dict)
    request_key: str | None = Field(default=None,min_length=12,max_length=100)
    direct_save: bool = False


class TaskUpdateIn(BaseModel):
    room: str = Field(default='', max_length=80)
    trade: str = Field(default='', max_length=80)
    title: str | None = Field(default=None, min_length=2, max_length=400)
    assignee: str | None = None
    due_date: str | None = None
    start_date: str | None = None
    priority: str | None = None
    description: str | None = None
    status: str | None = None
    progress: int | None = None
    task_type: str | None = None
    visibility: str | None = None
    stage_id: int | None = None
    collaborators: list[str] | None = None
    estimated_minutes: int | None = None
    checklist: list | None = None
    dependencies: list | None = None
    review_requirement: str | None = None
    reviewer: str | None = None
    client_reviewer: str | None = None
    attachments: list | None = None
    links: list | None = None
    tags: list[str] | None = None
    recurrence: dict | None = None
    reminders: list | None = None
    type_fields: dict[str, str] | None = None
    subtasks: list | None = None
    add_time_minutes: int | None = None
    seen: dict | None = Field(default=None, max_length=60)   # the values the form opened with, so nobody's newer change is wiped
    custom: dict[str, str] | None = None   # the owner's extra fields: only the ones changed; a blank clears one
    request_key: str | None = Field(default=None, min_length=12, max_length=100)
    direct_save: bool = False


class TaskControlsIn(BaseModel):
    task_code_prefix: str | None = None
    default_view: str | None = None
    working_days: list[str] | None = None
    personal_task_auto_approve: str | None = None
    evidence_required_for_review: bool | None = None
    evidence_required_types: list[str] | None = None
    allow_direct_progress_move: bool | None = None
    default_checklists: dict[str, list[str]] | None = None


class TaskTemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    stage: str = Field(default='Design and planning', max_length=80)
    task_type: str = Field(default='general', max_length=40)
    title: str = Field(min_length=2, max_length=400)
    description: str | None = Field(default=None, max_length=2000)
    priority: str = Field(default='Medium', max_length=20)
    review_requirement: str = Field(default='none', max_length=30)
    checklist: list[str] = Field(default_factory=list)
    due_offset_days: int | None = None


class ApplyStageTemplatesIn(BaseModel):
    stage: str | None = None
    template_ids: list[int] | None = None


class TaskCommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class TaskEvidenceUploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    base64: str = Field(min_length=1)


class TaskReviewSubmitIn(BaseModel):
    note: str = ""
    links: list | None = None
    attachments: list | None = None


class TaskTransitionIn(TaskReviewSubmitIn):
    status: str = Field(pattern='^(open|in_progress|in_review|blocked|done)$')
    evidence_url: str | None = None


class TaskReviewDecisionIn(BaseModel):
    decision: str = Field(pattern='^(approve|request_changes)$')
    stage: str | None = None   # 'internal' | 'client'
    note: str = ""

class SiteExpenseIn(BaseModel):
    project_id: int | None = None
    title: str = Field(min_length=2,max_length=400)
    vendor: str = Field(default="",max_length=200)
    amount: str | float | int
    request_key: str | None = Field(default=None,min_length=12,max_length=100)
    ledger: bool = False
    vendor_id: int | None = Field(default=None, gt=0, strict=True)
    suggested_vendor_name: str | None = Field(default=None, max_length=200)
    no_vendor: bool = False
    no_vendor_name: str | None = Field(default=None, max_length=120)
    category_id: int | None = Field(default=None, gt=0, strict=True)
    cost_account_id: int | None = Field(default=None, gt=0, strict=True)   # the kind of cost, when there are no categories
    receipt_id: int | None = Field(default=None, gt=0, strict=True)
    receipt_intake_id: int | None = Field(default=None, gt=0, strict=True)
    expense_date: str | None = Field(default=None, max_length=10)
    personal_payment: bool = False

class SiteIn(BaseModel):
    project_id: int
    note: str = Field(min_length=2,max_length=10000)
    date: str | None = Field(default=None,max_length=10)   # the day the report is for (YYYY-MM-DD); blank means the day it is saved
    request_key: str | None = Field(default=None,min_length=12,max_length=100)
    direct_save: bool = False

from .chat_models import ChatIn      # one definition of what a chat message may hold (also used by the V2 turn route)

class ProviderIn(BaseModel):
    provider: str

class ProviderConfigIn(BaseModel):
    provider: str
    api_key: str = Field(default='', max_length=300)
    model: str = Field(default='', max_length=120)
    activate: bool = False




CONTENT_SECURITY_POLICY=("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

def _signed_in_user(request):
    """Who is asking. It reads the database, so it never runs on the event loop: when every database connection was
    busy, waiting for one there stopped the whole server, including the requests that would have freed a connection."""
    with SessionLocal() as db:
        user,_=session_from_request(request,db)
        db.expunge(user)
        return user


# Its own few threads, so people waiting to be checked never take the threads that finish the work already started.
SIGN_IN_THREADS=anyio.CapacityLimiter(6)

def _stamp_now():
    with SessionLocal() as db:
        return _change_stamp(db)


# CSRF-protected, session-authenticated APIs; public resources are the HTML shell,
# login, health, and static CSS/JS only. Never put secrets into JavaScript.
@app.middleware('http')
async def secure_api(request:Request, call_next):
    # Keep the existing Host check for requests on the main listener. Public
    # connector traffic is routed to connector_listener, which only serves /mcp.
    from fastapi.responses import JSONResponse, PlainTextResponse
    from .data_safety import environment
    # Client portal addresses serve ONLY /portal-api/; staff pages, the staff API and the docs are never reachable there,
    # and the portal API is never reachable on the staff address.
    on_portal=is_portal_host(request.headers.get('host',''))
    if on_portal and request.scope.get('path')=='/':request.scope['path']='/portal-api/ui/'   # a client opening their address gets the portal page
    public=os.getenv('STUDIOOS_PUBLIC_HOST','').strip().casefold()
    response=None
    if on_portal!=request.url.path.startswith('/portal-api/'):
        response=PlainTextResponse('Not found',status_code=404,headers={'Cache-Control':'no-store'})
    # v0.14.0: the WhatsApp webhook is the only other path there; it refuses anything not signed.
    elif public and request.headers.get('host','').strip().casefold()==public and request.url.path not in ('/mcp','/api/intake/whatsapp'):
        response=JSONResponse(status_code=404,content={'detail':'Not found'},headers={'Cache-Control':'no-store'})
    elif environment()=='production' and request.url.path in ('/docs','/docs/oauth2-redirect','/redoc','/openapi.json'):
        response=JSONResponse(status_code=404,content={'detail':'Not found'},headers={'Cache-Control':'no-store'})
    # Google sign-in: status, start and Google's return run before anyone is signed in (google_routes checks its own cookie).
    # v0.14.0: the WhatsApp webhook signs its calls instead of signing in (checked in intake_routes).
    if response is None and request.url.path.startswith('/api/') and request.url.path not in ('/api/auth/login','/api/auth/setup','/api/auth/forgot-password','/api/intake/whatsapp','/api/auth/passkey/status','/api/auth/passkey/login/options','/api/auth/passkey/login/verify','/api/auth/enrol/info','/api/auth/enrol/options','/api/auth/enrol/verify','/api/auth/google/status','/api/auth/google/start','/api/auth/google/callback','/api/auth/invite/info','/api/auth/invite/accept','/api/auth/reset/status','/api/auth/reset/request','/api/auth/reset/info','/api/auth/reset/accept'):
        try:
            request.state.authenticated_user=await anyio.to_thread.run_sync(_signed_in_user,request,limiter=SIGN_IN_THREADS)
        except HTTPException as error:
            response=JSONResponse(status_code=error.status_code,content={'detail':error.detail})
    send_checks.asked.set(request.headers.get(send_checks.CHECKS_HEADER,'')[:40])
    if response is None:
        try:
            response=await call_next(request)
        except Exception as error:
            import logging
            known=plain_answer(error)
            if known:
                logging.getLogger('studioos').warning('The database refused %s %s: %s', request.method, request.url.path, type(error).__name__)
                response=JSONResponse(status_code=known[0],content={'detail':known[1]})
            else:
                logging.getLogger('studioos').exception('Unhandled error on %s %s', request.method, request.url.path)
                response=JSONResponse(status_code=500,content={'detail':'Internal server error'})
    if request.method in ('POST','PUT','PATCH','DELETE') and response.status_code<300 and getattr(request.state,'authenticated_user',None) is not None:
        # The stamp as it stood just after this save. The screen that saved reads its data again straight away, so it knows those
        # answers already hold this change and does not read everything a second time when it next asks /api/changes.
        try:response.headers['X-StudioOS-Change']=await anyio.to_thread.run_sync(_stamp_now,limiter=SIGN_IN_THREADS)
        except SQLAlchemyError:pass   # only a saving of time: the change itself is already saved
    if request.url.path.startswith(('/api/','/portal-api/')):
        response.headers['Cache-Control']='no-store'
    elif request.url.path.startswith('/static/') and 'v' in request.query_params:
        # The page asks for its scripts and styles by the fingerprint of their contents, so this address can only ever mean these
        # bytes and the browser may keep them. Any other fingerprint is a page from another version: its files are not kept.
        current=response.status_code in (200,304) and request.query_params['v']==_shell_assets()[3]
        response.headers['Cache-Control']='public, max-age=31536000, immutable' if current else 'no-cache'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    # v0.8.0: microphone allowed for voice input in the chat (this site only).
    response.headers['Permissions-Policy']='camera=(self), microphone=(self), geolocation=(self), payment=()'
    # v0.6.3: only StudioOS's own files may run or style the page. No inline
    # scripts, inline styles or outside sources. FastAPI's /docs pages load
    # scripts from a CDN, so they are left out.
    if response.status_code==404 or not request.url.path.startswith(('/docs','/redoc','/openapi.json')):
        # Standalone document HTML is read-only and has no need for script execution.
        if request.url.path.startswith('/api/universal/documents/') and request.url.path.endswith('/preview.html'):
            response.headers['Content-Security-Policy']="default-src 'none'; style-src 'self'; img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        elif re.fullmatch(r'/api/(?:documents|intake/items|snag-photos)/[0-9]+/file|/api/site/photos/[0-9]+/file|/portal-api/(?:deliverables|conversations/actions)/[0-9]+/file|/portal-api/money/(?:invoices|receipts)/[0-9]+/pdf',request.url.path):
            response.headers['Content-Security-Policy']="default-src 'none'; sandbox; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        else:
            response.headers['Content-Security-Policy']=CONTENT_SECURITY_POLICY
    if os.getenv('STUDIOOS_SECURE_COOKIE','false').casefold()=='true':
        response.headers['Strict-Transport-Security']='max-age=31536000; includeSubDomains'
    return response


# Moved to auth_routes.py: sign-in, two-factor, users, passwords, project members. Included here, at the
# position of its first route, so the route registration order is unchanged.
from .auth_routes import router as auth_router, client_ip   # client_ip stays importable from main (mcp_routes)
app.include_router(auth_router)
from .chat_controls import router as chat_controls_router, next_questions, revision_target, superseded_ids
app.include_router(chat_controls_router)
from .chat_list import router as chat_list_router
app.include_router(chat_list_router)
from .chat_alerts import router as chat_alerts_router
app.include_router(chat_alerts_router)
from .ai_experience_admin import router as ai_experience_router, model_for
app.include_router(ai_experience_router)


def create_project(db, name, client='', budget_paise=0, stage=None, actor='system'):
    """Demo data only (seed.py). Makes a project the same shape as an approved one: a real stage, the approved budget,
    and a linked client contact (BOOKS_PROJECTS_GAPS C3)."""
    from .project_links import matching_clients
    if not name or len(str(name).strip()) < 2: raise ValueError('Project name is required')
    if any(x.name.casefold()==str(name).strip().casefold() for x in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()):
        raise ValueError('A project with that name already exists')
    if budget_paise is None: budget_paise = 0
    if int(budget_paise) < 0: raise ValueError('Budget cannot be negative')
    stage = stage or project_budget.get_controls(db).get('default_project_stage', project_budget.PROJECT_STAGES[0])
    client = str(client or '').strip()
    party = None
    if client:
        found = matching_clients(db, client)
        party = found[0] if found else Party(kind='client', name=client)
        db.add(party); db.flush()
    approved = int(budget_paise) or None
    p = Project(name=str(name).strip(),client=client,client_id=party.id if party else None,budget_paise=int(budget_paise),
                approved_budget_paise=approved,budget_status='approved' if approved else 'not_decided',stage=stage)
    db.add(p); db.flush()
    project_budget.sync_work_budget(db, p, actor)   # the Work project budget is the approved budget (G1)
    add_audit(db,'create','project',p.id,f'Created project {p.name}',actor=actor)
    db.commit(); return p

def create_task(db, project_id, title, assignee='', due_date='', actor='system'):
    if not db.get(Project,project_id): raise ValueError('Project not found')
    if not str(title or '').strip(): raise ValueError('Task title is required')
    t = Task(project_id=project_id,title=title.strip(),assignee=(assignee or '').strip(),due_date=due_date or '')
    db.add(t); db.flush(); add_audit(db,'create','task',t.id,f'Created task: {t.title}',actor=actor); db.commit(); return t

@lru_cache(maxsize=1)
def _shell_assets():
    html=(STATIC/'index.html').read_text(encoding='utf-8')
    assets=sorted(set(re.findall(r'"/static/([^"]+)"', html)))
    fonts=sorted((STATIC/'fonts').glob('Mukta-*.woff2'))
    digest=hashlib.sha256(html.encode())
    for name in assets:
        digest.update((STATIC/name).read_bytes())
    for path in fonts:
        digest.update(path.read_bytes())
    return html, assets, fonts, digest.hexdigest()[:20]


@app.get('/')
def home():
    html,_,_,version=_shell_assets()
    html=html.replace('__APP_VERSION__', APP_VERSION)          # one source: APP_VERSION above
    html=re.sub(r'"/static/([^"]+)"', lambda att: f'"/static/{att[1]}?v={version}"', html)
    return Response(html,media_type='text/html',headers={'Cache-Control':'no-cache'})

@app.get('/manifest.webmanifest',include_in_schema=False)
def web_manifest():
    """Lets a phone install StudioOS on the Home Screen as an app. Phone alerts only work for the installed app."""
    body={"name":"StudioOS","short_name":"StudioOS","start_url":"/","scope":"/","display":"standalone",
          "background_color":"#EFEEEA","theme_color":"#EFEEEA",
          "icons":[{"src":"/static/icon-192.png","sizes":"192x192","type":"image/png"},
                   {"src":"/static/icon-512.png","sizes":"512x512","type":"image/png"}]}
    return Response(json.dumps(body),media_type='application/manifest+json',headers={'Cache-Control':'no-cache'})

@app.get('/sw.js',include_in_schema=False)
def service_worker():
    """The service worker must be served from the root to cover the whole app. It holds no secrets and keeps no API answers."""
    _,assets,fonts,version=_shell_assets()
    worker=(STATIC/'sw.js').read_text(encoding='utf-8')
    paths=['/']+[f'/static/{name}?v={version}' for name in assets]+[f'/static/fonts/{path.name}' for path in fonts]
    worker=worker.replace("'studioos-shell-version'",json.dumps(f'studioos-shell-{version}'))
    worker=worker.replace("['/']",json.dumps(paths))
    return Response(worker,media_type='application/javascript',headers={'Service-Worker-Allowed':'/','Cache-Control':'no-cache'})

@app.get('/health')
def health():
    from fastapi.responses import JSONResponse
    from .data_safety import environment
    from .build_identity import runtime_identity
    from .db import engine
    identity=runtime_identity()
    if identity['version']!=APP_VERSION:
        return JSONResponse(status_code=503,content={"ok":False,"detail":"Build version does not match the shipped source"})
    return {"ok":True,"app":"StudioOS","version":APP_VERSION,"environment":environment(),
            "build":identity,"database_backend":engine.dialect.name}


@app.get('/health/ready')
def health_ready():
    from fastapi.responses import JSONResponse
    from .db import engine
    try:
        with SessionLocal() as db:
            db.execute(text('SELECT 1')).scalar()
        return {"ok":True,"database":"ok","database_backend":engine.dialect.name}
    except Exception:
        return JSONResponse(status_code=503,content={"ok":False,"database":"unavailable"})

@app.get('/api/system/data-safety')
def data_safety_status(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Backups, off-NAS copy and restore tests in plain language (Admin only)."""
    from .data_safety import health as safety_health
    return safety_health()

@app.get('/api/projects')
def get_projects(user:User=Depends(current_user),db:Session=Depends(get_db)):
    from .project_links import project_link_values

    allowed = visible_project_ids(db, user)
    query = select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)
    if allowed is not None:
        query = query.where(Project.id.in_(allowed))
    rows = db.scalars(query).all()
    include_company = user.role in FINANCE_READ
    links = project_link_values(db, [row.id for row in rows], include_company=include_company)
    extra = form_fields.custom_values(db, 'project', [row.id for row in rows])
    projects = [{**project_dict(row), **links[row.id], **form_fields.record_details(row, form_fields.PROJECT_FIELDS),
                 'custom': extra.get(row.id, [])}
                for row in rows]
    if not include_company:
        projects = [
            {k: v for k, v in p.items() if k not in (
                'budget', 'budget_paise', 'approved_budget_paise',
                'budget_status', 'budget_undecided', 'contract_value_paise', 'contract_status',
            )}
            for p in projects
        ]
    return projects

def _form_session_id(user,kind,request_key):
    """One form key gives one conversation id, so a repeat of the same form finds its first ticket."""
    return 'form-'+hashlib.sha256(f'{user.id}|{kind}|{request_key}'.encode()).hexdigest()[:40]

def _first_ticket_for(db,session_id):
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==session_id))
    item=ticket and db.scalar(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id).order_by(ApprovalTicketItem.id))
    if not item:return None
    return {'ticket_id':ticket.id,'item_id':item.id,'state':'pending','changed':False,'repeat':True}

def _draft_new_client_first(db, user, session, details, source_id, provider, client_details=None):
    """A project naming a client who is not in contacts gets that client drafted first, in the same ticket.

    Returns the name when a client draft was added. A person still approves it; approval then links the project to it."""
    from .project_links import CLIENT_KINDS

    name = str(details.get('client') or '').strip()
    rule = INTENT_RULES.get('create_client')
    if details.get('client_id') is not None or len(name) < 2 or (rule and user.role not in rule[0]):
        return None
    wanted = name.casefold()
    known = set(db.scalars(select(Party.name).where(Party.kind.in_(CLIENT_KINDS), Party.deleted_at.is_(None))))
    known |= set(db.scalars(select(Project.client).where(Project.deleted_at.is_(None))))
    # A same or similar name is not drafted: the project draft is flagged so a person says whether it is that client.
    if any(similarity(name, other) >= SIMILAR_CLIENT for other in known if other):
        return None
    drafted = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id).where(
        ApprovalTicket.session_id == session.id, ApprovalTicketItem.item_type == 'create_client',
        ApprovalTicketItem.status != 'rejected'))
    if any(str((item.after_data or {}).get('name') or '').strip().casefold() == wanted for item in drafted):
        return None
    client = {**(client_details or {}), 'name': name, 'phone': details.get('client_phone') or ''}
    _, item = add_proposal(db, session, 'create_client', client, source_id, provider=provider)
    validate_item(db, item)
    return name


def _manual_draft(db, user, kind, data, evidence='Typed form reviewed as a draft', request_key=None, client_details=None):
    import json
    if kind=='work_transition':check_proposal_access(db,user,kind,data)
    session_id=_form_session_id(user,kind,request_key) if request_key else str(uuid.uuid4())
    def replay():
        result = _first_ticket_for(db, session_id)
        if result and (kind.startswith(('work_', 'sitework_')) or kind == 'time_log'):
            source_text = db.scalar(select(ChatMessage.content).where(
                ChatMessage.session_id == session_id, ChatMessage.speaker == 'user').order_by(ChatMessage.id))
            if source_text != evidence + '\n' + json.dumps(data, ensure_ascii=False, sort_keys=True):
                raise HTTPException(409, 'This request was already sent with different details. Review the original ticket.')
        return result

    if request_key:
        again = replay()
        if again:return again
    session=ChatSession(id=session_id,user_id=user.id,pending=None)
    db.add(session)
    try:db.flush()
    except IntegrityError:
        db.rollback()
        again = replay()
        if again:return again
        raise
    source=ChatMessage(session_id=session.id,user_id=user.id,speaker='user',content=evidence+'\n'+json.dumps(data,ensure_ascii=False,sort_keys=True))
    db.add(source);db.flush()
    try:
        new_client = _draft_new_client_first(db, user, session, data, source.id, 'form', client_details) if kind == 'create_project' else None
        ticket,item=add_proposal(db,session,kind,data,source.id,provider='form')
        validate_item(db,item)
        send_checks.check_item(db,item)
    except (ValueError,send_checks.CheckFirst):
        db.rollback();raise
    try:db.commit()
    except IntegrityError:
        db.rollback()
        again = replay() if request_key else None
        if again:return again
        raise
    res = {'ticket_id':ticket.id,'item_id':item.id,'state':'pending','changed':False}
    if new_client:
        res['new_client'] = new_client
    if kind in ('finance_expense', 'finance_po', 'finance_bill', 'finance_direct_bill', 'record_cost'):
        pid = data.get('project_id')
        if pid is None and isinstance(data.get('project'), int):
            pid = data.get('project')
        rem = project_budget.no_budget_reminder(db, pid) if isinstance(pid, int) else None
        if rem:
            res['budget_reminder'] = rem
    return res


def _maybe_direct_save(db: Session, user: User, kind: str, drafted: dict, *, direct_save: bool, note: str) -> dict:
    """When a human submits routine operational work from the UI with direct_save=True,
    auto-approve and commit the ticket in the same request so it never clogs the Inbox.
    Still flows through ApprovalTicket + _approve_and_save (full validation, DB guards, and audit chain)."""
    if not direct_save or drafted.get('state') != 'pending':
        return drafted
    ticket_id = drafted.get('ticket_id')
    item_id = drafted.get('item_id')
    item = db.get(ApprovalTicketItem, item_id) if item_id else None
    if not item or not can_direct_save_operational(db, user, kind, item):
        return {**drafted, 'direct_saved': False}
    db.info['direct_save_operational'] = True
    try:
        from .intake_documents import evidence_operation
        with evidence_operation(db):
            saved = _approve_and_save(ticket_id, ApproveSaveIn(note=note[:300]), user, db)
        if not isinstance(saved, dict):
            return {**drafted, 'direct_saved': False}
        return {
            **drafted,
            'state': 'committed',
            'changed': True,
            'applied': True,
            'direct_saved': True,
            'committed_records': saved.get('committed_records', []),
        }
    except HTTPException:
        return {**drafted, 'direct_saved': False}
    finally:
        db.info.pop('direct_save_operational', None)


@app.get('/api/projects/form-options')
def project_form_options(user: User = Depends(permit('admin', 'manager')), db: Session = Depends(get_db)):
    from .db import AccountingEntity
    from .project_links import CLIENT_KINDS

    companies = db.execute(select(AccountingEntity.id, AccountingEntity.name).order_by(AccountingEntity.name)).mappings()
    clients = db.execute(select(Party.id, Party.name).where(
        Party.kind.in_(CLIENT_KINDS), Party.deleted_at.is_(None),
    ).order_by(Party.name, Party.id)).mappings()
    return {
        'companies': [dict(row) for row in companies],
        'clients': [dict(row) for row in clients],
    }


@app.get('/api/projects/progressive-options')
def project_progressive_options(user: User = Depends(permit('admin', 'manager')), db: Session = Depends(get_db)):
    from .work_routes import templates
    from .access import sees_all_projects
    from .roles import WORK_ROLES
    base = project_form_options(user=user, db=db)
    base['templates'] = templates(user=user, db=db)
    base['plan_owners'] = [
        {'id': u.id, 'name': u.display_name or u.username, 'username': u.username}
        for u in db.scalars(select(User).where(User.active.is_(True)).order_by(User.username))
        if u.role in WORK_ROLES and sees_all_projects(u)
    ]
    managers = [
        {'id': u.id, 'username': u.username, 'display_name': u.display_name or u.username, 'role': u.role}
        for u in db.scalars(select(User).where(User.active.is_(True), User.role != 'viewer').order_by(User.display_name, User.username))
    ]
    next_code, next_cc = project_budget.next_project_code(db)
    return {
        **base,
        'managers': managers,
        'stages': list(project_budget.PROJECT_STAGES),
        'service_types': list(project_budget.SERVICE_TYPES),
        'project_types': list(form_fields.PROJECT_TYPES),
        'controls': project_budget.get_controls(db),
        'next_project_code': next_code,
        'next_cost_centre': next_cc,
    }


@app.get('/api/projects/controls')
def get_project_controls(_user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .roles import ALL_ROLES
    return {'controls': project_budget.get_controls(db), 'stages': list(project_budget.PROJECT_STAGES),
            'widget_options': {role: project_budget.widget_keys(role) for role in ALL_ROLES} if _user.role == 'admin' else {}}


@app.post('/api/projects/controls')
def update_project_controls(v: ProjectControlsIn, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    data = v.model_dump(exclude_none=True)
    try:
        project_budget.validate_controls(data)
        return _manual_draft(db, user, project_budget.PROJECT_CONTROLS_TYPE, data)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/projects/{project_id}/budget-options')
def project_budget_options(project_id: int, user: User = Depends(permit(*FINANCE_READ)), db: Session = Depends(get_db)):
    require_project_access(db, user, project_id)
    proj = db.get(Project, project_id)
    if not proj or proj.deleted_at:
        raise HTTPException(404, 'Project not found')
    from .operating_totals import portfolio_totals, amounts
    by_project, _ = portfolio_totals(db, project_id)
    costs = by_project.get(project_id, amounts(0, 0))
    return {
        'project': project_dict(proj),
        'costs': costs,
        'controls': project_budget.get_controls(db),
        'eligible_invoices': project_budget.eligible_project_invoices(db, project_id),
        'eligible_quotes': project_budget.eligible_project_quotes(db, project_id),
        'revisions': project_budget.budget_revisions_for(db, project_id),
    }


@app.post('/api/projects/{project_id}/budget-from-invoice')
def post_project_budget_from_invoice(
    project_id: int,
    v: ProjectBudgetFromInvoiceIn,
    user: User = Depends(permit('admin', 'manager')),
    db: Session = Depends(get_db),
):
    require_project_access(db, user, project_id)
    data = {
        'project_id': project_id,
        'invoice_id': v.invoice_id,
        'basis': v.basis,
        'reason': v.reason,
    }
    if v.margin_bps is not None:
        data['margin_bps'] = v.margin_bps
    try:
        project_budget.validate_budget_from_invoice(db, data)
        return _manual_draft(db, user, project_budget.BUDGET_FROM_INVOICE_TYPE, data, request_key=v.request_key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get('/api/form-fields')
def create_form_fields(_user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {'forms': form_fields.form_specs(db)}


@app.post('/api/projects')
def post_project(v:ProjectIn,user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    try:
        data = v.model_dump(include={'name', 'client', 'stage', 'location', 'client_phone'})
        data.update(v.model_dump(include={'company_id', 'client_id'}, exclude_unset=True))
        data.update(form_fields.details(v.model_dump(), form_fields.PROJECT_FIELDS))
        if v.project_plan is not None:
            data['project_plan'] = v.project_plan
        if v.milestones:
            data['milestones'] = v.milestones
        if v.service_type:
            data['service_type'] = v.service_type.strip()[:60]
        if v.cost_centre:
            data['cost_centre'] = v.cost_centre.strip()[:40]
        if v.contract_status:
            data['contract_status'] = v.contract_status.strip().lower()
        if v.contract_value is not None and not (isinstance(v.contract_value, str) and not v.contract_value.strip()):
            data['contract_value_paise'] = parse_amount(v.contract_value, allow_zero=True)
            if not v.contract_status:
                data['contract_status'] = 'estimated'
        if v.custom:
            data['custom'] = v.custom
        budget = v.budget
        if budget is None or (isinstance(budget, str) and not budget.strip()) or v.budget_status == 'not_decided':
            data['amount_paise'] = None
            data['budget_status'] = 'not_decided'
        else:
            data['amount_paise'] = parse_amount(budget, allow_zero=True)
            data['budget_status'] = v.budget_status or 'approved'
        new_client = None
        if v.client_details and v.client_id is None:
            from .books_routes import ZohoPartyIn
            new_client = ZohoPartyIn(**{**v.client_details, 'name': v.client, 'request_key': None}).model_dump(
                include=ALLOWED_FIELDS['create_client'])
        return _manual_draft(db, user, 'create_project', data, request_key=v.request_key, client_details=new_client)
    except ValueError as e: raise HTTPException(400,str(e))

def _plain_json(rows):
    """Send a long list as it is. FastAPI otherwise walks through every value first, which takes as long as making the list."""
    from fastapi.responses import JSONResponse
    try:return JSONResponse(rows)
    except (TypeError,ValueError):return rows   # something that is not plain text or a number: let FastAPI turn it into words


@app.get('/api/tasks')
def list_tasks(user:User=Depends(current_user),db:Session=Depends(get_db)):
    return _plain_json(get_tasks(user,db))

def get_tasks(user,db):
    return task_rows(db,visible_project_ids(db,user),user=user)

def task_rows(db,allowed=None,user=None):
    """Open and done tasks visible to the user (project tasks in scope + visible personal tasks)."""
    from .work_models import ProjectStage, TaskStructure
    query = (
        select(Task, Project.name, TaskStructure.stage_id, ProjectStage.name)
        .outerjoin(Project, (Project.id == Task.project_id) & Project.deleted_at.is_(None))
        .outerjoin(TaskStructure, TaskStructure.task_id == Task.id)
        .outerjoin(ProjectStage, (ProjectStage.id == TaskStructure.stage_id) & ProjectStage.deleted_at.is_(None))
        .where(Task.deleted_at.is_(None))
        .order_by(Task.id.desc())
    )
    rows = db.execute(query).all()
    if user is not None:
        rows = [r for r in rows if task_visible(user, allowed, r[0])]
    elif allowed is not None:
        rows = [r for r in rows if r[0].project_id in allowed]
    task_ids = [r[0].id for r in rows]
    extra = form_fields.custom_values(db, 'task', task_ids)
    from .roles import APPROVER_ROLES
    runs = task_panel.task_runs(db, [row[0] for row in rows]) if user and user.role in APPROVER_ROLES else {}
    from .tickets import waiting_task_moves
    waiting = waiting_task_moves(db) if user else {}
    sub_counts: dict[int, int] = {}
    if task_ids:
        for pid, cnt in db.execute(
            select(TaskStructure.parent_task_id, func.count(TaskStructure.task_id))
            .join(Task, Task.id == TaskStructure.task_id)
            .where(TaskStructure.parent_task_id.in_(task_ids), Task.deleted_at.is_(None))
            .group_by(TaskStructure.parent_task_id)
        ):
            if pid is not None:
                sub_counts[pid] = int(cnt)
    return [
        {
            **task_panel.serialize_task_row(
                task, name, stage_id=stage_id, stage_name=stage_name or '', subtask_count=sub_counts.get(task.id, 0)
            ),
            'custom': extra.get(task.id, []),
            **({'run': runs[task.id]} if task.id in runs else {}),
            **({'waiting_status': waiting[task.id]} if task.id in waiting else {}),
        }
        for task, name, stage_id, stage_name in rows
    ]

@app.get('/api/tasks/form-options')
def get_task_form_options(project_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return task_panel.task_form_options(db, user, project_id)

@app.get('/api/tasks/controls')
def get_task_controls(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import task_controls
    return {'controls': task_controls.get_controls(db), 'can_edit': user.role == 'admin'}

@app.post('/api/tasks/controls')
def post_task_controls(v: TaskControlsIn, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    from . import task_controls
    payload = v.model_dump(exclude_unset=True)
    if not payload:
        raise HTTPException(400, 'No task setting changes provided')
    try:
        task_controls.validate_controls(payload)
        return _manual_draft(db, user, task_controls.TASK_CONTROLS_TYPE, payload)
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.get('/api/tasks/templates')
def get_task_templates(stage: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import task_controls
    return {'templates': task_controls.list_templates(db, stage=stage), 'can_edit': user.role == 'admin'}

@app.post('/api/tasks/templates')
def post_task_template(v: TaskTemplateIn, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    from . import task_controls
    payload = v.model_dump()
    try:
        task_controls.validate_template(payload)
        return _manual_draft(db, user, task_controls.TASK_TEMPLATE_CREATE_TYPE, payload)
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.delete('/api/tasks/templates/{template_id}')
def delete_task_template(template_id: int, user: User = Depends(permit('admin')), db: Session = Depends(get_db)):
    from . import task_controls
    task_controls.find_template_to_delete(db, template_id)
    try:
        return _manual_draft(db, user, task_controls.TASK_TEMPLATE_DELETE_TYPE, {'template_id': template_id})
    except ValueError as e:
        raise HTTPException(400, str(e))

@app.get('/api/tasks/reminders')
def get_task_reminders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import task_controls
    stmt = select(Task).where(Task.deleted_at.is_(None))
    all_t = [t for t in db.scalars(stmt).all() if can_access_task(db, user, t)]
    return task_controls.task_reminders_summary(db, all_t)

@app.post('/api/projects/{project_id}/apply-stage-templates')
def apply_project_stage_templates(project_id: int, v: ApplyStageTemplatesIn, user: User = Depends(permit('admin', 'manager', 'architect')), db: Session = Depends(get_db)):
    from datetime import date as _date, timedelta as _td
    from . import task_controls
    project = db.get(Project, project_id)
    if not project or project.deleted_at or not can_access_project(db, user, project_id):
        raise HTTPException(404, 'Project not found')
    stage = (v.stage or project.stage or '').strip() or None
    templates = task_controls.list_templates(db, stage=stage)
    if v.template_ids:
        id_set = set(v.template_ids)
        templates = [t for t in templates if t['id'] in id_set]
    if not templates:
        raise HTTPException(400, f'No task templates found for stage "{stage or "any"}".')
    # Pressing the button twice used to make every task twice: a task already on the project, or already waiting for
    # approval, is not made again.
    on_project = {(x or '').strip().casefold() for x in db.scalars(select(Task.title).where(
        Task.project_id == project.id, Task.deleted_at.is_(None)))}
    waiting = {str((i.after_data or {}).get('title') or '').strip().casefold(): i.ticket_id
               for i in send_checks.waiting_items(db, 'create_task') if (i.after_data or {}).get('project') == project.id}
    wanted = [t for t in templates if t['title'].strip().casefold() not in on_project | set(waiting)]
    if not wanted:
        tickets_waiting = sorted({waiting[t['title'].strip().casefold()] for t in templates if t['title'].strip().casefold() in waiting})
        raise HTTPException(409, f'The stage tasks are already waiting for approval (change request #{tickets_waiting[0]}).' if tickets_waiting
                            else 'Every task of this stage is already on the project.')
    skipped, templates = len(templates) - len(wanted), wanted
    sid = f'manual-tpl-{uuid.uuid4().hex[:16]}'
    session = ChatSession(id=sid, user_id=user.id, pending=None)
    db.add(session); db.flush()
    msg = ChatMessage(session_id=sid, user_id=user.id, speaker='user', content=f'Load {len(templates)} stage tasks for {project.name} ({stage or "all stages"})')
    db.add(msg); db.flush()
    from . import chart_of_accounts
    today = chart_of_accounts.local_today()
    ticket = None
    items = []
    reviewer = task_controls.default_reviewer(db, user, project.id)
    for tpl in templates:
        due = (today + _td(days=int(tpl['due_offset_days']))).isoformat() if tpl.get('due_offset_days') is not None else ''
        data = {
            'project': project.id,
            'title': tpl['title'],
            'description': tpl.get('description') or None,
            'task_type': tpl.get('task_type') or 'general',
            'priority': tpl.get('priority') or 'Medium',
            'review_requirement': tpl.get('review_requirement') or 'none',
            # An internal review needs a named person, or the request could never be approved.
            **({'reviewer': reviewer} if tpl.get('review_requirement') in ('internal', 'internal_and_client') else {}),
            'checklist': [{'text': c, 'done': False} for c in (tpl.get('checklist') or [])],
            'due_date': due,
            'status': 'open',
        }
        ticket, item = add_proposal(db, session, 'create_task', data, msg.id, provider='manual')
        items.append(item.id)
    db.commit()
    return {'ticket_id': ticket.id, 'item_ids': items, 'count': len(items), 'stage': stage, 'skipped': skipped}

@app.get('/api/tasks/{task_id}/comments')
def get_task_comments(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import task_controls
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    return {'comments': task_controls.list_comments(db, t.id)}

@app.post('/api/tasks/{task_id}/comments')
def post_task_comment(task_id: int, v: TaskCommentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import task_controls
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    db.info['write_source'] = f'api:POST /api/tasks/{task_id}/comments'
    try:
        row = task_controls.add_comment(db, t, user, v.body)
        db.commit()
        return {'comment': task_controls.comment_dict(row)}
    except ValueError as e:
        raise HTTPException(400, str(e))

def _task_evidence_root() -> Path:
    base = os.getenv('STUDIOOS_UPLOAD_DIR') or os.getenv('STUDIOOS_FILES_DIR') or str(Path(__file__).resolve().parent.parent / 'uploads')
    return Path(base) / 'task_evidence'


def _legacy_task_evidence_root() -> Path:
    """Where task files were kept before the files folder was set: next to the program. Read only; new files never go here."""
    return Path(__file__).resolve().parent.parent / 'uploads' / 'task_evidence'


def _evidence_media_type(path: Path) -> str | None:
    if path.suffix:
        return None
    head = path.read_bytes()[:12]
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'image/webp'
    if head.startswith(b'%PDF-'):
        return 'application/pdf'
    return 'application/octet-stream'

@app.post('/api/tasks/{task_id}/evidence-upload')
def upload_task_evidence(task_id: int, v: TaskEvidenceUploadIn, user: User = Depends(permit('admin', 'manager', 'architect', 'site_engineer', 'accounts')), db: Session = Depends(get_db)):
    import base64 as _b64
    import hashlib as _hashlib
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    raw_name = Path(v.filename or 'evidence').name
    ext = Path(raw_name).suffix.lower()
    allowed_ext = {'.png', '.jpg', '.jpeg', '.webp', '.pdf', '.dwg', '.dxf'}
    if ext not in allowed_ext:
        raise HTTPException(400, f'Unsupported file type. Allowed: {", ".join(sorted(allowed_ext))}')
    try:
        raw_b64 = v.base64.split(',', 1)[1] if ',' in v.base64 else v.base64
        content = _b64.b64decode(raw_b64, validate=True)
    except Exception:
        raise HTTPException(400, 'Invalid base64 file content')
    if not content or len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, 'File must be between 1 byte and 10 MB')
    stored_name = _hashlib.sha256(content).hexdigest()
    dest_dir = _task_evidence_root() / str(task_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / stored_name
    if not dest.exists():
        dest.write_bytes(content)
    url = f'/api/tasks/{task_id}/evidence/{stored_name}'
    return {'name': raw_name, 'stored_name': stored_name, 'url': url, 'size_bytes': len(content)}

@app.get('/api/tasks/{task_id}/evidence/{filename}')
def get_task_evidence(task_id: int, filename: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    if '/' in filename or '\\' in filename or '..' in filename:
        raise HTTPException(400, 'Invalid filename')
    path = _task_evidence_root() / str(task_id) / filename
    if not path.is_file():
        path = _legacy_task_evidence_root() / str(task_id) / filename   # M39: an older link keeps opening
    if not path.is_file():
        raise HTTPException(404, 'Evidence file not found')
    media_type = _evidence_media_type(path)
    return FileResponse(path, media_type=media_type)

@app.get('/api/tasks/{task_id}')
def get_task_detail(task_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if not task or task.deleted_at:
        raise HTTPException(404, 'Task not found')
    detail = task_panel.serialize_task_detail(db, user, task)
    if detail is None:
        raise HTTPException(404, 'Task not found')
    pending = _pending_task_review(db, task_id, user)
    from .tickets import waiting_task_moves
    return {**detail, 'review_waiting_for_registration': pending, 'waiting_status': waiting_task_moves(db).get(task_id, '')}

@app.post('/api/tasks')
def post_task(v:TaskIn,user:User=Depends(permit(*PERSONAL_TASK_ROLES)),db:Session=Depends(get_db)):
    try:
        is_personal = (v.task_type or '').strip().lower() == 'personal' or (v.project_id is None and (v.task_type or '').strip().lower() in ('', 'personal'))
        if is_personal:
            project_ref = None
        else:
            if user.role not in ('admin', 'manager', 'architect'):
                raise HTTPException(403, 'You can create personal tasks; ask a manager or architect to create project tasks.')
            if v.project_id is None:
                raise ValueError('Choose a project, or select Personal task for a non-project task.')
            require_project_access(db,user,v.project_id)
            if not resolve_project(db,v.project_id):raise ValueError('Project not found')
            project_ref = v.project_id
        assignee = (v.assignee or '').strip()
        if is_personal and not assignee:
            assignee = user.display_name or user.username
        data: dict = {
            'project': project_ref,
            'title': v.title,
            'assignee': assignee,
            'due_date': v.due_date,
            'task_type': 'personal' if is_personal else (v.task_type or 'general').strip().lower(),
            'review_requirement': v.review_requirement or 'none',
            'reviewer': v.reviewer or '',
            'client_reviewer': v.client_reviewer or '',
        }
        for key in ('room', 'trade', 'workflow_key', 'workflow_version'):
            if getattr(v, key) is not None and getattr(v, key) != '':
                data[key] = getattr(v, key)
        if v.visibility:
            data['visibility'] = v.visibility
        if v.stage_id is not None:
            data['stage_id'] = v.stage_id
        if v.collaborators:
            data['collaborators'] = v.collaborators
        if v.estimated_minutes is not None:
            data['estimated_minutes'] = v.estimated_minutes
        if v.status:
            data['status'] = v.status
        if v.subtasks:
            data['subtasks'] = v.subtasks
        if v.checklist:
            data['checklist'] = v.checklist
        if v.dependencies:
            data['dependencies'] = v.dependencies
        if v.attachments:
            data['attachments'] = v.attachments
        if v.links:
            data['links'] = v.links
        if v.tags:
            data['tags'] = v.tags
        if v.recurrence:
            data['recurrence'] = v.recurrence
        if v.reminders:
            data['reminders'] = v.reminders
        if v.type_fields:
            data['type_fields'] = v.type_fields
        if v.branch:
            data['branch'] = v.branch
        data.update(form_fields.details(v.model_dump(), form_fields.TASK_FIELDS))
        if v.custom:
            data['custom'] = v.custom
        drafted = _manual_draft(db, user, 'create_task', data, request_key=v.request_key)
        return _maybe_direct_save(db, user, 'create_task', drafted, direct_save=v.direct_save, note='Saved directly from Tasks screen')
    except HTTPException:
        raise
    except ValueError as e: raise HTTPException(400,str(e))

def _refuse_wiping_a_newer_change(db, user, task, seen, patch):
    """Two people had this task open. The second save says what the first one wrote, and replaces it only on a clear yes."""
    if not seen:
        return
    from .chat_ux import FIELD_LABELS
    current = task_panel.serialize_task_detail(db, user, task) or {}
    lines = []
    for key, was in seen.items():
        if key not in patch or key not in current or current[key] == was or current[key] == patch[key]:
            continue
        if not current[key] and not was:
            continue
        now_says = dict(task_panel.TASK_STATUSES).get(current[key], current[key]) if key == 'status' else current[key]
        shown = f': “{str(now_says)[:200]}”' if isinstance(now_says, (str, int)) and now_says not in ('', None) else ''
        lines.append(f'{FIELD_LABELS.get(key, key.replace("_", " ").capitalize())} was changed by someone else after you opened this task{shown}. '
                     'Sending yours replaces it.')
    if lines:
        token = send_checks.token_for('update_task', lines)
        if send_checks.asked.get() != token:
            raise send_checks.CheckFirst(lines, token)


@app.patch('/api/tasks/{task_id}')
def patch_task(task_id: int, v: TaskUpdateIn, user: User = Depends(permit('admin','manager','architect','site_engineer','accounts')), db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    if t.project_id is not None and user.role not in ('admin', 'manager', 'architect', 'site_engineer'):
        raise HTTPException(403, 'You do not have permission to edit this project task.')
    patch = v.model_dump(exclude_unset=True, exclude={'request_key', 'direct_save', 'seen'})
    if not patch:
        raise HTTPException(400, 'No changes provided')
    _refuse_wiping_a_newer_change(db, user, t, v.seen or {}, patch)
    data = {'id': t.id, 'project': t.project_id, 'title': t.title, **patch}
    try:
        drafted = _manual_draft(db, user, 'update_task', data, request_key=v.request_key)
        return _maybe_direct_save(db, user, 'update_task', drafted, direct_save=v.direct_save, note='Updated directly from Tasks screen')
    except ValueError as e:
        raise HTTPException(400, str(e))

def _review_label(task, evidence) -> str:
    """F8: the review request names the task and the files chosen for this round, not "Submitted from a form".
    Earlier rounds' files stay on the task and in its review history."""
    names = [a.get('name') for a in evidence['attachments'] if a.get('name')]
    names += [x['label'] for x in evidence['links'] if x.get('label') not in ('', None, 'Review evidence', x.get('url'))]
    return f'Review submitted for "{task.title}"' + (f' with {", ".join(names[:3])}' if names else '')


def _review_evidence(db, task, links, attachments):
    from . import task_controls
    controls = task_controls.get_controls(db)
    required = (controls.get('evidence_required_for_review', True)
                or (task.task_type or 'general') in (controls.get('evidence_required_types') or []))
    try:
        links = task_panel._clean_links(links)
        attachments = task_panel._clean_attachments(attachments)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if required and not (links or attachments):
        raise HTTPException(400, 'Choose evidence for this submission. Paste a link, upload a file, or select an existing file or link.')
    # Keep earlier versions on the task when a submission selects a different artifact.
    saved_links = list(task.links or [])
    saved_files = list(task.attachments or [])
    for link in links:
        if not any(item.get('url') == link['url'] for item in saved_links if isinstance(item, dict)):
            saved_links.append(link)
    for attachment in attachments:
        if attachment not in saved_files:
            saved_files.append(attachment)
    return saved_links, saved_files, {'links': links, 'attachments': attachments}


from .tickets import SUPERSEDED_REVIEW_NOTE, ticket_outcome  # noqa: E402  (F7: one shared status)
from .tickets import snapshot_for_edit as tickets_snapshot  # noqa: E402

def _close_replaced_task_submissions(db, task, user):
    """F6 (phone audit): a task sent for review again replaces its earlier submissions that are still open.

    The earlier request is closed as rejected with a plain note, so the owner approves only the newest one.
    Only open task submissions for this same task are touched; approved or saved changes are never changed.
    """
    open_items = db.scalars(select(ApprovalTicketItem).where(
        ApprovalTicketItem.item_type == 'update_task',
        ApprovalTicketItem.status.in_(('pending', 'returned')),
    )).all()
    touched = []
    for item in open_items:
        data = item.after_data or {}
        history = data.get('review_history') or []
        if data.get('id') != task.id or not history or history[-1].get('action') != 'submitted':
            continue
        ticket = db.get(ApprovalTicket, item.ticket_id)
        if ticket is None or ticket.status in ('committed', 'reversed'):
            continue
        item.status = 'rejected'
        item.decided_by = user.id
        item.decided_at = now()
        item.review_note = SUPERSEDED_REVIEW_NOTE
        add_audit(db, 'replace_ticket_item', 'ticket_item', item.id,
                  f'Ticket #{ticket.id}: replaced by a newer submission of the same task', actor=user.username)
        touched.append(ticket)
    for ticket in {t.id: t for t in touched}.values():
        still_open = db.scalar(select(ApprovalTicketItem.id).where(
            ApprovalTicketItem.ticket_id == ticket.id,
            ApprovalTicketItem.status.in_(('pending', 'returned')),
        ).limit(1))
        if still_open is None:
            ticket.status = 'rejected'

def _pending_task_review(db, task_id, user):
    from .tickets import visible_ticket_query
    visible = visible_ticket_query(user).with_only_columns(ApprovalTicket.id)
    pending = db.scalars(select(ApprovalTicketItem).where(
        ApprovalTicketItem.ticket_id.in_(visible),
        ApprovalTicketItem.item_type == 'update_task',
        ApprovalTicketItem.status == 'pending',
        ApprovalTicketItem.after_data['id'].as_integer() == task_id,
    ))
    for item in pending:
        history = item.after_data.get('review_history') or []
        if history and history[-1].get('action') == 'submitted':
            return True
    return False


@app.post('/api/tasks/{task_id}/submit-review')
def submit_task_review(task_id: int, v: TaskReviewSubmitIn, user: User = Depends(permit('admin','manager','architect','site_engineer','accounts')), db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    links, attachments, evidence = _review_evidence(db, t, v.links, v.attachments)
    req = t.review_requirement or 'none'
    next_stage = 'client_pending' if req == 'client' else ('internal_pending' if req in ('internal', 'internal_and_client') else 'internal_pending')
    history = list(t.review_history or []) + [{
        'action': 'submitted', 'evidence': evidence,
        'stage': next_stage,
        'actor_id': user.id,
        'actor': user.display_name or user.username,
        'note': (v.note or '').strip()[:300],
        'at': now().isoformat(),
    }]
    data = {
        'id': t.id, 'project': t.project_id, 'title': t.title,
        'status': 'in_review', 'review_stage': next_stage, 'review_history': history,
        'links': links, 'attachments': attachments,
    }
    _close_replaced_task_submissions(db, t, user)
    label = _review_label(t, evidence)
    try:
        return _manual_draft(db, user, 'update_task', data, evidence=label)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))

@app.post('/api/tasks/{task_id}/review-decision')
def decide_task_review(task_id: int, v: TaskReviewDecisionIn, user: User = Depends(permit('admin','manager','architect')), db: Session = Depends(get_db)):
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    if t.status != 'in_review':
        # Only work that was sent for review can be approved or sent back; an open task is closed with "Mark complete".
        raise HTTPException(400, 'This task is not waiting for review, so there is nothing to approve or send back.')
    req = t.review_requirement or 'none'
    cur_stage = t.review_stage or ''
    if v.decision == 'request_changes':
        next_stage, next_status = 'changes_requested', 'in_progress'
    else:
        if req == 'internal_and_client':
            if v.stage == 'client' and cur_stage != 'client_pending':
                raise HTTPException(400, 'Internal review must be approved before client approval.')
            if cur_stage in ('', 'internal_pending'):
                next_stage, next_status = 'client_pending', 'in_review'
            else:
                next_stage, next_status = 'approved', 'done'
        else:
            next_stage, next_status = 'approved', 'done'
    history = list(t.review_history or []) + [{
        'action': v.decision,
        'stage': v.stage or cur_stage or next_stage,
        'actor': user.display_name or user.username,
        'note': (v.note or '').strip()[:300],
        'at': now().isoformat(),
    }]
    data = {
        'id': t.id, 'project': t.project_id, 'title': t.title,
        'status': next_status, 'review_stage': next_stage, 'review_history': history,
        'progress': 100 if next_status == 'done' else t.progress,
    }
    try:
        drafted = _manual_draft(db, user, 'update_task', data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # F6: a reviewer's decision (approve or request changes) is the approval. If this person may approve the request,
    # it is saved now instead of waiting for a second approval.
    item = db.get(ApprovalTicketItem, drafted.get('item_id')) if drafted.get('item_id') else None
    if v.decision in ('approve', 'request_changes') and item and can_review(db, user.role, 'update_task', item, user_id=user.id):
        default_note = 'Review approved' if v.decision == 'approve' else 'Changes requested'
        try:
            _approve_and_save(drafted['ticket_id'], ApproveSaveIn(note=(v.note or default_note).strip()[:300]), user, db)
            return {**drafted, 'applied': True}
        except HTTPException:
            return {**drafted, 'applied': False}
    return {**drafted, 'applied': False}

@app.patch('/api/tasks/{task_id}/complete')
def complete_task(task_id:int,user:User=Depends(permit('admin','manager','architect','site_engineer','accounts')),db:Session=Depends(get_db)):
    t=db.get(Task,task_id)
    if not t or t.deleted_at or not can_access_task(db,user,t): raise HTTPException(404,'Task not found')
    from .tickets import waiting_task_completions
    same=waiting_task_completions(db).get(t.id)
    if same:return {'ticket_id':same[0],'item_id':same[1],'state':'pending','changed':False,'repeat':True}   # already asked: same waiting ticket
    try: return _manual_draft(db,user,'update_task',{'id':t.id,'project':t.project_id,'title':t.title,'assignee':t.assignee,'due_date':t.due_date,'status':'done','progress':100})
    except ValueError as e: raise HTTPException(400,str(e))   # v0.17: an open earlier task it depends on is a plain refusal, not a server error


@app.post('/api/tasks/{task_id}/transition')
def transition_task(task_id: int, v: TaskTransitionIn, user: User = Depends(permit('admin', 'manager', 'architect', 'site_engineer', 'accounts')), db: Session = Depends(get_db)):
    """Move a task cleanly across Open -> In progress -> In review -> Done (or Blocked) via an approval ticket."""
    t = db.get(Task, task_id)
    if not t or t.deleted_at or not can_access_task(db, user, t):
        raise HTTPException(404, 'Task not found')
    own = str(t.assignee or '').strip().lower() in person_keys(user)
    if t.project_id is not None and user.role not in ('admin', 'manager', 'architect', 'site_engineer') and not own:
        raise HTTPException(403, 'Only the person this task is given to can change it from this role.')
    target = v.status
    if target not in ('in_review', t.status):
        from .tickets import waiting_task_status
        same = waiting_task_status(db, t.id, target)
        if same is not None and not can_review(db, user.role, 'update_task', same, user_id=user.id):
            return {'ticket_id': same.ticket_id, 'status': target, 'applied': False, 'repeat': True}
    from .tickets import take_back_task_moves
    take_back_task_moves(db, t.id, user)
    # Moving a task back to Open keeps the progress already made, unless it is a finished task being reopened.
    reopened = t.status in CLOSED_TASK_STATUSES
    progress_map = {'open': 0 if reopened else (t.progress or 0), 'in_progress': max(0 if reopened else (t.progress or 0), 25),
                    'in_review': max(t.progress or 0, 85), 'blocked': t.progress or 0, 'done': 100}
    data = {'id': t.id, 'project': t.project_id, 'title': t.title, 'status': target, 'progress': progress_map[target]}
    if target == 'in_review':
        selected_links = list(v.links or [])
        if v.evidence_url and v.evidence_url.strip():
            selected_links.append({'label': 'Review evidence', 'url': v.evidence_url.strip()})
        links, attachments, evidence = _review_evidence(db, t, selected_links, v.attachments)
        req = t.review_requirement or 'none'
        next_stage = 'client_pending' if req == 'client' else 'internal_pending'
        history = list(t.review_history or []) + [{
            'action': 'submitted', 'evidence': evidence, 'stage': next_stage,
            'actor_id': user.id,
            'actor': user.display_name or user.username,
            'note': (v.note or '').strip()[:300], 'at': now().isoformat(),
        }]
        data.update({'review_stage': next_stage, 'review_history': history, 'links': links, 'attachments': attachments})
    try:
        if target == 'in_review':
            drafted = _manual_draft(db, user, 'update_task', data, evidence=_review_label(t, evidence))
        else:
            drafted = _manual_draft(db, user, 'update_task', data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if target == 'blocked' and (v.note or '').strip() and not drafted.get('repeat'):
        from . import task_controls
        task_controls.add_comment(db, t, user, 'Blocked: ' + v.note.strip()[:300])     # what is stopping it, where everybody on the task reads it
        db.commit()
    ticket_id = drafted.get('ticket_id')
    item_id = drafted.get('item_id')
    item = db.get(ApprovalTicketItem, item_id) if item_id else None
    if item and can_review(db, user.role, 'update_task', item, user_id=user.id):
        try:
            _approve_and_save(ticket_id, ApproveSaveIn(note=(v.note or f'Moved task to {target}').strip()[:300]), user, db)
            return {'ticket_id': ticket_id, 'status': target, 'applied': True}
        except HTTPException:
            return {'ticket_id': ticket_id, 'status': target, 'applied': False}
    return {'ticket_id': ticket_id, 'status': target, 'applied': False}

@app.get('/api/site-expenses/options')
def site_expense_options(project_id:int|None=None,user:User=Depends(permit('admin','manager','site_engineer')),db:Session=Depends(get_db)):
    from .site_expense import options

    try:
        return options(db, user, project_id)
    except ValueError as ex:
        raise HTTPException(422, str(ex)) from ex


@app.post('/api/site-expenses')
def post_site_expense(v:SiteExpenseIn,user:User=Depends(permit('admin','manager','site_engineer')),db:Session=Depends(get_db)):
    """v0.25: a small expense drafted from site, on a project the person is assigned to. It only opens an approval
    ticket for someone else to approve; it gives no access to money screens. Larger amounts go through accounts."""
    from .site_expense import SITE_DRAFT_EVIDENCE

    key = v.request_key or uuid.uuid4().hex
    try:
        data = _site_expense_details(db, user, v, key)
        again = _first_ticket_for(db, _form_session_id(user, 'finance_expense', key))
        if again:
            return _site_expense_retry(db, again, data, v.expense_date, v.cost_account_id)
        result = _manual_draft(db, user, 'finance_expense', _site_expense_posting(db, user, data, v.cost_account_id),
                               evidence=SITE_DRAFT_EVIDENCE, request_key=key)
        if result.get('repeat'):
            return _site_expense_retry(db, result, data, v.expense_date, v.cost_account_id)
        return result
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


def _site_expense_details(db, user, v, key):
    from .chart_of_accounts import local_today
    from .site_expense import project_for
    from .ticket_intelligence import SPLIT_LIMIT_PAISE

    project = project_for(db, user, v.project_id)
    amount = parse_amount(v.amount)
    if amount > SPLIT_LIMIT_PAISE:
        raise ValueError(f'Site expenses are for small amounts, up to ₹{SPLIT_LIMIT_PAISE/100:,.0f} each. Ask accounts to enter larger ones.')
    if financial_review(db, project.id, amount, 'expense')['decision'] == 'blocked':
        raise ValueError('Financial validation failed')
    if project.company_id is None:
        if user.role != 'admin':
            raise ValueError('The owner needs to set up the company in Books before site expenses can be sent. Ask them, then try again.')
        raise ValueError('Set up the company in Books first.')
    if v.vendor.strip() and not (v.vendor_id or v.suggested_vendor_name or v.no_vendor):
        raise ValueError('Open Site expense again and choose a supplier or suggest a name.')
    data = {'site_expense': True, 'project_id': project.id, 'amount_paise': amount, 'note': v.title,
            'vendor_id': v.vendor_id, 'no_vendor': v.no_vendor, 'receipt_id': v.receipt_id,
            'personal_payment': v.personal_payment,
            'date': v.expense_date or local_today().isoformat(), 'request_key': key}
    if v.suggested_vendor_name is not None:
        data['suggested_vendor_name'] = v.suggested_vendor_name.strip()
    for name in ('no_vendor_name', 'category_id', 'receipt_intake_id'):
        if (value := getattr(v, name)) is not None:
            data[name] = value
    return data


def _site_expense_posting(db, user, data, kind_id=None):
    from .site_expense import account_for_kind, expense_account_for_category, site_accounts, site_claim_account

    project_id = data['project_id']
    if data['personal_payment']:
        source, debit_id = None, site_claim_account(db, user, project_id)
    else:
        source, debit_id = site_accounts(db, user, project_id)
    debit_id = (expense_account_for_category(db, debit_id, data['category_id']) if data.get('category_id') is not None
                else account_for_kind(db, debit_id, kind_id))
    return {**data, 'paid_through_id': source.id if source else None, 'expense_account_id': debit_id}


def _site_expense_retry(db, result, submitted_values, supplied_date, kind_id=None):
    item = db.get(ApprovalTicketItem, result['item_id'])
    original = db.get(ChatMessage, item.source_message_id) if item else None
    try:
        original_values = json.loads(original.content.rsplit('\n', 1)[-1]) if original else None
    except (ValueError, TypeError):
        original_values = None
    if isinstance(original_values, dict):
        original_values.pop('paid_through_id', None)
        account_id = original_values.pop('expense_account_id', None)
        if kind_id is not None and account_id != kind_id:
            original_values = None
        if original_values and supplied_date is None:
            submitted_values = {**submitted_values, 'date': original_values.get('date')}
    if original_values != submitted_values:
        raise HTTPException(409, 'This request was already used for a different expense. Open a new form.')
    return result

from .money_routes import costs_router, ReversalIn
app.include_router(costs_router)

def site_report_extras(db,ids):
    """Who wrote each report, and its photos. The writer is on the report's own details, or on the request it came from."""
    from .sitework_models import SitePhoto, SiteReportDetail
    ids=ids or [-1]
    names={u.id:u.display_name or u.username for u in db.scalars(select(User))}
    writers={r:names.get(u,'') for r,u in db.execute(select(TicketRecordLink.entity_id,ApprovalTicket.submitter_id).join(
        ApprovalTicket,ApprovalTicket.id==TicketRecordLink.ticket_id).where(TicketRecordLink.entity_type=='site_report',TicketRecordLink.entity_id.in_(ids)))}
    writers.update({r:names.get(u,'') for r,u in db.execute(select(SiteReportDetail.report_id,SiteReportDetail.created_by).where(SiteReportDetail.report_id.in_(ids)))})
    photos={}
    for p in db.scalars(select(SitePhoto).where(SitePhoto.owner_kind=='report',SitePhoto.owner_id.in_(ids)).order_by(SitePhoto.id)):
        photos.setdefault(p.owner_id,[]).append(f'/api/site/photos/{p.id}/file')
    return writers,photos


@app.get('/api/site-reports')
def get_site_reports(include:int|None=None,user:User=Depends(current_user),db:Session=Depends(get_db)):
    names={p.id:p.name for p in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()}
    allowed=visible_project_ids(db,user)
    stmt=select(SiteReport).where(SiteReport.deleted_at.is_(None),SiteReport.project_id.in_(list(names) or [-1]))   # a deleted project's reports go with it
    if allowed is not None: stmt=stmt.where(SiteReport.project_id.in_(allowed or {-1}))
    rows=list(db.scalars(stmt.order_by(SiteReport.id.desc()).limit(50)).all())
    if include is not None and all(x.id!=include for x in rows):
        # Search "Quick look" can open an older report than the 50 shown; the same access filter applies to it.
        older=db.scalar(stmt.where(SiteReport.id==include))
        if older is not None: rows.append(older)
    writers,photos=site_report_extras(db,[x.id for x in rows])
    return [{"id":x.id,"project":names.get(x.project_id,''),"project_id":x.project_id,"report_date":x.report_date or '',"note":x.note,"created_at":x.created_at.isoformat(),
             "by":writers.get(x.id,''),"photos":photos.get(x.id,[])} for x in rows]

@app.post('/api/site-reports')
def post_site_report(v:SiteIn,user:User=Depends(permit('admin','manager','site_engineer')),db:Session=Depends(get_db)):
    if not resolve_project(db,v.project_id): raise HTTPException(400,'Project not found')
    require_project_access(db,user,v.project_id)
    data={'project':v.project_id,'note':v.note}
    if v.date: data['date']=v.date.strip()
    try: drafted = _manual_draft(db,user,'site_update',data,request_key=v.request_key)
    except ValueError as e: raise HTTPException(422,str(e))   # a plain message, never a server error, for a bad date or a blank note
    return _maybe_direct_save(db, user, 'site_update', drafted, direct_save=v.direct_save, note='Saved directly from Site reports screen')

def _portfolio_snapshot(db):
    from .operating_totals import portfolio_totals,amounts
    by_project,total=portfolio_totals(db)
    empty=amounts(0,0)
    out=[]
    for p in db.scalars(select(Project).where(Project.deleted_at.is_(None)).order_by(Project.name)).all():
        a=by_project.get(p.id,empty)
        pos = project_budget.budget_position(p, a['known_costs_paise'])
        if pos['approved_budget_paise'] is None:
            out.append({
                **project_dict(p), **a,
                'remaining': None, 'remaining_paise': None,
                'over_budget': False, 'utilisation_pct': None,
            })
        else:
            out.append({
                **project_dict(p), **a,
                'remaining': money(pos['remaining_paise']), 'remaining_paise': pos['remaining_paise'],
                'over_budget': pos['over_budget'], 'utilisation_pct': pos['utilisation_pct'],
            })
    return out,total

def budget_rows(db):
    return _portfolio_snapshot(db)[0]

@app.get('/api/budgets')
def budgets(user:User=Depends(permit(*FINANCE_READ)),db:Session=Depends(get_db)):
    return budget_rows(db)

@app.get('/api/reimbursements/mine')
def my_reimbursements(include_history: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .staff_reimbursements import amount_owed, my_claims_history, open_claims

    out = {'claims': open_claims(db, user_id=user.id), 'owed_paise': amount_owed(db, user.id)}
    if include_history:
        out.update(my_claims_history(db, user_id=user.id))
    return out


class PettyCashTopupIn(BaseModel):
    model_config = {'extra': 'forbid'}
    account_id: int = Field(strict=True, gt=0)
    amount_paise: int = Field(strict=True, gt=0)
    request_key: str = Field(min_length=12, max_length=100)


@app.get('/api/petty-cash/mine')
def my_petty_cash(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .petty_cash import my_accounts

    return {'accounts': my_accounts(db, user)}


@app.post('/api/petty-cash/proposals')
def propose_petty_cash_topup(v: PettyCashTopupIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .petty_cash import TOPUP

    data = v.model_dump()
    try:
        result = _manual_draft(db, user, TOPUP, data, request_key=v.request_key,
                               evidence='Staff requests a petty cash top-up. Approve after handing over cash.')
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if result.get('repeat'):
        item = db.get(ApprovalTicketItem, result['item_id'])
        message = db.get(ChatMessage, item.source_message_id) if item else None
        if message is None or message.content.rsplit('\n', 1)[-1] != json.dumps(data, ensure_ascii=False, sort_keys=True):
            raise HTTPException(409, 'This request was already used for a different top-up.')
    return result

# Sign-ins and the integrity lines behind each approval. They stay in the log, but they are not what people look for.
SIGN_IN_ACTIONS=('login','logout','passkey_added','recovery_code_used','change_password','reset_password','forgot_password_reset','portal_sign_in')
BOOKKEEPING_ACTIONS=('ticket_content_fingerprint','commit_ticket','approve_ticket_item')
ACTIVITY_PAGE=80

def _own_or_open(user):
    """Who signed in, and changes to people and their accounts, are for the owner and managers. Everybody else who reads the log
    sees their own, and everything about work and money."""
    from .roles import APPROVER_ROLES
    if user is None or user.role in APPROVER_ROLES:return []
    private=or_(Audit.action.in_(SIGN_IN_ACTIONS),Audit.entity_type.in_(('user','invitation')),Audit.entity_type.like('person%'),
                Audit.entity_type.like('leave%'),Audit.action.like('person%'),Audit.description.like('%: person\\_%',escape='\\'))
    return [or_(~private,Audit.actor==user.username)]

def _activity_query(kind='all',actor=None,q=None,day_from=None,day_to=None,user=None):
    """The audit log, newest first, narrowed to what was asked for. Reading only: the log itself never changes."""
    query=select(Audit).where(*_own_or_open(user)).order_by(Audit.id.desc())
    if kind=='sign_in':query=query.where(Audit.action.in_(SIGN_IN_ACTIONS))
    elif kind=='changes':query=query.where(Audit.action.not_in(SIGN_IN_ACTIONS+BOOKKEEPING_ACTIONS))
    elif kind=='money':query=query.where(Audit.action.not_in(SIGN_IN_ACTIONS+BOOKKEEPING_ACTIONS),or_(
        Audit.action.like('finance%'),Audit.action.like('sales%'),Audit.entity_type.in_(('cost','payment')),
        Audit.description.like('%: finance%'),Audit.description.like('%: sales%'),Audit.action=='owner_self_approval'))
    if actor:query=query.where(Audit.actor==actor)
    words=(q or '').strip().replace('%','').replace('_','\\_')
    if words:query=query.where(or_(Audit.description.ilike(f'%{words}%',escape='\\'),Audit.actor.ilike(f'%{words}%',escape='\\')))
    if day_from:query=query.where(Audit.created_at>=_studio_day_start(day_from))
    if day_to:query=query.where(Audit.created_at<_studio_day_start(day_to)+timedelta(days=1))
    return query

def _studio_day_start(day):
    """Midnight at the studio on that day, as the UTC time the log keeps."""
    from .time_rules import studio_zone
    try:return datetime.strptime(day,'%Y-%m-%d').replace(tzinfo=studio_zone()).astimezone(timezone.utc)
    except ValueError:raise HTTPException(422,'Choose a real date.') from None

def audit_rows(db,query=None,limit=ACTIVITY_PAGE):
    query=query if query is not None else _activity_query()
    rows=db.scalars(query.limit(limit)).all();said=_said_of_items(db,rows)
    names,inside=sender_names(db,rows),everybody(db)
    return [{'id':x.id,'action':x.action,'entity_type':x.entity_type,'entity_id':x.entity_id,'description':x.description,'plain':_plain_audit(x,said,inside),'actor':x.actor,'who':names.get(x.actor) or x.actor,'created_at':x.created_at.isoformat()} for x in rows]

@app.get('/api/activity')
def activity(kind:Literal['all','changes','money','sign_in']='all',actor:str|None=Query(None,max_length=100),q:str|None=Query(None,max_length=80),
             day_from:str|None=Query(None,max_length=10),day_to:str|None=Query(None,max_length=10),limit:int=Query(ACTIVITY_PAGE,ge=1,le=500),
             user:User=Depends(permit(*FINANCE_READ)),db:Session=Depends(get_db)):
    return audit_rows(db,_activity_query(kind,actor,q,day_from,day_to,user),limit)

@app.get('/api/activity/people')
def activity_people(user:User=Depends(permit(*FINANCE_READ)),db:Session=Depends(get_db)):
    """Who appears in the log, for its Person filter: the sign-in name the log keeps, and the person's own name to show."""
    from types import SimpleNamespace
    names={**everybody(db),**sender_names(db,[SimpleNamespace(actor=x) for x in db.scalars(select(Audit.actor).distinct()) if x])}
    return sorted(({'actor':x,'name':names.get(x,x)} for x in db.scalars(select(Audit.actor).distinct()) if x),key=lambda p:p['name'].casefold())

def _change_stamp(db):
    """The stamp of the newest saved thing of every kind. One question to the database, because every open screen asks for it."""
    import hashlib
    from .db import Audit, NotificationEvent, TaskComment
    from .projectchat import ProjectChatMessage
    newest = db.execute(select(*(select(func.max(column)).scalar_subquery() for column in (
        Audit.id, ApprovalTicketItem.id, ApprovalTicket.id, TicketRecordEvent.id, TaskComment.id, SiteReport.id,
        NotificationEvent.id, ProjectChatMessage.id, ApprovalTicketItem.decided_at)))).one()
    return hashlib.sha256(repr((list(newest[:-1]), str(newest[-1]))).encode()).hexdigest()[:16]


@app.get('/api/changes')
def changes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """One short stamp that changes whenever something is saved, sent, decided or posted. Open screens ask for it often
    and read their data again only when it has changed, so nobody works from old information. It says nothing else."""
    return {'stamp': _change_stamp(db)}


@app.get('/api/summary')
def summary(user:User=Depends(current_user),db:Session=Depends(get_db)):
    allowed=visible_project_ids(db,user)
    projects=[p for p in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all() if allowed is None or p.id in allowed]
    tasks=[t for t in db.scalars(select(Task).where(Task.deleted_at.is_(None))).all() if task_visible(user, allowed, t)]
    b,a=_portfolio_snapshot(db) if user.role in FINANCE_READ else ([],{"actual":0,"commitments":0,"known_costs":0,"actual_paise":0,"commitments_paise":0,"known_costs_paise":0,"basis":"hidden"})
    return {"projects":sum(not project_budget.is_closed_stage(p.stage) for p in projects),"total_projects":len(projects),"open_tasks":sum(t.status not in CLOSED_TASK_STATUSES for t in tasks),"budget_alerts":sum(x['over_budget'] for x in b),"total_budget":money(sum(project_budget.effective_budget_paise(x) or 0 for x in projects)) if user.role in FINANCE_READ else 0,"total_budget_paise":sum(project_budget.effective_budget_paise(x) or 0 for x in projects) if user.role in FINANCE_READ else 0,"costs":a,"recent_activity":audit_rows(db)[:7] if user.role in FINANCE_READ else [],"project_budgets":b}

# Moved to documents_routes.py: the document list, file download and NAS index. Included here, at the
# position of its first route, so the route registration order is unchanged.
from .documents_routes import router as documents_router
app.include_router(documents_router)


from .money_routes import approvals_router   # money routes moved out of main.py (split step 4)
app.include_router(approvals_router)

PROVIDER_KEYS={"demo":None,**ENV_KEY_NAMES}   # the one provider list lives in providers.PROVIDERS

@app.get('/api/settings')
def get_settings(db:Session=Depends(get_db)):
    from .providers import chosen_provider, provider_status
    current=chosen_provider(db)
    from .data_safety import environment
    from . import agent_chat
    return {"environment":environment(),"provider":current,"providers":[provider_status(k,db=db) for k in PROVIDER_KEYS],"nas_configured":bool(os.getenv('STUDIOOS_NAS_ROOT')),"demo_mode":current=='demo',"agent_first":agent_chat.agent_first(current),"sample_data":os.getenv("STUDIOOS_DEMO_DATA", "false").lower()=="true","note":"Connect an AI provider below and test the connection in one click. Keys stay on the server."}

@app.post('/api/settings/provider')
def choose_provider(v:ProviderIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .providers import provider_status
    if v.provider not in PROVIDER_KEYS: raise HTTPException(400,'Unknown AI provider')
    st=provider_status(v.provider,db=db)
    if not st['configured']:
        key=PROVIDER_KEYS[v.provider]
        raise HTTPException(409,f'{key} must be configured in Settings or on the server')
    s=db.get(Config,'provider')
    if s: s.value=v.provider
    else: db.add(Config(key='provider',value=v.provider))
    add_audit(db,'update','setting',0,f'Changed AI provider to {v.provider}',actor=user.username)
    db.commit()
    return {"provider":v.provider,"message":"Provider preference updated. Existing business data was not modified."}

@app.post('/api/settings/provider/config')
def configure_provider(v:ProviderConfigIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .providers import save_provider_config
    if v.provider not in PROVIDER_KEYS or v.provider=='demo':
        raise HTTPException(400,'Choose OpenAI, Claude or Gemini.')
    try:
        st=save_provider_config(db,v.provider,v.api_key,v.model)
    except ValueError as err:
        raise HTTPException(422,str(err))
    if v.activate and st['configured']:
        s=db.get(Config,'provider')
        if s: s.value=v.provider
        else: db.add(Config(key='provider',value=v.provider))
    add_audit(db,'update','setting',0,f'Updated AI connection settings for {v.provider} (model {st["model"]})',actor=user.username)
    db.commit()
    return {"provider":st,"activated":bool(v.activate and st['configured']),"message":"API settings saved on the server."}

@app.delete('/api/settings/provider/config/{provider}')
def disconnect_provider(provider:str,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .providers import clear_provider_config
    if provider not in PROVIDER_KEYS or provider=='demo':
        raise HTTPException(400,'Choose OpenAI, Claude or Gemini.')
    st=clear_provider_config(db,provider)
    cur=db.get(Config,'provider')
    if cur and cur.value==provider and not st['configured']:
        cur.value='demo'
    add_audit(db,'update','setting',0,f'Removed saved API key for {provider}',actor=user.username)
    db.commit()
    return {"provider":st,"message":"Saved API key removed."}

@app.post('/api/settings/provider/test')
def test_provider(v:ProviderIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .providers import test_provider_connection
    if v.provider not in PROVIDER_KEYS:
        raise HTTPException(400,'Unknown AI provider')
    return test_provider_connection(v.provider,db=db)


def _project_question(data, question):
    """When a name was given but no such project exists, say so and how to create it first."""
    name = data.get('project')
    if not isinstance(name, str) or not name.strip():
        return question
    name = ' '.join(name.split())[:200]
    return (f'I cannot find a project called {name}. If it is new, create it first '
            f'(say "create a project called {name}"), or tell me an existing project.')


def ask_missing(intent,data,db):
    if intent=='create_project':
        if not str(data.get('name') or '').strip(): return ('name','What should the project be called?')
    elif intent in ('create_vendor','create_client'):
        if not str(data.get('name') or '').strip():
            return ('name','What is the supplier\'s name? You can add their trade and phone number too.'
                    if intent=='create_vendor' else 'What is the client\'s name? You can add their phone number too.')
    elif intent=='create_task':
        if not task_panel.is_personal_task_data(data) and not resolve_project(db,data.get('project')):
            return ('project',_project_question(data,'Which existing project is this task for?'))
        if not data.get('title'): return ('title','What is the task?')
    elif intent=='record_cost':
        if not resolve_project(db,data.get('project')): return ('project',_project_question(data,'Which existing project is this for?'))
        if not data.get('title'): return ('title','What was purchased or expensed?')
        if not isinstance(data.get('amount_paise'),int) or data['amount_paise']<=0: return ('amount_paise','What is the total amount in rupees?')
        if data.get('kind') not in ('expense','commitment'): return ('kind','Is this an expense already incurred or a purchase order/commitment?')
        if data.get('kind') == 'commitment' and not data.get('vendor'): return ('vendor','Who is the supplier?')
    elif intent=='record_payment':
        if not data.get('cost_id'): return ('cost_id','Which existing bill, expense or purchase ID is this payment against?')
        if not db.get(Cost,int(data['cost_id'])): return ('cost_id','That cost ID was not found. Which valid cost ID should I use?')
        if not isinstance(data.get('amount_paise'),int) or data['amount_paise']<=0: return ('amount_paise','How much was paid, in rupees?')
    elif intent=='site_update':
        if not resolve_project(db,data.get('project')): return ('project',_project_question(data,'Which project is this site update for?'))
        if not data.get('note'): return ('note','What happened on site?')
    elif intent=='suggest_schema':
        if not data.get('idea'): return ('idea','What information field or workflow would you like to track?')
    return None


def incorporate_reply(data,missing,message,db,user=None):
    # Apply several fields from one reply when possible, reducing repetitive questions.
    new=dict(data)
    known=filter_projects(project_data(db),visible_project_ids(db,user)) if user is not None else project_data(db)
    name=project_match(message,known)
    if missing=='project' and name: new['project']=name
    if missing=='name': new['name']=message.strip()
    if missing=='title': new['title']=message.strip()
    if missing=='note': new['note']=message.strip()
    if missing=='idea': new['idea']=message.strip()
    if missing=='kind':
        if any(s in message.casefold() for s in ('purchase','order','commitment')): new['kind']='commitment'
        if any(s in message.casefold() for s in ('expense','incurred')): new['kind']='expense'
    if missing=='cost_id':
        x=re.search(r'\d+',message)
        if x: new['cost_id']=int(x.group())
    if missing=='vendor': new['vendor']=vendor_match(message) or message.strip()
    amount=detect_money(message)
    if amount is None and missing=='amount_paise': amount=parse_money(message)
    if amount is not None and (missing=='amount_paise' or new.get('amount_paise') is None):
        new['amount_paise']=amount
    # "₹9,500 from ABC Traders" answers amount and vendor together.
    if missing=='amount_paise':
        vm=vendor_match(message)
        if vm: new['vendor']=vm
    return new


# v0.6.2: removed proposal_text() and execute_action(), the unused pre-ticket
# direct-write path. All AI-origin writes go through tickets.apply_item().


def internal_summary(db):
    projects=db.scalars(select(Project).where(Project.deleted_at.is_(None))).all();tasks=db.scalars(select(Task).where(Task.deleted_at.is_(None))).all();b=budget_rows(db)
    return {'projects':len(projects),'open_tasks':sum(t.status not in CLOSED_TASK_STATUSES for t in tasks),
            'budget_alerts':sum(x['over_budget'] for x in b),
            'total_budget':money(sum(project_budget.effective_budget_paise(x) or 0 for x in projects)),
            'costs':cost_totals(db)}

from .roles import INTENT_RULES


def plain_refusal(error) -> str:
    """A role refusal said in chat, instead of failing the message."""
    detail = str(getattr(error, 'detail', error) or '').strip().rstrip('.')
    if detail == 'Financial access required':
        return 'Your role does not include money entries. Ask the Admin or accounts.'
    return f'Your role does not include this change ({detail}). Ask the Admin.' if detail else 'Your role does not include that. Ask the Admin.'


def ask_after_draft_problem(error) -> str:
    """When a chat draft cannot be built yet, ask for what is needed instead of failing the message."""
    text = str(error).strip()
    if text == BOOKS_ENTRY_MESSAGE:
        return ASK_MONEY_KIND
    if text in ('AI returned unsupported fields for this item', 'Unsupported ticket item type') or not text:
        return ('I could not turn that into a draft yet. What should it contain? Send the details in one message, '
                'for example the name, amount, project and date. Nothing was saved.')
    return f'{text.rstrip(".?")}. Could you send the corrected or missing details? Nothing was saved.'


def authorize_intent(user,intent,data=None):
    if intent == 'create_task' and user.role in PERSONAL_TASK_ROLES and task_panel.is_personal_task_data(data or {}):
        return      # their own task, as on the Tasks screen
    if intent == form_fields.RULE_TYPE and user.role != 'admin':
        raise HTTPException(403, 'Only the owner can change form rules.')
    financial={'record_cost','update_cost','record_payment','legacy_money_action','query_budget','query_summary','query_activity'}
    if intent in financial and user.role not in FINANCE_READ:raise HTTPException(403,'Financial access required')
    if intent in FINANCE_TYPES and user.role not in FINANCE_WRITE:raise HTTPException(403,'Financial access required')
    rule = INTENT_RULES.get(intent)           # one table says who may propose each change (studioos/roles.py)
    if rule and user.role not in rule[0]:
        raise HTTPException(403, rule[1])

# Read-only questions are not proposals, so they have no entry in ALLOWED_FIELDS; without this list their
# filters (which project, whose tasks, tasks with approvals) were dropped before the question was answered.
QUERY_FIELDS={'query_tasks':{'project','assignee','with_approvals','mine','overdue','due_within','count_by_person'}}

def sanitize_ai_data(intent,data):
    """Whitelist by proposal type. Preserve incomplete values for preview but never commit invalid data."""
    if not isinstance(data,dict):return {}
    allowed=ALLOWED_FIELDS.get(intent) or QUERY_FIELDS.get(intent,set())
    result={k:v for k,v in data.items() if k in allowed}
    for flag in ('with_approvals','mine','overdue'):
        if flag in result and intent=='query_tasks':result[flag]=result[flag] is True
    if 'due_within' in result and (type(result['due_within']) is not int or not 0<=result['due_within']<=99):result.pop('due_within')
    if 'count_by_person' in result and result['count_by_person'] not in ('open','overdue'):result.pop('count_by_person')
    for key,v in result.items():
        if isinstance(v,str):result[key]=v.strip()[:5000]
        if key in ('amount_paise','id','cost_id','progress') and (type(v) is not int or v<0):result[key]=None
    return result

def proposal_project_ids(db,kind,data):
    """Every existing project a proposal touches, by name or through a linked record."""
    ids=set()
    if type((data or {}).get('project_id')) is int:ids.add(data['project_id'])   # v0.9.14: finance items name projects by id
    ref=(data or {}).get('project')
    if ref:
        p=resolve_project(db,ref)
        if p:ids.add(p.id)
    rid=(data or {}).get('id')
    if type(rid) is int:
        if kind=='update_project':ids.add(rid)
        elif kind in ('update_task', 'task_comment'):
            t=db.get(Task,rid)
            if t and t.project_id is not None:ids.add(t.project_id)
        elif kind=='update_cost':
            c=db.get(Cost,rid)
            if c:ids.add(c.project_id)
    cid=(data or {}).get('cost_id')
    if kind=='record_payment' and type(cid) is int:
        c=db.get(Cost,cid)
        if c:ids.add(c.project_id)
    if kind in ('finance_correct_expense', 'finance_reverse_expense') and type(data.get('expense_id')) is int:
        from .db import FinanceExpense

        original = db.get(FinanceExpense, data['expense_id'])
        if original and original.project_id is not None:
            ids.add(original.project_id)
    if kind in ('finance_payment', 'finance_reverse_payment'):
        from .db import FinancePurchaseOrder, FinanceSupplierBill, FinanceSupplierCashPayment, FinanceSupplierPayment

        bill_id = data.get('bill_id')
        if kind == 'finance_reverse_payment':
            model, key = ((FinanceSupplierCashPayment, 'cash_payment_id') if 'cash_payment_id' in data
                          else (FinanceSupplierPayment, 'payment_id'))
            payment = db.get(model, data[key]) if type(data.get(key)) is int else None
            bill_id = payment.bill_id if payment else None
        bill = db.get(FinanceSupplierBill, bill_id) if type(bill_id) is int else None
        po = db.get(FinancePurchaseOrder, bill.po_id) if bill else None
        if po:
            ids.add(po.project_id)
    if kind in ('finance_reverse_advance_allocation', 'finance_reverse_advance'):
        from .db import (FinanceAdvanceAllocation, FinanceCashAdvanceAllocation, FinancePurchaseOrder,
                         FinanceSupplierAdvance, FinanceSupplierBill, FinanceSupplierCashAdvance)

        for model, key in ((FinanceAdvanceAllocation, 'allocation_id'), (FinanceCashAdvanceAllocation, 'cash_allocation_id'),
                           (FinanceSupplierAdvance, 'advance_id'), (FinanceSupplierCashAdvance, 'cash_advance_id')):
            row = db.get(model, data[key]) if type(data.get(key)) is int else None
            if row is None:
                continue
            if hasattr(row, 'project_id'):
                ids.add(row.project_id)
            else:
                bill = db.get(FinanceSupplierBill, row.bill_id)
                po = db.get(FinancePurchaseOrder, bill.po_id) if bill else None
                if po:
                    ids.add(po.project_id)
    if kind == 'finance_direct_bill_payment' and type(data.get('bill_id')) is int:
        from .db import FinanceDirectBillLine

        ids.update(db.scalars(select(FinanceDirectBillLine.project_id).where(
            FinanceDirectBillLine.bill_id == data['bill_id'], FinanceDirectBillLine.project_id.is_not(None),
        )))
    return ids

def check_proposal_access(db,user,kind,data):
    """Staff may only propose changes to projects assigned to them."""
    if user is None or sees_all_projects(user):return
    if kind=='work_transition':
        model={'task':Task,'record':FlexibleRecord}.get(data.get('target')) if isinstance(data.get('target'),str) else None
        target_id=data.get('target_id')
        target=db.get(model,target_id) if model is not None and type(target_id) is int else None
        if not target or target.deleted_at or target.project_id is None or not can_access_project(db,user,target.project_id):
            raise HTTPException(404,'Work item not found')
    for pid in proposal_project_ids(db,kind,data):
        if not can_access_project(db,user,pid):
            raise HTTPException(422,'That project is not assigned to you. Ask the Admin to add you to it.')

from .money_format import inr_from_rupees as _fmt_inr   # the one rupee formatter


def handle_query(intent,data,db,user=None):
    allowed=visible_project_ids(db,user) if user is not None else None
    if intent=='query_projects':
        ps=filter_projects(project_data(db),allowed)
        return 'No projects yet.' if not ps else 'Projects: '+ '; '.join(f"{p['name']}"+(f" (budget {_fmt_inr(p['budget'])})" if user is None or user.role in FINANCE_READ else '') for p in ps)
    if intent=='query_budget':
        bp=budget_rows(db)
        target=data.get('project')
        if target: bp=[x for x in bp if x['name'].casefold()==target.casefold()]
        if not bp: return 'No matching projects or budgets found.'
        return '\n'.join(f"{b['name']}: approved budget {_fmt_inr(b['budget'])}; incurred costs {_fmt_inr(b['actual'])}; open purchase commitments {_fmt_inr(b['commitments'])}; known costs {_fmt_inr(b['known_costs'])}; unallocated budget {_fmt_inr(b['remaining'])}. This is not a final completion forecast." for b in bp)
    if intent=='query_approvals':
        from .tickets import visible_ticket_query
        stmt=visible_ticket_query(user).where(_waiting_ticket_filter(('pending',))).order_by(ApprovalTicket.id.desc())
        open_tickets=db.scalars(stmt.limit(20)).all()
        if not open_tickets:
            return 'No approvals are waiting right now.'
        from .approval_facts import day_words,request_words
        from .chart_of_accounts import local_date
        items={}
        for i in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id.in_([t.id for t in open_tickets])).order_by(ApprovalTicketItem.id)):items.setdefault(i.ticket_id,[]).append(i)
        return 'Waiting for approval:\n'+'\n'.join(f"#{t.id}: {request_words(db,t,items.get(t.id,[]))['headline']} ({day_words(local_date(t.created_at).isoformat())})" for t in open_tickets)
    if intent=='query_tasks':
        tasks=task_rows(db,allowed)
        if data.get('project'): tasks=[t for t in tasks if t['project'].casefold()==str(data['project']).casefold()]
        if data.get('assignee'):
            wanted = str(data['assignee']).strip().casefold()
            tasks = [t for t in tasks if wanted in (t.get('assignee') or '').casefold()]
        tasks=[t for t in tasks if t['status'] not in CLOSED_TASK_STATUSES]
        from .chart_of_accounts import local_today
        from .approval_facts import day_words
        today=local_today().isoformat()
        if data.get('mine') and user is not None:
            me={str(x).casefold() for x in (user.username,user.display_name) if x}
            tasks=[t for t in tasks if str(t.get('assignee') or '').casefold() in me]
        if data.get('overdue') or data.get('count_by_person')=='overdue':
            tasks=[t for t in tasks if t.get('due_date') and t['due_date']<today]
        if type(data.get('due_within')) is int:
            last=(local_today()+timedelta(days=data['due_within'])).isoformat()
            tasks=[t for t in tasks if t.get('due_date') and today<=t['due_date']<=last]
        if data.get('count_by_person'):
            held={}
            for t in tasks:held[t.get('assignee') or 'Nobody yet']=held.get(t.get('assignee') or 'Nobody yet',0)+1
            late=data['count_by_person']=='overdue'
            if not held:return 'Nobody has an overdue task.' if late else 'Nobody has an open task.'
            return ('Overdue tasks' if late else 'Open tasks')+' by person:\n'+'\n'.join(f'{name}: {n}' for name,n in sorted(held.items(),key=lambda x:(-x[1],x[0].casefold()))[:10])
        if data.get('overdue') or data.get('due_within') is not None or data.get('mine'):
            tasks=sorted(tasks,key=lambda t:(t.get('due_date') or '9999',t['id']))
            if not tasks and not data.get('with_approvals'):
                return 'Nothing is overdue.' if data.get('overdue') else f"Nothing is due in the next {data['due_within']} days." if data.get('due_within') is not None else 'You have no open tasks.'
        when=lambda t:f", due {day_words(t['due_date'])}" if t.get('due_date') else ''
        task_lines=[f"#{t['id']}: {t['project']} — {t['title']} (assigned: {t['assignee'] or 'unassigned'}{when(t)})" for t in tasks[:20]]
        if len(tasks)>20:task_lines.append(f'and {len(tasks)-20} more')
        if data.get('with_approvals'):
            approvals=handle_query('query_approvals',{},db,user) if user is not None else ''
            tasks_part='Open tasks:\n'+'\n'.join(task_lines) if task_lines else 'No open tasks.'
            return tasks_part+'\n\n'+approvals
        if not tasks:
            return f"No open tasks found assigned to {data['assignee']}." if data.get('assignee') else 'No open tasks found.'
        return '\n'.join(task_lines)
    if intent=='query_activity':
        x=audit_rows(db,_activity_query(user=user))[:12]
        return 'No activity recorded yet.' if not x else '\n'.join(f"{a['created_at'][:16]}: {a['description']}" for a in x)
    if intent=='query_summary':
        a=internal_summary(db)
        return f"{a['projects']} projects; {a['open_tasks']} open tasks; {a['budget_alerts']} projects have known costs above approved budgets; total approved budgets {_fmt_inr(a['total_budget'])}; incurred costs {_fmt_inr(a['costs']['actual'])}; purchase commitments {_fmt_inr(a['costs']['commitments'])}."
    return ('I did not recognise that request in offline mode. Try asking to create a project, client, supplier, or task, '
            'show pending tasks or budgets, or use the Money and Projects screens directly.')


def _access_scope(db, user) -> str:
    """The person's current access, as one fingerprint (the same one chat history uses for saved lookups)."""
    from . import chat_query
    permitted = visible_project_ids(db, user)
    active = select(Project.id).where(Project.deleted_at.is_(None))
    if permitted is not None:
        active = active.where(Project.id.in_(permitted))
    return chat_query.scope_key(user.role, set(db.scalars(active)))


def finish_chat(db,session,reply:dict):
    # Persist the AI response before returning it. Summaries reference exact chat rows.
    from . import chat_card_actions, chat_query
    query_scope = reply.pop('query_scope', None)
    action_scope = reply.pop('action_scope', None)
    approval_id = reply.pop('approval_id', None)
    content=str(reply.get('reply','')).replace(chat_query.SCOPE_MARKER, '\nQuery scope: ').replace(LINKS_MARK, '\nChat links: ').replace(ACTION_SCOPE_MARK, '\nAction scope: ')
    if query_scope:
        content += chat_query.SCOPE_MARKER + json.dumps(query_scope, separators=(',', ':'), ensure_ascii=False)
    if action_scope:
        content += ACTION_SCOPE_MARK + action_scope
    if reply.get('links'):content+=LINKS_MARK+json.dumps(reply['links'],separators=(',',':'))   # kept so a reopened conversation still shows the buttons
    if reply.get('proposal'):content+='\nPROPOSED ACTION: '+str(reply['proposal'])
    message = ChatMessage(session_id=session.id,user_id=session.user_id,speaker='assistant',content=content)
    db.add(message)
    db.flush()
    reply['message_id'] = message.id
    pending_sources = db.info.pop('reply_sources', None)      # set only by the agent path, for this one reply
    if pending_sources:
        from . import chat_sources
        try:
            owner = db.get(User, session.user_id)
            count = chat_sources.record_sources(db, message.id, pending_sources, chat_sources.current_scope(db, owner))
            if count != len(pending_sources):
                raise ValueError('Could not retain the source dependencies.')
            citations = chat_sources.visible_sources(db, owner, message.id)
            if len(citations) != count:
                raise ValueError('Source access changed before the reply was ready.')
            reply['sources'] = list(dict.fromkeys(source['label'] for source in citations))
        except Exception:
            db.rollback()
            raise HTTPException(409, 'Could not verify the sources. Ask again to refresh the answer.') from None
    if approval_id:
        review = chat_card_actions.issue_approval(db, db.get(User, session.user_id), message.id, approval_id)
        if review:
            reply['approval_review'] = review
            if not reply.get('record_cards'):
                add_audit(db, 'chat_card_render', 'chat_message', message.id, 'Approval card served', str(session.user_id))
    if reply.get('record_cards'):
        chat_card_actions.issue_task_actions(db, db.get(User, session.user_id), message.id,
                                            reply['record_cards'], query_scope['args'].get('language', 'en'))
        add_audit(db, 'chat_card_render', 'chat_message', message.id, 'Governed query cards served', str(session.user_id))
    if reply.get('figures'):
        db.add(ChatFigureSnapshot(message_id=message.id, payload=reply['figures']))
    if reply.get('blocks'):
        from . import agent_blocks
        try:
            blocks = [agent_blocks.check(b) for b in reply['blocks']]
        except agent_blocks.BlockError:
            blocks = []
        if blocks:
            db.add(ChatBlockSnapshot(message_id=message.id, scope=_access_scope(db, db.get(User, session.user_id)),
                                     payload=blocks))
    if db.info.get('source_message_id'):
        reply['user_message_id'] = db.info['source_message_id']
    old = db.info.get('chat_revision')
    if old and not content.startswith('AI provider error:'):
        db.add(ChatRevision(old_user_id=old[0], old_reply_id=old[1], new_reply_id=message.id, session_id=session.id))
        reply['replaced_messages'] = list(old)
    maybe_compact(db,session)
    db.commit()
    return reply

class ChatCardActionIn(BaseModel):
    token: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')
    card_id: int = Field(gt=0)
    action: Literal['complete', 'due_date', 'reassign', 'comment', 'approve']
    value: str = Field(default='', max_length=1000)
    confirmed: list[Literal['duplicate', 'amount']] = Field(default_factory=list, max_length=2)


@app.post('/api/chat/card-action')
def use_chat_card_action(v: ChatCardActionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from . import chat_card_actions

    if v.value:
        from .chat_actions import secret_reply

        refused = secret_reply(user, v.value)
        if refused is not None:
            raise HTTPException(422, refused['text'])
    grant = chat_card_actions.consume(db, user, v.token, v.card_id, v.action)
    if grant is None:
        raise HTTPException(404, 'This action is no longer available. Ask for the task again.')
    if v.action == 'approve':
        add_audit(db, 'chat_card_action', 'ticket', grant.ticket_id, 'Approval requested from chat card', user.username)
        details = ApproveSaveIn(confirmed=v.confirmed, review_fingerprints=grant.review_fingerprints)
        return approve_and_save(grant.ticket_id, details, user, db)
    try:
        data = chat_card_actions.task_draft(db, user, grant.task_id, v.action, v.value.strip())
        kind = 'task_comment' if v.action == 'comment' else 'update_task'
        authorize_intent(user, kind)
        check_proposal_access(db, user, kind, data)
        draft = _manual_draft(db, user, kind, data, evidence='Task change requested from a chat card')
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from error
    ticket = db.get(ApprovalTicket, draft['ticket_id'])
    return {**draft, 'preview': ticket_view(db, user, ticket), 'reply': 'Draft ready for review.'}


class ChatRefreshIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)


@app.post('/api/chat/refresh-cards')
def refresh_chat_cards(v: ChatRefreshIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Today's version of the latest record cards in a conversation, for after a change was approved.

    Each lookup is run again as the signed-in person, so access is re-checked; task buttons get fresh one-time tokens."""
    from . import chat_card_actions, chat_cards, chat_query

    session = db.get(ChatSession, v.session_id)
    if not session or session.user_id != user.id:
        raise HTTPException(404, 'Conversation not found')
    if not chat_query.enabled():
        return {'messages': []}
    scopes = chat_query.scopes_still_covered(user.role, chat_query.active_projects(db, visible_project_ids(db, user)))
    rows = db.scalars(select(ChatMessage).where(
        ChatMessage.session_id == v.session_id, ChatMessage.speaker == 'assistant',
        ChatMessage.content.contains(chat_query.SCOPE_MARKER),
    ).order_by(ChatMessage.id.desc()).limit(5)).all()
    out = []
    for message in reversed(rows):
        body = message.content.partition(LINKS_MARK)[0]
        try:
            stored = json.loads(body.partition(chat_query.SCOPE_MARKER)[2])
            result, changed = chat_query.replay(db, user, stored, scopes)
            cards = chat_cards.build(result)
        except (ValueError, KeyError, TypeError):
            out.append({'id': message.id, 'reply': 'This lookup is no longer available in chat.', 'record_cards': [],
                        'record_summary': None, 'refreshed': False})
            continue
        if cards:
            chat_card_actions.issue_task_actions(db, user, message.id, cards, result.get('language', 'en'))
        out.append({'id': message.id, 'reply': chat_query.refreshed_reply(result, changed), 'record_cards': cards,
                    'record_summary': chat_query.summary(result) if result['mode'] == 'list' and cards else None,
                    'refreshed': changed})
    add_audit(db, 'chat_card_render', 'chat_session', 0, 'Record cards refreshed after a change', str(user.id))
    db.commit()
    return {'messages': out}


@app.get('/api/chat/history/{session_id}')
def chat_history(session_id:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    session=db.get(ChatSession,session_id)
    if not session or session.user_id!=user.id:raise HTTPException(404,'Conversation not found')
    entries=db.scalars(select(ChatMessage).where(ChatMessage.session_id==session_id).order_by(ChatMessage.id)).all()
    summaries=db.scalars(select(ContextSummary).where(ContextSummary.session_id==session_id).order_by(ContextSummary.id.desc())).all()
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==session_id))
    has_items=ticket and db.scalar(select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id==ticket.id).limit(1))
    cut=ticket.committed_through_message_id if ticket else None
    held=db.scalar(select(NewTypeInbox).where(NewTypeInbox.session_id==session_id).order_by(NewTypeInbox.id.desc()))
    request=rtypes.build_request_for(db,user,held,[p['name'] for p in filter_projects(project_data(db),visible_project_ids(db,user))]) if held else None
    visible=[p['name'] for p in filter_projects(project_data(db),visible_project_ids(db,user))]
    card=None if request else (chat_card(db,user,ticket) if has_items else None)
    if card is not None:
        made=db.scalar(select(func.max(ApprovalTicketItem.source_message_id)).where(ApprovalTicketItem.ticket_id==ticket.id))
        if made:card={**card,'made_at_message':made}      # the draft shows under the answer that made it, not under the newest one
    # v0.9.0: a reopened conversation shows its open questions again (e.g. drafted waiting entries).
    ask=[]
    if card and card.get('can_approve') is not None and ticket.status not in ('committed','reversed'):
        ask=chat_ux.build_asks([],card['items'],ALLOWED_FIELDS,visible)
        ask+=record_type_asks(db,card['items'],visible,[a['field'] for a in ask])
        from . import chart_card, graph_card
        ask+=chart_card.asks(db,card['items'])
        from .chat_forms import day_asks
        ask+=day_asks(card['items'])
        ask+=graph_card.asks(db,card['items'],user)
        from .books_chat import payee_asks
        ask=chat_ux.ask_once(ask+payee_asks(db,user,card['items']))
    def split_links(content):
        text,_,tail=content.partition(LINKS_MARK)
        try:
            links = json.loads(tail) if tail else []
        except ValueError:
            links = []
        links = [link for link in links if isinstance(link, dict)] if isinstance(links, list) else []
        return text, links
    feedback = {row.message_id: {'rating': row.rating, 'reason': row.reason} for row in db.scalars(
        select(ChatFeedback).join(ChatMessage, ChatFeedback.message_id == ChatMessage.id)
        .where(ChatFeedback.user_id == user.id, ChatMessage.session_id == session.id))}
    figures = {}
    protected = set()
    snapshot_rows = (select(ChatFigureSnapshot.message_id)
                     .join(ChatMessage, ChatFigureSnapshot.message_id == ChatMessage.id)
                     .where(ChatMessage.user_id == user.id, ChatMessage.session_id == session.id))
    if user.role in FINANCE_READ:
        figures = dict(db.execute(snapshot_rows.add_columns(ChatFigureSnapshot.payload)).all())
    else:
        protected = set(db.scalars(snapshot_rows))
    block_rows = {mid: (scope, payload) for mid, scope, payload in db.execute(
        select(ChatBlockSnapshot.message_id, ChatBlockSnapshot.scope, ChatBlockSnapshot.payload)
        .join(ChatMessage, ChatBlockSnapshot.message_id == ChatMessage.id)
        .where(ChatMessage.user_id == user.id, ChatMessage.session_id == session.id))}
    superseded = superseded_ids(db, session.id)
    from . import chat_cards, chat_query
    from .chat_search import citation_allowed

    permitted = visible_project_ids(db, user)
    active = select(Project.id).where(Project.deleted_at.is_(None))
    if permitted is not None:
        active = active.where(Project.id.in_(permitted))
    permitted = set(db.scalars(active))

    query_scopes = chat_query.scopes_still_covered(user.role, permitted)      # adding a project takes nothing away
    unavailable_sources = set()
    refreshed_sources = set()
    query_cards = {}
    query_summaries = {}

    from . import ai_turns, chat_sources
    source_info, source_hidden = {}, set()
    try:
        with db.begin_nested():     # a savepoint, so a failing query cannot leave the PostgreSQL transaction unusable (a 500)
            source_info = chat_sources.session_sources(db, user, session_id)
            source_hidden = chat_sources.hidden_message_ids(db, user, session_id, source_info) if source_info else set()
    except Exception:           # fail closed: if the check breaks, every reply that has recorded sources is hidden
        from .ai_turn_models import ChatMessageSource
        source_info = {}
        source_hidden = set(db.scalars(select(ChatMessageSource.message_id).join(
            ChatMessage, ChatMessage.id == ChatMessageSource.message_id).where(ChatMessage.session_id == session_id)))

    def visible_content(message):
        if message.speaker != 'assistant':
            return message.content, []
        if message.id in source_hidden:       # the stored row is untouched; only what this person is shown changes
            unavailable_sources.add(message.id)
            return chat_sources.HIDDEN_NOTICE, []
        text, links = split_links(message.content)
        text, action_marker, saved_action_scope = text.partition(ACTION_SCOPE_MARK)
        if action_marker and saved_action_scope not in query_scopes:
            unavailable_sources.add(message.id)
            return 'You no longer have access to the sources for this reply.', []
        text, marker, snapshot = text.partition(chat_query.SCOPE_MARKER)
        if marker:
            try:
                stored = json.loads(snapshot)
                result, changed = chat_query.replay(db, user, stored, query_scopes,
                                                    allow_without_cards=stored.get('text_lookup') is True)
            except (ValueError, KeyError, TypeError):
                unavailable_sources.add(message.id)
                return 'This lookup is no longer available in chat.', []
            if changed:                   # the records changed since this was shown: show today's, and say so
                refreshed_sources.add(message.id)
                text = chat_query.refreshed_reply(result, True)
            try:
                query_cards[message.id] = chat_cards.build(result) if chat_query.enabled() else []
                if result['mode'] == 'list':
                    query_summaries[message.id] = chat_query.summary(result)
            except ValueError:
                pass  # The verified text is still available.
        if message.id in protected:
            return 'Financial figures are no longer available to your role.', []
        if message.speaker == 'assistant' and any(not citation_allowed(link, permitted, user.role) for link in links):
            unavailable_sources.add(message.id)
            return 'You no longer have access to the sources for this reply.', []
        return text, links

    rendered = {message.id: visible_content(message) for message in entries}

    def saved_blocks(message_id):
        """(blocks, hidden): shown again only while the person can see all they could then, and only if still valid."""
        from . import agent_blocks
        row = block_rows.get(message_id)
        if row is None or message_id in protected or message_id in unavailable_sources:
            return [], False
        scope, payload = row
        if scope not in query_scopes:
            return [], True
        try:
            return [agent_blocks.check(b) for b in payload], False
        except (agent_blocks.BlockError, TypeError, KeyError):
            return [], True
    blocks_by_message = {m.id: saved_blocks(m.id) for m in entries}
    latest = next((m for m in reversed(entries) if m.id not in superseded), None)
    hidden = protected | unavailable_sources
    suggestions = []
    if latest is not None and latest.speaker == 'assistant' and latest.id not in hidden:
        suggestions = next_questions(user, {'message_id': latest.id, 'reply': latest.content,
                                            'preview': card, 'build_request': request, 'holding_item': held})
    return {'messages':[{'id':m.id,'speaker':m.speaker,
                         'content':rendered[m.id][0], 'links':rendered[m.id][1],
                         'created_at':m.created_at.isoformat(),
                         'feedback':feedback.get(m.id),
                         'figures':None if m.id in source_hidden else figures.get(m.id),
                         **({'sources': source_info[m.id]['labels']} if m.id in source_info and m.id not in source_hidden and source_info[m.id]['labels'] else {}),
                         **({'sources_hidden': True} if m.id in source_hidden else {}),
                         **({'blocks': blocks_by_message[m.id][0]} if blocks_by_message[m.id][0] else {}),
                         **({'blocks_unavailable': True} if blocks_by_message[m.id][1] else {}),
                         **({'record_cards': query_cards[m.id]} if query_cards.get(m.id) else {}),
                         **({'record_summary': query_summaries[m.id]} if query_cards.get(m.id) and m.id in query_summaries else {}),
                         **({'refreshed': True} if m.id in refreshed_sources else {}),
                         'superseded':m.id in superseded,
                         'after_saving':bool(cut and m.id>cut)} for m in entries],
            'summaries':[{'id':x.id,'through_message_id':x.through_message_id,'summary':x.summary} for x in summaries
                         if not any(ident <= x.through_message_id for ident in hidden)],
            'full_original_history_preserved':True,'memory_forgotten':session.memory_forgotten,
            'card':card,'ask':ask,'build_request':request,'suggestions':suggestions}

@app.get('/api/agents')
def agent_status(user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    return {'agents':list_agents(),'hooks':hook_status(),
            'write_events':db.scalar(select(func.count()).select_from(WriteJournal)) or 0,
            'chat_messages':db.scalar(select(func.count()).select_from(ChatMessage)) or 0,
            'context_summaries':db.scalar(select(func.count()).select_from(ContextSummary)) or 0,
            'note':'Agent Markdown files are editable role definitions. Safety checks are enforced in backend code.'}

class AgentReviewIn(BaseModel):
    agent: str
    record: dict = Field(default_factory=dict)

@app.post('/api/agents/review')
def review_agent(v:AgentReviewIn,user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    if v.agent not in AGENT_NAMES:raise HTTPException(400,'Unknown agent')
    return run_review(db,v.agent,v.record)

# A question about all projects or the whole company is never narrowed to the project in view ("Show my projects" must list them all).
_PORTFOLIO_WIDE = re.compile(r"\b(?:my|all|every|our)\s+(?:active\s+|running\s+)?projects?\b|\bcompany\b|\bgst\b|\bpending approvals?\b", re.I)
_OLD_FLOW_WORDS = frozenset({'cancel', 'discard', 'stop', 'confirm', 'yes', 'approve', 'save'})   # the older draft flow owns these


PEOPLE_DRAFT_KINDS = frozenset({'people_leave_request', 'people_attendance_fix', 'leave_cancel'})


def _nothing_changed(reason) -> str:
    said = str(reason).rstrip()
    return f"{said}{'' if said.endswith(('.', '?', '!')) else '.'} No record changed."


_ASKS_FOR_ANOTHER = re.compile(r'\b(?:another|a second|one more|twice)\b', re.I)


def _same_change_waiting(db, user, item, message_id):
    """The number of this person's change request that already holds exactly this change, still waiting, or None."""
    def core(data):
        return {k: v for k, v in (data or {}).items() if k not in ('request_key', 'idempotency_key') and v not in (None, '')}

    wanted = core(item.after_data)
    others = db.scalars(select(ApprovalTicketItem).join(ApprovalTicket, ApprovalTicket.id == ApprovalTicketItem.ticket_id)
                        .where(ApprovalTicket.submitter_id == user.id, ApprovalTicketItem.id != item.id,
                               ApprovalTicketItem.item_type == item.item_type, ApprovalTicketItem.status == 'pending',
                               or_(ApprovalTicketItem.source_message_id.is_(None),
                                   ApprovalTicketItem.source_message_id != message_id))
                        .order_by(ApprovalTicketItem.id))
    return next((other.ticket_id for other in others if core(other.after_data) == wanted), None)


def _agent_draft_item(db, user, session, original_id, proposal, provider):
    """Make the one pending ticket for an agent proposal, with the same access checks as any other proposal."""
    kind, data = proposal['kind'], proposal['payload']
    if kind in ('update_client', 'update_vendor'):
        # The agent sends only what changes; a supplier or client is checked whole, so keep the saved values.
        saved = tickets_snapshot(db, kind, data) or {}
        data = {**{k: v for k, v in saved.items() if v not in (None, '')}, **data}
    if not proposal.get('site_expense'):    # a site expense has its own role rule, checked when it was drafted
        authorize_intent(user, kind, data)
    check_proposal_access(db, user, kind, data)
    _ticket, item = add_proposal(db, session, kind, data, original_id, provider=provider,
                                 hub_before=proposal.get('hub_before'))
    if proposal.get('unsure_day'):
        item.field_evidence = {**(item.field_evidence or {}), proposal['unsure_day']: {'marker': 'guessed', 'source_words': 'kal'}}
    if proposal.get('key') in agent_drafts_action_keys() or kind == 'sales_receipt' or kind in PEOPLE_DRAFT_KINDS:
        validate_item(db, item)              # the same check the older chat makes for these drafts
    return item


def agent_drafts_action_keys():
    from .agent_drafts import ACTION_DRAFTS
    return ACTION_DRAFTS


def _still_asking(pending) -> bool:
    """A question kept on the conversation is answered only until it runs out."""
    try:
        return datetime.fromisoformat(pending['expires']) > datetime.now(timezone.utc)
    except (KeyError, ValueError, TypeError):
        return False


_TRIAL_BALANCE = re.compile(r'\btrial[\s-]*balance\b', re.I)


def _answers_a_draft_question(session, msg: str) -> bool:
    """True when a draft is waiting for one detail (a supplier's name, say) and this message reads as that detail rather
    than a new question or a new entry, so it goes to the draft without an AI call."""
    from .views_core import classify
    pending = session.pending
    return bool(isinstance(pending, dict) and {'data', 'missing'} <= set(pending) and classify(msg)['kind'] == 'unsure')


def _ordinary_chat_can_answer(msg: str) -> bool:
    """True when the built-in chat can do something with this message without the AI: draft a money or work entry, give
    the trial balance, or list what is pending."""
    from .providers import offline_parse
    from .views_core import classify
    return bool(_TRIAL_BALANCE.search(msg) or classify(msg)['kind'] == 'entry'
                or offline_parse(msg, [])['data'].get('with_approvals'))


def _books_without_ai(db, user, session, msg, source_id):
    """M30: with the AI unreachable, a trial-balance question is still answered by the Books report itself."""
    if not _TRIAL_BALANCE.search(msg):
        return None
    from .chat_actions import run_ai_action
    from .db import AccountingEntity
    fields = {'report': 'trial_balance'}
    named = [name for name in db.scalars(select(AccountingEntity.name)) if name.casefold() in msg.casefold()]
    if len(named) == 1:
        fields['company'] = named[0]
    action = run_ai_action(db, user, 'books_reports', fields, source_id)
    if not isinstance(action, dict):
        return None
    action['text'] = 'The AI is not available right now, so this comes straight from Books.\n' + action['text']
    return _action_reply(db, session, action)


def _lookup_without_ai(db, user, msg):
    """A plain list request ("show open tasks", "waiting approvals") answered from the records while the AI cannot be reached.
    Only exact wordings the app knows count, so nothing is guessed. The lookup itself checks what this person may see."""
    from . import chat_query
    lookup = chat_query.simple_request(msg) if chat_query.enabled() else None
    if lookup is None:
        return None
    try:
        said = chat_query.answer(*chat_query.query(db, user, lookup))
    except ValueError:
        return None
    return {**said, 'reply': 'Sensy could not be reached, so this list comes straight from your records.\n' + said['reply']}


def _count_chat_gap(db, reason: str) -> None:
    """Count a failed answer in "chat gaps". Counting must never stop the person getting a reply."""
    import logging
    from .chat_gaps import record_gap
    try:
        if db is not None:
            record_gap(db, {'reason': reason})
    except Exception:
        logging.getLogger('studioos').warning('Could not count a chat gap', exc_info=True)


def _agent_reply(db, user, msg, provider, session, original_id, memory_scope=None, mentioned=(), files='', on_screen=None):
    """Answer with the agent (STUDIOOS_AGENT_CHAT=true). None when no key is set or the agent gave no usable answer, so the caller falls back.

    Returns (text, blocks, item, extra). ``item`` is the pending proposal shown with the Approve card, if the agent made one;
    ``extra`` holds ``questions`` (the question card) and ``drafts`` (the draft id and version of each proposal).
    With ``memory_scope`` the agent also sees this conversation's recent turns, under the same rules as the
    extraction path: the same person, the same session, and only while their project access is unchanged."""
    from . import agent_chat, agent_pilot, ai_turns
    from . import agent_loop
    from .agent_loop import AgentError
    from .providers import (_claude_system, _metered_live_request, _post_json, _post_stream, _provider_usage,
                            friendly_ai_error, resolve_credentials)
    from .turn_worker import TurnStopped
    key, model, _ = resolve_credentials(provider)
    if not key:
        return None
    live = db.info.get('live_reply') if db else None      # set by the turn worker when the person's screen follows this turn

    def post(url, headers, body):
        if provider == 'claude':              # the part that never changes is reused between requests (cheaper, faster)
            body = {**body, 'system': _claude_system(model, body['system'], agent_chat.CHANGES_BELOW)}

        if live:
            live.begin()                      # refuses when the person pressed Stop, before any money is reserved

        def call():
            if live:
                response = _post_stream(provider, url, headers, body, live.text)
                live.end()
            else:
                response = _post_json(url, headers, body)
            return response, _provider_usage(provider, response)

        return _metered_live_request(provider, model, body, call)

    history = None
    if memory_scope is not None:
        history = context_for_model(db, session, user.id, memory_scope, window=CHAT_WINDOW,
                                    exclude=(original_id, *db.info.get('chat_revision', ())))
    sink = {}
    try:
        text, blocks = agent_chat.answer(db, user, msg, provider, model=model, key=key, post=post,
                                         # With V2: one stable id per user message (the 'm' keeps it apart from the older path's
                                         # bare numbers), so the two tries inside one turn (here and at the fallback call) share
                                         # draft keys. Without V2 the id is new each time, as before.
                                         sink=sink, source_id=f'm{original_id}', message_id=original_id,
                                         history=history, live=live, mentioned=mentioned, files=files, on_screen=on_screen)
    except TurnStopped:
        raise
    except AgentError as error:
        _count_chat_gap(db, 'model_refused')     # counted in "chat gaps", with no chat text
        if not _ordinary_chat_can_answer(msg):
            said = str(error).casefold()
            why = ('The answer was too long to finish. Ask for one project, person or month at a time.' if 'cut off' in said
                   else 'The AI service sent back no answer. Send the message again.' if 'did not return' in said
                   else 'The AI reply could not be used. Send the message again, or ask for one thing at a time.')
            return (f'I could not complete this request. {why} No record changed.', [], None, {})
        return None             # the ordinary chat answers instead, so the person still gets an answer or a form
    except Exception as error:      # the cost cap, a provider error: say so plainly, change nothing
        _count_chat_gap(db, 'provider_error')
        if _TRIAL_BALANCE.search(msg):
            return None             # M30: the Books report answers this one without the AI
        said = _lookup_without_ai(db, user, msg)
        if said is not None:
            return (said.pop('reply'), [], None, said)
        return (f'Sensy could not answer. {friendly_ai_error(error)} No record changed, and your screens and forms work as usual.',
                [], None, {})
    extra = {}
    if agent_loop.CUT_NOTE.strip() in text:
        from .chat_gaps import record_gap
        record_gap(db, {'reason': 'cut_short'})
    if sink.get('sources'):
        db.info['reply_sources'] = set(sink['sources'])     # picked up (and cleared) by finish_chat for this reply
    if sink.get('balance_choices'):
        db.info['balance_choices'] = sink['balance_choices']
    extra = {'questions': list(sink.get('questions') or [])}      # a question card (which company, which client)
    links = [*(sink.get('document_links') or []), *(sink.get('report_links') or [])]
    if links:
        extra['links'] = links
    proposals = sink.get('proposals') or []
    if not proposals and text == agent_loop.LIMIT_REPLY and not blocks and _ordinary_chat_can_answer(msg):
        return None                     # it ran out of lookups with nothing to show: the ordinary chat answers instead
    if not proposals:
        return agent_pilot.without_false_claim(text, False, agent_chat.drafts_enabled()), blocks, None, extra
    ticket = db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id == session.id))
    if ticket and ticket.status in ('committed', 'reversed'):      # one change request per chat
        from .tickets import CHAT_USED
        return f'{CHAT_USED} Nothing was saved.', blocks, None, extra
    try:
        items, waiting = [], []
        with db.begin_nested():          # all or nothing: one failing step leaves no half-made ticket
            for proposal in proposals:
                with db.begin_nested() as step:
                    item = _agent_draft_item(db, user, session, original_id, proposal, provider)
                    same = None if _ASKS_FOR_ANOTHER.search(msg) else _same_change_waiting(db, user, item, original_id)
                    if same is None:
                        items.append(item)
                    else:
                        waiting.append(same)
                        step.rollback()
            drafts = _register_agent_drafts(db, user, items)
        already = ''
        if waiting:
            numbers = ', '.join(f'#{n}' for n in dict.fromkeys(waiting))
            already = (f'That is already waiting for approval as change request {numbers}, so I did not make a second '
                       'draft. If you really need another one, ask me to add another.')
        if not items:
            return already, blocks, None, extra
        extra['drafts'] = drafts
        said = (agent_pilot.as_a_draft(text) + agent_pilot.draft_line(drafts)).strip()
        return f'{said}\n\n{already}'.strip(), blocks, items[-1], extra
    except HTTPException as error:
        return (_nothing_changed(error.detail), blocks, None, extra)
    except ValueError as error:
        if [proposal['kind'] for proposal in proposals] == ['finance_expense']:
            return None                 # a detail is missing: the ordinary chat drafts it with a form to fill in, not a dead end
        return (_nothing_changed(error), blocks, None, extra)


def _register_agent_drafts(db, user, items):
    """Give every drafted ticket item a draft id and version 1 (AI Chat V2, PR5), so the reply can name a real draft.

    The draft belongs to the V2 turn that is running, when there is one (a retried turn then finds the same draft
    instead of making a second). A draft that cannot be registered fails the whole step, so the reply never claims a
    draft number that does not exist."""
    from . import ai_usage, ai_drafts_store
    from .ai_turn_models import AiTurn
    context = ai_usage.current_context()
    turn_id = context.turn_id if context is not None and db.get(AiTurn, context.turn_id or '') is not None else None
    drafts = []
    for index, item in enumerate(items):
        try:
            draft = ai_drafts_store.register_draft(db, user, item, turn_id=turn_id, op_index=index)
        except ai_drafts_store.DraftError as error:
            raise ValueError(error.message) from None
        drafts.append({'draft_id': draft.id, 'version': draft.version, 'kind': draft.kind})
    return drafts


def _preview_reply(db, session, text, *, item=None, pending=False, question=None, questions=None, links=None, figures=None, query_scope=None, action_scope=None, record_cards=None, record_summary=None, approval_id=None, blocks=None, drafts=None):
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==session.id))
    obj={'session_id':session.id,'reply':text,'pending':pending,'changed':False}
    asked=[question] if question else []
    asked+=[q for q in (questions or []) if q not in asked]
    if asked:obj['questions']=asked
    if ticket:
        obj['ticket_id']=ticket.id
        obj['preview']=ticket_view(db, db.get(User, session.user_id), ticket)
    if item:obj['item_id']=item.id
    if links:obj['links']=links
    if figures:obj['figures']=figures
    if query_scope:obj['query_scope']=query_scope
    if action_scope:obj['action_scope']=action_scope
    if record_cards:obj['record_cards']=record_cards
    if record_summary:obj['record_summary']=record_summary
    if blocks:obj['blocks']=blocks
    if drafts:obj['drafts']=drafts
    if db.info.get('balance_choices'):
        obj['balance_choices'] = db.info.pop('balance_choices')
    if approval_id:obj['approval_id']=approval_id
    # v0.9.0: the natural wording is decided BEFORE the message is stored, because a
    # stored message is fingerprinted and can never be rewritten afterwards.
    user=db.get(User,session.user_id)
    if user is not None:
        obj=_naturalize(db,user,obj)
    return finish_chat(db,session,obj)

def _update_preview_from_chat(db, session, user, msg, original):
    """Edit a DRAFT field by explicit natural-language correction; never business state."""
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==session.id))
    if not ticket or ticket.status in ('committed','reversed'):return None
    items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id).order_by(ApprovalTicketItem.id.desc())).all()
    if not items:return None
    from . import chat_forms
    from .ai_turn_models import AiDraft
    versioned_ids = set(db.scalars(select(AiDraft.ticket_item_id).where(
        AiDraft.session_id == session.id, AiDraft.owner_id == user.id)))
    if any(item.id in versioned_ids and item.status == 'pending' for item in items):
        # A free-text matcher cannot establish the version or which item the person reviewed.
        return None
    rows=filter_projects(project_data(db),visible_project_ids(db,user))
    for item in items:
        if item.status!='pending' or item.item_type not in chat_forms.CHAT_PO_PAYMENT_TYPES:continue
        patch=chat_forms.patch_from_text(db,user,item,msg,rows)
        if not patch:continue
        if patch['changes']:
            _lock_chat_draft(db,item)
            old=dict(item.after_data or {})
            check_proposal_access(db,user,item.item_type,patch['after'])
            if item.item_type in BOOKS_BILL_PAYMENT_KINDS and not chat_forms.missing_labels(item.item_type, patch['after']):
                _validate_edited_bill_payment(db, ticket, item, patch['after'])
            item.after_data=patch['after'];item.status='pending';item.decided_by=None;item.last_edited_by=user.id
            evidence=dict(item.field_evidence or {})
            for key in patch['changes']:
                evidence[key]={'marker':'sourced','source_words':msg[:200]}
            item.field_evidence=evidence
            item.flags=review_flags(db,item.item_type,item.after_data,exclude_id=item.id)
            add_audit(db,'ticket_item_edited','ticket',ticket.id,f'Edited {item.item_type} draft fields via chat: {", ".join(patch["changes"])}',actor=user.username)
            db.commit()
        parts=[]
        if patch['changes']:
            parts.append('Updated ' + ', '.join(patch['labels'][k] for k in patch['changes']) + ' on the draft.')
        if patch['errors']:
            parts.append(' '.join(patch['errors']))
        return _preview_reply(db, session, ' '.join(parts) or 'Draft checked.', item=item)
    patterns=(
       (('client_phone','phone'),r'\b(?:phone|mobile|number)\s*(?:is|to|:)\s*(?:\+?91[ -]?)?([6-9]\d{9})\b'),
       (('amount_paise',),r'\b(?:amount|cost|price)\s*(?:is|should be|to|:)\s*(₹?\s*[\d,.]+\s*(?:lakh|lac|k|cr)?)\b'),
       (('name',),r'\b(?:project name|client name|vendor name)\s*(?:is|to|:)\s*(.+)$'),
       (('location',),r'\b(?:location|site location)\s*(?:is|to|:)\s*(.+)$'),
       (('client',),r'\bclient\s*(?:is|to|:)\s*(.+)$'),
       (('vendor',),r'\b(?:vendor|supplier)\s*(?:is|to|:)\s*(.+)$'),
       (('project',),r'\bproject\s*(?:is|to|:)\s*(.+)$'),
       (('payment_mode',),r'\b(?:payment mode|paid by)\s*(?:is|to|:)\s*(cash|upi|bank[_ -]?transfer)\b')
    )
    for keys,pattern in patterns:
        match=re.search(pattern,msg,re.I)
        if not match:continue
        item=next((x for x in items if x.status=='pending' and any(k in (x.after_data or {}) for k in keys)),None)
        if not item:continue
        if item.item_type in RETIRED_TRACKER_KINDS:
            return _preview_reply(db, session, BOOKS_ENTRY_MESSAGE, item=item)
        key=next(k for k in keys if k in (item.after_data or {}))
        value=match.group(1).strip().rstrip('.')
        if key=='amount_paise':
            amount=detect_money(value) or parse_money(value)
            if not amount:return None
            value=amount
        if key=='payment_mode':value=value.lower().replace(' ','_').replace('-','_')
        if key=='project':check_proposal_access(db,user,item.item_type,{'project':value})
        _lock_chat_draft(db,item)
        old=dict(item.after_data or {});previous=old.get(key)
        if item.item_type in BOOKS_BILL_PAYMENT_KINDS:
            _validate_edited_bill_payment(db, ticket, item, {**old, key: value})
        if value!=previous:item.last_edited_by=user.id
        old[key]=value;item.after_data=old;item.status='pending';item.decided_by=None
        evidence=dict(item.field_evidence or {});evidence[key]={'marker':'edited','source_words':match.group(0),'message_id':original.id,'previous':previous}
        item.field_evidence=evidence;item.flags=review_flags(db,item.item_type,old)
        add_audit(db,'edit_ticket_item','ticket_item',item.id,f'Edited {key} from {previous} to {value} in chat, source message #{original.id}',actor=user.username)
        log_decision(db,ticket,user,'changed '+'; '.join(item_changes(db,item.item_type,{key:previous},{key:value}))+' (typed in chat)')
        session.pending=None;db.commit()
        return _preview_reply(db,session,f'Updated the proposed {key}. The original value remains in the audit log. Review before approval.',item=item)
    return None

@app.post('/api/chat')
def chat(v:ChatIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """One chat turn. v0.8.0 adds tap-to-answer questions, a natural summary of
    any draft, and whether this person can approve it from the chat."""
    from . import ai_usage
    # Every model call in this turn counts for this person, and the turn has its own id (made here, never taken from the browser).
    with ai_usage.billing_context(user_id=user.id, turn_id=uuid.uuid4().hex, purpose='chat'):
        return _complete_chat_turn(v,user,db)


class ChatAttachmentIn(BaseModel):
    intake_id: int = Field(gt=0)
    session_id: str = Field(default='', max_length=70)
    project_id: int | None = Field(default=None, gt=0)


@app.post('/api/chat/attachment')
def chat_attachment(value: ChatAttachmentIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Turn one uploaded photo or bill into an ordinary review ticket."""
    from . import bill_photo, finance_intake, intake_wiring
    from .db import IntakeItem
    from .intake_documents import verified_source

    if user.role == 'viewer':
        raise HTTPException(403, 'Viewers cannot send attachments.')
    source = db.get(IntakeItem, value.intake_id)
    if (not source or source.uploaded_by != user.id or not intake_wiring.visible(db, user, source)
            or source.media_type not in ('application/pdf', 'image/jpeg', 'image/png')):
        raise HTTPException(404, 'Photo or PDF not found.')
    if source.ticket_id:
        raise HTTPException(409, 'This upload already has a draft. Open it in your Inbox.')
    project = db.get(Project, value.project_id) if value.project_id else None
    if not project or project.deleted_at or not can_access_project(db, user, project.id):
        raise HTTPException(422, 'Choose the project for this attachment and try again.')
    try:
        verified_source(source)
    except (OSError, ValueError):
        raise HTTPException(422, 'This file could not be verified.') from None
    # An uploaded image need not be a bill. When the finance reader cannot
    # verify a proposed entry for this project, draft filing the source instead.
    kind = 'intake_file_accept'
    data = {'intake_id': source.id, 'name': source.filename, 'project_id': project.id}
    evidence = None
    photo = None
    if project.company_id and user.role in FINANCE_WRITE and source.media_type in bill_photo.READABLE_TYPES:
        # A supplier bill photo is read by the AI and drafted as a supplier bill. Any failure (AI off, over the cap,
        # not a bill, an unreadable reply) leaves the older path below to take the file.
        try:
            from . import ai_usage
            with ai_usage.billing_context(user_id=user.id, purpose='bill_photo'):
                read = bill_photo.read_bill(db, source)
            photo = bill_photo.draft(db, user, project, read, source)
            kind, data = 'finance_direct_bill', photo[0]
        except bill_photo.NotRead:
            photo = None
    if photo is None and project.company_id and user.role in FINANCE_WRITE:
        try:
            result = finance_intake.preview(db, user, source, 'file', project.company_id)
            row = next(iter(result['items']), None)
            if row and row['data'].get('project_id') == project.id:
                kind, data, evidence = row['kind'], row['data'], row['source']
        except (OSError, ValueError, PermissionError):
            pass
    _lock_ticket_changes(db)
    source = db.get(IntakeItem, value.intake_id, with_for_update=True, populate_existing=True)
    if not source or source.ticket_id:
        raise HTTPException(409, 'This upload already has a draft. Open it in your Inbox.')
    session_id = value.session_id or str(uuid.uuid4())
    session = db.get(ChatSession, session_id)
    if session and session.user_id != user.id:
        raise HTTPException(404, 'Conversation not found.')
    if session is None:
        session = ChatSession(id=session_id, user_id=user.id)
        db.add(session)
        pin_scope(db, session, user, visible_project_ids(db, user), new=True)
    else:
        pin_scope(db, session, user, visible_project_ids(db, user), new=False)
    original = ChatMessage(session_id=session.id, user_id=user.id, speaker='user', content='Attached ' + source.filename)
    db.add(original)
    db.flush()
    db.info.update(write_source='chat', ai_origin=True, source_message_id=original.id)
    authorize_intent(user, kind)
    check_proposal_access(db, user, kind, data)
    try:
        ticket, item = add_proposal(db, session, kind, data, original.id, provider='rules')
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    if photo is not None:
        _, photo_evidence, questions, notes = photo
        item.field_evidence = {**(item.field_evidence or {}), **photo_evidence}
        # The photo stays with the bill: it is the bill's attachment (receipt_ids), shown on the draft and kept with the
        # bill once approved, and it no longer waits in the Inbox as a loose file.
        source.status, source.ticket_id = bill_photo.RECEIPT_STATUS, ticket.id
        questions = questions + bill_photo.books_check(db, user, data, questions)
        text = bill_photo.summary(data, questions, notes, bill_photo.supplier_name(db, data))
        return enrich_chat_reply(db, user, _preview_reply(db, session, text, item=item, questions=questions))
    if evidence:
        item.field_evidence = {**(item.field_evidence or {}), 'finance_source': evidence}
    source.status, source.ticket_id = 'drafted', ticket.id
    text = ('I drafted a Books entry from the file. Check the details before approval.' if evidence else
            'I drafted filing this attachment in the project. If it is a bill, enter the details in Books for review.')
    return enrich_chat_reply(db, user, _preview_reply(db, session, text, item=item))


def _complete_chat_turn(v, user, db):
    reply=enrich_chat_reply(db,user,_chat_turn(v,user,db))
    if isinstance(reply,dict) and not reply.get('preview') and not reply.get('ask') and not reply.get('holding_item') and not reply.get('build_request'):
        from .projectchat import team_chat_offer   # only an offer: the person decides whether anything is posted
        offer=team_chat_offer(db,user,v.message)
        if offer:reply['team_chat_offer']=offer
    suggestions = next_questions(user, reply, v.message, db)
    if suggestions:
        reply['suggestions'] = suggestions
    if v.card_protocol == 'a2ui-v0.9.1' and reply.get('record_cards'):
        from .chat_cards import a2ui_messages

        messages = a2ui_messages(reply.pop('record_cards'), reply['message_id'])
        if messages:
            reply['a2ui'] = messages
    return reply

def _visible_parties(db,allowed,user=None):
    """Use the same approved project relationships as contact pickers and references."""
    from .party_access import visible_party_ids
    permitted=visible_party_ids(db,user,allowed)
    stmt=select(Party).where(Party.deleted_at.is_(None))
    if permitted is not None:stmt=stmt.where(Party.id.in_(permitted or [-1]))
    return [{'id':x.id,'name':x.name,'kind':x.kind,'phone':x.phone}for x in db.scalars(stmt)]


def _chat_query_reply(db, user, session, lookup):
    from . import chat_query

    try:
        result, snapshot = chat_query.query(db, user, lookup)
    except ValueError:
        return _preview_reply(db, session, chat_query.denied(lookup.get('language')))
    response = chat_query.answer(result, snapshot)
    return _preview_reply(db, session, response.pop('reply'), **response)


def _action_reply(db, session, action):
    from .chat_capabilities import CAPABILITIES
    from .chat_gaps import record_gap
    record_gap(db, action.get('gap'))
    books_report = action.get('clarify_books_report')
    if books_report in ('pnl', 'p&l', 'profit and loss', 'trial balance', 'balance sheet', 'gst',
                        'gst summary', 'gstr1', 'gstr-1', 'gstr3b', 'gstr-3b', 'tds', 'tds register'):
        session.pending = {'intent': 'chat_books_company', 'report': books_report,
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        db.commit()
    if action.get('clarify_party') is True:
        session.pending = {'intent': 'chat_ledger_party',
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        db.commit()
    clarification = action.get('clarify_ops')
    if isinstance(clarification, dict):
        allowed = {'project_budget_and_rates': {'project'}, 'books_project_accounting': {'project'}, 'time_workload_read': {'assignee', 'due_date'}}
        key, missing = clarification.get('action'), clarification.get('missing')
        if isinstance(key, str) and key in allowed and missing in allowed[key]:
            extra = clarification.get('fields') if isinstance(clarification.get('fields'), dict) else {}
            saved = {name: extra[name] for name in allowed[key] if isinstance(extra.get(name), str) and len(extra[name]) <= 200}
            session.pending = {'intent': 'chat_ops_read', 'action': key, 'missing': missing, 'fields': saved,
                               'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
            db.commit()
    said = action.get('clarify_receipt')
    if isinstance(said, dict):
        session.pending = {'intent': 'chat_receipt', 'fields': said,
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        db.commit()
    report = action.get('clarify_company')
    if action.get('clarify_project') is True:
        session.pending = {'intent': 'chat_ledger_project',
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        db.commit()
    bank = action.get('clarify_bank')
    if isinstance(bank, dict) and bank.get('report') == 'bank_book' and type(bank.get('company')) is int:
        session.pending = {'intent': 'chat_ledger_bank', 'company': bank['company'],
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        db.commit()
    account = action.get('clarify_account')
    if isinstance(account, dict) and type(account.get('company')) is int:
        session.pending = {'intent': 'chat_ledger_account', 'company': account['company'],
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        for key in ('start_date', 'end_date'):
            if isinstance(account.get(key), str) and len(account[key]) <= 20:
                session.pending[key] = account[key]
        db.commit()
    if report and any(key[1] == report and value['status'] == 'chat' for key, value in CAPABILITIES.items()):
        session.pending = {'intent': 'chat_ledger_company', 'report': report,
                           'expires': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()}
        extra = action.get('clarify_fields') or {}
        if report == 'bank_book' and isinstance(extra, dict) and isinstance(extra.get('bank'), str) and len(extra['bank']) <= 200:
            session.pending['bank'] = extra['bank']
        if report == 'general_ledger' and isinstance(extra, dict):
            for key in ('account', 'start_date', 'end_date'):
                if isinstance(extra.get(key), str) and len(extra[key]) <= 200:
                    session.pending[key] = extra[key]
        db.commit()
    from . import chat_query
    user = db.get(User, session.user_id)
    allowed = visible_project_ids(db, user)
    scope = chat_query.scope_key(user.role, chat_query.active_projects(db, allowed))
    return _preview_reply(db, session, action['text'], links=action.get('links'), questions=action.get('questions'), action_scope=scope)


def _chat_turn(v:ChatIn,user:User,db:Session):
    from . import ai_usage
    ai_usage.require_context()      # fail closed: a chat turn must say who it is for (the chat and connector entry points do)
    if v.attachment_ids:
        from .expense_images import validate_receipts

        try:
            validate_receipts(db, v.attachment_ids, user)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
    sid=v.session_id or str(uuid.uuid4())
    session=db.get(ChatSession,sid)
    new_session = session is None
    if session and session.user_id!=user.id:raise HTTPException(403,'This conversation belongs to another user')
    from . import chat_context
    try:
        mentioned = chat_context.resolve(db, user, v.mentions)
        on_screen = chat_context.open_on_screen(db, user, v.on_screen)
    except chat_context.NotFound as error:
        raise HTTPException(404, str(error)) from None
    regenerated = None
    if v.revision or v.revise_reply_id:
        if not session or not v.revision or not v.revise_reply_id or v.attachment_ids:
            raise HTTPException(422, 'Choose the last written exchange to try again.')
        old_user, old_reply = revision_target(db, session, v.revise_reply_id)
        db.info['chat_revision'] = (old_user.id, old_reply.id)
        if v.revision == 'regenerate':
            regenerated = old_user
            v = v.model_copy(update={'message': old_user.content})
    if not session:
        session=ChatSession(id=sid,user_id=user.id,pending=None);db.add(session);db.flush()
    msg=v.message.strip()
    if not msg:raise HTTPException(400,'Empty message')
    from .chat_actions import secret_reply
    refused=secret_reply(user,msg)
    if refused is not None:
        db.rollback()    # chat history is permanent and chained, so a message holding a secret is answered but never stored
        return {'session_id':sid,'reply':refused['text'],'pending':False,'changed':False,'links':refused['links']}
    allowed = visible_project_ids(db, user)
    memory_scope = pin_scope(db, session, user, allowed, new=new_session)
    from .providers import chosen_provider
    provider=chosen_provider(db)
    from . import chat_converse

    memory_words = None
    if regenerated is not None and session.memory_scope_hash != memory_scope:
        if regenerated.memory_words is None:
            raise HTTPException(409, 'Edit the message before trying again with your current project access.')
        memory_words = msg = regenerated.memory_words
    elif provider != 'demo' and chat_converse.enabled() and not session.memory_forgotten:
        from .project_parties import active_contacts

        visible = project_data(db, allowed, include_money=False)
        memory_words = redact_words(v.message, visible, _visible_parties(db, allowed, user),
                                    active_contacts(db, [project['id'] for project in visible]))
    if v.active_task_id is not None:
        active_task = db.get(Task, v.active_task_id)
        if not active_task or active_task.deleted_at or not can_access_task(db, user, active_task):
            raise HTTPException(404, 'Task not found')
        if v.project_id is None and active_task.project_id is not None:
            v.project_id = active_task.project_id
        if active_task.title.casefold() not in msg.casefold():
            msg = f'{msg} (regarding task "{active_task.title}" #{active_task.id})'
    if v.project_id is not None:
        # The scope strip: a message that names no project is understood as being about the project in view. The person may only
        # scope to a project they can access; the text saved with the conversation stays exactly what they typed.
        scoped=db.get(Project,v.project_id)
        if not scoped or scoped.deleted_at or not can_access_project(db,user,v.project_id):raise HTTPException(404,'Project not found')
        about_the_screen = on_screen and chat_context.POINTS_AT_IT.search(msg)
        if (not mentioned and not about_the_screen and not _PORTFOLIO_WIDE.search(msg) and not task_panel.SAYS_PERSONAL_TASK.search(msg)
                and not any(p['name'].casefold() in msg.casefold() for p in project_data(db, allowed, include_money=False))):
            msg=f'{msg} for {scoped.name}'
    original=ChatMessage(session_id=sid,user_id=user.id,speaker='user',content=v.message,memory_words=memory_words)
    db.add(original);db.flush()
    db.info.update(write_source='chat',ai_origin=True,source_message_id=original.id)
    # v0.6.2: no ticket is created up front. A ticket appears only when the chat
    # actually proposes something (add_proposal) or parks new information
    # (new_types.intake). Plain questions no longer fill the inbox with empty drafts.
    db.commit()
    pending_read = session.pending
    from .chat_gaps import GAP_QUESTION, weekly_summary
    if GAP_QUESTION.fullmatch(msg):
        return _preview_reply(db, session, weekly_summary(db, user))
    which = chat_converse.which_new_reply(v.message) if not session.pending else ''
    if which:
        return _preview_reply(db, session, which)
    if not v.attachment_ids and not session.pending:
        from .project_question import answer as project_answer
        project_money = project_answer(db, user, msg)
        if project_money:
            return _preview_reply(db, session, project_money['text'], links=project_money['links'])
        from .cost_question import answer as cost_answer
        cost = cost_answer(db, user, msg)
        if cost:
            return _preview_reply(db, session, cost)
    from . import agent_chat, ai_turns, chat_prompt_scope
    interactive = agent_chat.agent_first(provider)
    # A question about an attached file is answered from its text. Anything else sent with a file makes a draft below.
    file_ids = v.attachment_ids if chat_context.asks_about_file(msg) else []
    if not v.attachment_ids and interactive and chat_prompt_scope.follows_a_file(msg):
        file_ids = chat_context.recent_file_ids(db, user, sid)
    agent_asked = False
    if (agent_chat.drafts_enabled() and (agent_chat.enabled(provider, msg) or file_ids) and (file_ids or not v.attachment_ids)
            and msg.casefold() not in _OLD_FLOW_WORDS
            and not chat_converse.bare_create_intent(original.content)   # "new supplier": the draft below asks, without an AI call
            and not _answers_a_draft_question(session, msg)
            and (interactive or not session.pending)):
        # STUDIOOS_AGENT_DRAFTS=true: the agent is asked first. The older matchers below stay as the fallback when no
        # model key is set, for attachments, and while an older question is waiting for its answer.
        agent_asked = True
        try:
            files = chat_context.files_note(*chat_context.file_text(db, user, file_ids)) if file_ids else ''
        except ValueError:          # an earlier file that is gone since; the question is still answered
            files = ''
        agent_reply = _agent_reply(db, user, msg, provider, session, original.id, memory_scope, mentioned, files, on_screen)
        if agent_reply is not None:
            agent_text, agent_blocks, agent_item, agent_extra = agent_reply
            reply = _preview_reply(db, session, agent_text, blocks=agent_blocks, item=agent_item, **agent_extra)
            return {**reply, 'read_files': True} if v.attachment_ids else reply      # the files were for reading, not for a draft
    from .chat_actions import is_action_message
    if (isinstance(pending_read, dict) and pending_read.get('intent') in {
            'chat_books_company', 'chat_ledger_company', 'chat_ledger_party', 'chat_ledger_project',
            'chat_ledger_account', 'chat_ledger_bank', 'chat_ops_read', 'chat_receipt'} and is_action_message(msg)):
        session.pending = None
        db.commit()
        pending_read = None
    if pending_read and pending_read.get('intent') == 'chat_receipt':
        from .chat_actions import receipt_from_number
        active_receipt = _still_asking(pending_read)
        session.pending = None
        db.commit()
        reply = receipt_from_number(db, user, pending_read.get('fields') or {}, v.message.strip(), original.id) if active_receipt else None
        if isinstance(reply, dict):
            return _action_reply(db, session, reply)
        if reply is not None:
            kind, data, questions, said = reply
            authorize_intent(user, kind)
            check_proposal_access(db, user, kind, data)
            try:
                _, item = add_proposal(db, session, kind, data, original.id, provider='rules')
            except ValueError as error:
                db.rollback()
                return _preview_reply(db, session, str(error))
            db.commit()
            return _preview_reply(db, session, said, item=item)
    if pending_read and pending_read.get('intent') == 'chat_books_company':
        from .chat_actions import run_ai_action
        from .chat_capabilities import parse_report_request
        active = _still_asking(pending_read)
        report = pending_read.get('report')
        session.pending = None
        db.commit()
        if active and isinstance(report, str) and not parse_report_request(msg):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Company selection cancelled.')
            return _action_reply(db, session, run_ai_action(db, user, 'books_reports',
                                 {'report': report, 'company': msg}, original.id))
    if pending_read and pending_read.get('intent') == 'chat_ledger_party':
        from .chat_actions import run_ai_action
        from .chat_capabilities import parse_report_request
        try:
            active_party = datetime.fromisoformat(pending_read['expires']) > datetime.now(timezone.utc)
        except (KeyError, ValueError, TypeError):
            active_party = False
        session.pending = None
        db.commit()
        if active_party and not parse_report_request(msg):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Contact selection cancelled.')
            return _action_reply(db, session, run_ai_action(db, user, 'books_ledger_query',
                                 {'report': 'parties', 'party': msg}, original.id))
    if pending_read and pending_read.get('intent') == 'chat_ops_read':
        from .chat_actions import OPS_READ_Q, PROJECT_MONEY_Q, run_ai_action
        from .chat_capabilities import parse_report_request
        try:
            active_ops = datetime.fromisoformat(pending_read['expires']) > datetime.now(timezone.utc)
        except (KeyError, ValueError, TypeError):
            active_ops = False
        allowed = {'project_budget_and_rates': {'project'}, 'books_project_accounting': {'project'}, 'time_workload_read': {'assignee', 'due_date'}}
        action_key, missing = pending_read.get('action'), pending_read.get('missing')
        session.pending = None
        db.commit()
        if active_ops and isinstance(action_key, str) and action_key in allowed and missing in allowed[action_key] and not (OPS_READ_Q.fullmatch(msg) or PROJECT_MONEY_Q.fullmatch(msg) or parse_report_request(msg)):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Selection cancelled.')
            saved = pending_read.get('fields') if isinstance(pending_read.get('fields'), dict) else {}
            values = {name: saved[name] for name in allowed[action_key] if isinstance(saved.get(name), str) and len(saved[name]) <= 200}
            values[missing] = msg[:200]
            return _action_reply(db, session, run_ai_action(db, user, action_key, values, original.id))
    if pending_read and pending_read.get('intent') == 'chat_ledger_project':
        from .chat_capabilities import parse_report_request
        from .chat_actions import run_ai_action
        try:
            active_project = datetime.fromisoformat(pending_read['expires']) > datetime.now(timezone.utc)
        except (KeyError, ValueError, TypeError):
            active_project = False
        session.pending = None
        db.commit()
        if active_project and not parse_report_request(msg):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Project selection cancelled.')
            return _action_reply(db, session, run_ai_action(db, user, 'ledger_reports',
                                 {'report': 'project_costs', 'project': msg}, original.id))
    if pending_read and pending_read.get('intent') == 'chat_ledger_account':
        from .chat_capabilities import parse_report_request
        from .chat_actions import run_ai_action
        try:
            active_account = datetime.fromisoformat(pending_read['expires']) > datetime.now(timezone.utc)
        except (KeyError, ValueError, TypeError):
            active_account = False
        company_id = pending_read.get('company')
        session.pending = None
        db.commit()
        if active_account and type(company_id) is int and not parse_report_request(msg):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Account selection cancelled.')
            fields = {'report': 'general_ledger', 'company': company_id, 'account': msg}
            for key in ('start_date', 'end_date'):
                if isinstance(pending_read.get(key), str) and len(pending_read[key]) <= 20:
                    fields[key] = pending_read[key]
            return _action_reply(db, session, run_ai_action(db, user, 'ledger_reports', fields, original.id))
    if pending_read and pending_read.get('intent') == 'chat_ledger_bank':
        from .chat_capabilities import parse_report_request
        from .chat_actions import run_ai_action
        try:
            active_bank = datetime.fromisoformat(pending_read['expires']) > datetime.now(timezone.utc)
        except (KeyError, ValueError, TypeError):
            active_bank = False
        company_id = pending_read.get('company')
        session.pending = None
        db.commit()
        if active_bank and type(company_id) is int and not parse_report_request(msg):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Bank selection cancelled.')
            result = run_ai_action(db, user, 'books_ledger_query',
                                   {'report': 'bank_book', 'company': company_id, 'bank': msg}, original.id)
            return _action_reply(db, session, result)
    if pending_read and pending_read.get('intent') == 'chat_ledger_company':
        from .chat_capabilities import CAPABILITIES, parse_report_request
        from .chat_actions import run_ai_action
        try:
            active = datetime.fromisoformat(pending_read['expires']) > datetime.now(timezone.utc)
        except (KeyError, ValueError, TypeError):
            active = False
        report = pending_read.get('report')
        session.pending = None
        db.commit()
        choices = [key for key, capability in CAPABILITIES.items()
                   if key[0] in ('books_ledger_query', 'ledger_reports')
                   and key[1] == report and capability['status'] == 'chat']
        if active and len(choices) == 1 and not parse_report_request(msg):
            if msg.casefold() in ('cancel', 'discard', 'stop'):
                return _preview_reply(db, session, 'Company selection cancelled.')
            key = choices[0][0]
            fields = {'report': report, 'company': msg}
            if report == 'bank_book' and isinstance(pending_read.get('bank'), str) and len(pending_read['bank']) <= 200:
                fields['bank'] = pending_read['bank']
            if report == 'general_ledger':
                for field in ('account', 'start_date', 'end_date'):
                    if isinstance(pending_read.get(field), str) and len(pending_read[field]) <= 200:
                        fields[field] = pending_read[field]
            answer = run_ai_action(db, user, key, fields, original.id)
            if 'could not find' in answer['text'].lower():
                answer['clarify_company'] = report
                if 'bank' in fields:
                    answer['clarify_fields'] = {'bank': fields['bank']}
                if report == 'general_ledger':
                    answer['clarify_fields'] = {field: fields[field] for field in ('account', 'start_date', 'end_date') if field in fields}
            return _action_reply(db, session, answer)
    if v.attachment_ids:
        db.info['chat_receipts'] = (original.id, v.attachment_ids)
    rule = form_fields.parse_rule_request(v.message)
    if rule is not None:
        authorize_intent(user, form_fields.RULE_TYPE)
        try:
            form_fields.validate_rule(db, rule)
            _, item = add_proposal(db, session, form_fields.RULE_TYPE, rule, original.id, provider='rules')
            db.commit()
        except ValueError as error:
            db.rollback()
            return _preview_reply(db, session, str(error))
        return _preview_reply(db, session, 'Form change drafted. The field changes after approval.', item=item)
    # Stage A: explicit new-information requests are quarantined before model
    # parsing. Existing types are checked against the complete schema catalog.
    from .new_types import should_route_to_inbox, intake as park_new_type, public_inbox
    # v0.9.14: a money sentence for a company with a chart of accounts becomes a journal draft.
    if not session.pending:
        from . import chat_query
        supplier_query = chat_query.largest_supplier_request(msg)
        if supplier_query:
            if user.role not in FINANCE_READ:
                from .chat_gaps import record_gap
                record_gap(db, {'reason': 'access_denied', 'action': 'books_ledger_query', 'report': 'parties'})
                return _preview_reply(db, session, 'Your role does not include viewing supplier balances. Ask the Admin or accounts.')
            try:
                result, snapshot = chat_query.query(db, user, supplier_query)
            except ValueError:
                return _preview_reply(db, session, 'I cannot complete that lookup. Open Books and cash to review supplier balances.',
                                      links=[{'label': 'Open Books and cash', 'view': 'books', 'kind': 'screen'}] if user.role in BOOKS_ROLES else [])
            if not result['matched']:
                return _preview_reply(db, session, 'No outstanding supplier bills were found.')
            snapshot['text_lookup'] = True
            return _preview_reply(db, session, 'One supplier with the highest total outstanding on posted bills across companies:\n' + chat_query.reply(result), query_scope=snapshot)
        from .project_parties import answer_contacts

        contact_answer = answer_contacts(db, user, msg)
        if contact_answer is not None:
            return _preview_reply(db, session, contact_answer)
        from .chat_new_party import unknown_vendor

        vendor_name = unknown_vendor(db, msg)
        if vendor_name and user.role in INTENT_RULES['create_vendor'][0]:
            authorize_intent(user, 'create_vendor')
            _, item = add_proposal(db, session, 'create_vendor', {'name': vendor_name}, original.id, provider='rules')
            db.commit()
            return _preview_reply(db, session, f'{vendor_name} is not in your vendors yet, so I drafted the vendor first. '
                                  'Add their details and approve it. Then start a new chat and send your purchase again.', item=item)
        from .books_chat import supplier_document_draft

        supplier_draft = supplier_document_draft(db, user, msg, original.id)
        if supplier_draft is not None:
            kind, data, questions = supplier_draft
            if kind is None:
                return _preview_reply(db, session, questions[0], questions=questions)
            authorize_intent(user, kind)
            check_proposal_access(db, user, kind, data)
            try:
                _, item = add_proposal(db, session, kind, data, original.id, provider='rules')
            except ValueError as error:
                db.rollback()
                return _preview_reply(db, session, str(error))
            if kind == 'finance_correct_expense':
                item.flags = [*(item.flags or []), 'modifies_committed_record']
            db.commit()
            text = ('Review the original and corrected amounts. Approval reverses the original expense and posts the replacement.'
                    if kind == 'finance_correct_expense' else 'Draft ready for review. Nothing has been posted.')
            return _preview_reply(db, session, text, item=item, questions=questions)
        from . import chat_query
        if chat_query.enabled() and not v.attachment_ids:
            lookup = (chat_query.my_tasks(v.message, scoped.name if v.project_id is not None else None)
                      or (chat_query.simple_request(v.message) if v.project_id is None else None))
            if lookup:
                return _chat_query_reply(db, user, session, lookup)
        from .chat_actions import chat_action_reply
        action=chat_action_reply(db,user,msg,original.id)
        if isinstance(action,dict):
            return _action_reply(db, session, action)
        if action is not None:
            kind,data,questions,said=action
            authorize_intent(user,kind)
            check_proposal_access(db,user,kind,data)
            try:
                _,item=add_proposal(db,session,kind,data,original.id,provider='rules')
            except ValueError as error:
                db.rollback()
                return _preview_reply(db,session,str(error))
            db.commit()
            return _preview_reply(db,session,said,item=item)
        from . import chart_card
        drafted=chart_card.chat_turn(db,session,user,original,msg)
        if drafted is not None:
            if drafted.get('reply_only'):return _preview_reply(db,session,drafted['reply_only'])
            return _preview_reply(db,session,drafted['text'],item=drafted['item'])
        from .chat_actions import loose_payment_reply
        loose=loose_payment_reply(db,user,msg,original.id)
        if isinstance(loose,dict):
            return _action_reply(db,session,loose)
        if loose is not None:
            kind,data,questions,said=loose
            authorize_intent(user,kind)
            check_proposal_access(db,user,kind,data)
            try:
                _,item=add_proposal(db,session,kind,data,original.id,provider='rules')
            except ValueError as error:
                db.rollback()
                return _preview_reply(db,session,ask_after_draft_problem(error))
            db.commit()
            return _preview_reply(db,session,said,item=item)
        # v0.10.0: a short reply fills the next detail an open draft of a universal type still needs.
        from . import graph_card
        if rtypes.match_active_type(db,msg) is None:
            answered=graph_card.chat_turn(db,session,user,original,msg)
            if answered is not None:return _preview_reply(db,session,answered['text'],item=answered['item'])
    if should_route_to_inbox(msg):
        parked=park_new_type(db,session,user,original,original.content)
        db.commit()
        result=public_inbox(db,parked)
        reply=_preview_reply(db,session,_parked_text(db,user,parked,result))
        reply['holding_item']=result
        reply['questions']=[]   # v0.9.0: answered on the build-request card instead
        return reply
    # v0.9.0: information for a record type that has been built goes straight to a draft.
    built=rtypes.match_active_type(db,msg)
    if built is not None:
        if built.key in ('sop', 'sop_step'):
            from .views_core import sop_step_handoff
            handoff = sop_step_handoff(msg)
            if handoff:
                return _preview_reply(db,session,handoff)
        if re.match(r'^\s*(?:show|list|view|see|how many)\b',msg,re.I):
            return _preview_reply(db,session,_records_text(db,user,built))
        if not (session.pending or _open_draft(db,session)):
            from . import graph_card
            from .views_core import asks_about_records
            if asks_about_records(msg):      # "What issues are open at ...?" is answered, never drafted as a new issue
                return _preview_reply(db,session,_answer_about_records(db,user,built,msg))
            if graph_card.is_universal(built):
                # v0.10.0: records of runtime and pack types are drafted from the sentence too.
                if user.role=='viewer':return _preview_reply(db,session,'Viewers can look things up but cannot add records.')
                item=graph_card.draft(db,session,user,original,built,msg)
                return _preview_reply(db,session,graph_card.summary(db,user,item),item=item)
            return _draft_record(db,session,user,original,built)
    # v0.9.2 (audit N-03): "Tiling at Mehta Villa is 60% done" updates the actual task.
    if not (session.pending or _open_draft(db,session)):
        progressed=_task_progress(db,session,user,original,msg)
        if progressed:return progressed
    edited=_update_preview_from_chat(db,session,user,msg,original)
    if edited:return edited
    pending=session.pending
    if pending:
        if pending.get('intent') in RETIRED_TRACKER_KINDS:
            session.pending = None
            db.commit()
            return _preview_reply(db, session, BOOKS_ENTRY_MESSAGE)
        if msg.casefold() in ('cancel','discard','stop'):
            session.pending=None;db.commit()
            return _preview_reply(db,session,'Clarification cancelled. Draft ticket remains uncommitted.')
        if msg.casefold() in ('confirm','yes','approve','save'):
            return _preview_reply(db,session,'Chat cannot approve or commit. Use the Ticket Inbox.',pending=True)
        data=incorporate_reply(pending['data'],pending['missing'],msg,db,user)
        check_proposal_access(db,user,pending['intent'],data)
        item=db.get(ApprovalTicketItem,pending.get('item_id')) if pending.get('item_id') else None
        if item:
            _lock_chat_draft(db,item)
            if item.status in ('approved','rejected'):raise HTTPException(409,'Reviewed ticket item cannot be changed through chat')
            if item.after_data!=data:item.last_edited_by=user.id
            item.after_data=data
            evidence=dict(item.field_evidence or {})
            for k,v in data.items():
                if v!=pending['data'].get(k):
                    evidence[k]={'marker':'sourced','source_words':msg,'message_id':original.id}
            item.field_evidence=evidence;item.flags=review_flags(db,item.item_type,data)
            db.commit()
        missing=ask_missing(pending['intent'],data,db)
        if missing:
            session.pending={**pending,'data':data,'missing':missing[0]}
            db.commit()
            return _preview_reply(db,session,missing[1],item=item,pending=True,question=missing[0])
        session.pending=None;db.commit()
        return _preview_reply(db,session,'Draft updated. No business record changed. Review the ticket preview.',item=item)
    # Older free-text turns cannot be rescoped when staff lose project or money access.
    finance = user.role in FINANCE_READ
    costs, budget_lines = [], []
    if finance:
        from .db import FinanceExpense, FinanceReversal

        expenses = select(FinanceExpense, Party.name).outerjoin(Party, Party.id == FinanceExpense.vendor_id).where(
            ~select(FinanceReversal.id).where(FinanceReversal.original_journal_id == FinanceExpense.journal_id).exists(),
        )
        budget_query = select(Project.name, FlexibleRecord.data).join(
            FlexibleRecord, FlexibleRecord.project_id == Project.id,
        ).where(Project.deleted_at.is_(None), FlexibleRecord.record_type == 'category_budget',
                FlexibleRecord.deleted_at.is_(None))
        if allowed is not None:
            expenses = expenses.where(FinanceExpense.project_id.in_(allowed))
            budget_query = budget_query.where(Project.id.in_(allowed))
        costs = [{'id': row.id, 'vendor': name or row.no_vendor_name or '', 'title': row.note,
                  'amount_paise': row.amount_paise} for row, name in db.execute(expenses)]
        from .db import FinanceExpenseCategory
        cat_names = {c.id: c.name for c in db.scalars(select(FinanceExpenseCategory))}
        budget_lines = [{'project': name,
                         'category': cat_names.get(data.get('category_id')) or data.get('category'),
                         'budget_paise': data.get('budget_paise')}
                        for name, data in db.execute(budget_query)]
    try:
        from .ontology_context import build_ai_context
        from .project_parties import active_contacts

        projects = project_data(db, allowed, include_money=finance)
        contacts = {project['id']: [] for project in projects}
        for link, party in active_contacts(db, contacts):
            contacts[link.project_id].append({'name': party.name, 'role': link.role})
        for project in projects:
            if contacts[project['id']]:
                project['contacts'] = contacts[project['id']]
        from .sorting_core import site_status_note

        note = site_status_note(original.content)
        bare_create = chat_converse.bare_create_intent(original.content)
        if note:
            named = [project['name'] for project in projects if project['name'].casefold() in msg.casefold()]
            extracted = {'intent': 'site_update', 'data': {'project': named[0] if len(named) == 1 else None, 'note': note}}
        elif bare_create:
            # "new supplier", "open vendor form": start that draft at once and ask for its details, with no AI call.
            extracted = {'intent': bare_create, 'data': {}}
        else:
            from . import agent_chat
            if not agent_asked and agent_chat.enabled(provider, msg) and not v.attachment_ids:   # one that just failed is not asked twice
                agent_reply = _agent_reply(db, user, msg, provider, session, original.id, memory_scope)
                if agent_reply is not None:
                    agent_text, agent_blocks, agent_item, agent_extra = agent_reply
                    return _preview_reply(db, session, agent_text, blocks=agent_blocks, item=agent_item, **agent_extra)
            ontology = build_ai_context(db, user, allowed)
            records = chat_converse.records_for(db, user, allowed) if provider != 'demo' and chat_converse.enabled() else None
            lookup_options = {}
            context = None
            if records is not None:
                context = context_for_model(db, session, user.id, memory_scope,
                                            exclude=(original.id, *db.info.get('chat_revision', ())))
                lookup_options = {'lookup_identity': (user.id, user.role),
                                  'lookup_projects': None if allowed is None else sorted(allowed)}
            selected_model = model_for(db, provider, msg, has_attachment=bool(v.attachment_ids))
            if selected_model:
                lookup_options['model_override'] = selected_model
            extracted = extract(msg, projects, provider, records=records,
                                context=context,
                                parties=_visible_parties(db, allowed, user), costs=costs, budget_lines=budget_lines,
                                ontology=ontology, **lookup_options)
    except Exception as error:
        from .ai_gateway import GatewayRefused
        from .providers import friendly_ai_error
        from .chat_gaps import record_gap
        reason = ('ai_off' if error.outcome == 'off' else 'model_refused') if isinstance(error, GatewayRefused) else 'provider_error'
        record_gap(db, {'reason': reason})
        from_books = _books_without_ai(db, user, session, msg, original.id)
        if from_books is not None:
            return from_books
        return _preview_reply(db,session,f'AI provider error: {friendly_ai_error(error)} No business record changed.')
    intent=extracted.get('intent','unknown')
    if intent == 'answer':
        from . import chat_converse
        if not chat_converse.enabled():
            from .chat_gaps import record_gap
            record_gap(db, {'reason': 'ai_off'})
            return _preview_reply(db, session, 'I could not turn that into a StudioOS action. Free-form AI answers are turned off. No business record changed.')
        if 'query_scope' in extracted:
            return _preview_reply(db, session, extracted['reply'], query_scope=extracted['query_scope'],
                                  record_cards=extracted.get('record_cards'), record_summary=extracted.get('record_summary'),
                                  approval_id=extracted.get('approval_id'))
        bare = chat_converse.bare_create_intent(original.content)
        if bare and not extracted.get('items'):
            # "create a project" with no details: start the draft and let StudioOS ask for the missing details.
            extracted = {'intent': bare, 'data': {}}
            intent = bare
        else:
            if extracted.get('figures'):
                return _preview_reply(db, session, extracted['reply'], figures=extracted['figures'], links=extracted.get('links'))
            return _preview_reply(db, session, chat_converse.clean_reply(str(extracted.get('reply') or '')) + chat_converse.NOTE,
                                  links=extracted.get('links'))
    rerouted = None
    if intent == 'record_payment':
        from .books_chat import as_expense
        extracted = as_expense(db, extracted, original.content)
        intent = extracted['intent']
    if intent == 'record_payment' and not extracted.get('action') and not extracted.get('items'):
        # The AI picked the retired tracker payment. Today's flow asks for any missing detail instead of refusing.
        from .chat_actions import retired_payment_reply
        rerouted = retired_payment_reply(db, user, extracted.get('data'), original.content, original.id)
        extracted = {**extracted, 'intent': 'chat_action', 'action': 'record_client_receipt'}
        intent = 'chat_action'
    elif intent in RETIRED_TRACKER_KINDS and intent != 'record_cost' and not extracted.get('items'):
        return _preview_reply(db, session, ASK_MONEY_KIND)
    if intent == 'chat_action' or extracted.get('action'):
        from .chat_actions import run_ai_action
        from . import chat_query
        from .chat_structured_drafts import TICKET_KINDS

        if (chat_query.enabled() and extracted.get('action') == 'approvals_manager_review'
                and user.role in ('admin', 'manager')):
            fields = extracted.get('fields') or {}
            ticket_id = fields.get('ticket_id') if isinstance(fields, dict) else None
            if ticket_id is not None and (type(ticket_id) is not int or not 1 <= ticket_id < 10**18):
                return _preview_reply(db, session, 'Enter a valid change request number.')
            lookup = chat_query.simple_request(f'Review ticket #{ticket_id}' if ticket_id is not None else 'Waiting approvals')
            return _chat_query_reply(db, user, session, lookup)

        ai_action = rerouted if rerouted is not None else run_ai_action(
            db, user, extracted.get('action') or '',
            extracted.get('fields') if isinstance(extracted.get('fields'), dict) else (extracted.get('data') or {}),
            original.id,
        )
        if isinstance(ai_action, dict):
            return _action_reply(db, session, ai_action)
        kind, data, questions, said = ai_action
        site_expense = (extracted.get('action') == 'site_expense_draft' and kind == 'finance_expense'
                        and data.get('site_expense') is True)
        if not site_expense:
            authorize_intent(user, kind)
        check_proposal_access(db, user, kind, data)
        try:
            ticket, item = add_proposal(db, session, kind, data, original.id, provider=provider)
            structured = chat_query.enabled() and (
                site_expense or kind in TICKET_KINDS
                or extracted.get('action') in ('draft_recurring_entry', 'record_client_receipt')
            )
            if structured:
                validate_item(db, item)
        except ValueError as error:
            db.rollback()
            return _preview_reply(db, session, str(error))
        db.commit()
        return _preview_reply(db, session, said, item=item, questions=questions,
                              approval_id=ticket.id if structured else None)
    if intent=='generic_record' and len(extracted.get('items') or [None])==1:
        # The AI was shown the approved record types (ontology_context). When it names one, draft THAT type through the
        # same path as a message that names it ("Snag at ..."): the type's own reader, its lists and its checks.
        # Before this, a correct answer such as 'work_issue' was parked as a brand-new kind of record.
        from . import graph_card
        from . import note_routes
        asked=(extracted.get('data') or {}).get('record_type')
        named=graph_card.named_type(db,asked) or note_routes.defect_target(db,asked)   # D1: defects are Work issues
        if named is not None:
            if user.role=='viewer':return _preview_reply(db,session,'Viewers can look things up but cannot add records.')
            item=graph_card.draft(db,session,user,original,named,msg)
            return _preview_reply(db,session,graph_card.summary(db,user,item),item=item)
    from .new_types import unmatched_business_information
    if unmatched_business_information(intent,extracted.get('data') or {},original.content,db):
        parked=park_new_type(db,session,user,original,original.content)
        db.commit()
        result=public_inbox(db,parked)
        reply=_preview_reply(db,session,_parked_text(db,user,parked,result))
        reply['holding_item']=result
        reply['questions']=[]
        return reply
    from .chat_forms import keep_what_was_said
    extracted=keep_what_was_said(intent,extracted,original.content)
    questions=list(extracted.get('questions') or [])
    data=sanitize_ai_data(intent,extracted.get('data',{}))
    try:
        authorize_intent(user,intent)
    except HTTPException as error:
        if error.status_code != 403:
            raise
        return _preview_reply(db, session, plain_refusal(error))
    if intent == 'query_budget':
        from .chat_figures import calculate
        from .mcp_protocol import ToolError

        project = extracted.get('data', {}).get('project')
        if not isinstance(project, str) or not project.strip():
            project = project_match(msg, projects)
        try:
            result = calculate(db, user, {'kind': 'budget', 'project': project})
        except ToolError:
            return _preview_reply(db, session, 'No matching projects or budgets found.')
        return _preview_reply(db, session, result.sentence(), figures=[result.card()])
    if intent not in ITEM_TYPES:
        response=_preview_reply(db,session,handle_query(intent,data,db,user))
        if questions:response['questions']=questions
        if extracted.get('flags'):response['flags']=extracted['flags']
        return response
    definitions=extracted.get('items') or [{'intent':intent,'data':data}]
    created=[]
    new_clients=[]
    try:
        for position, proposal in enumerate(definitions):
            kind=proposal.get('intent',intent)
            details=sanitize_ai_data(kind,proposal.get('data',{}))
            if kind == 'create_project' and details.get('amount_paise') == 0:
                details.pop('amount_paise')   # the reader sends 0 when no budget was said: that means not decided
            if kind == 'create_task':
                details = task_panel.settle_personal_task(details, user, original.content if len(definitions) == 1 else '')
            authorize_intent(user,kind,details)
            check_proposal_access(db,user,kind,details)
            if kind == 'generic_record':
                from . import graph_card, note_routes
                target=note_routes.defect_target(db,details.get('record_type'))
                if target is not None:   # D1: a defect found inside a longer message is a Work issue too
                    if user.role=='viewer':raise ValueError('Viewers can look things up but cannot add records.')
                    created.append(graph_card.draft(db,session,user,original,target,
                                                    note_routes.defect_message(details.get('project'),details.get('data'))))
                    continue
            if kind == 'record_cost':
                from .books_chat import purchase_draft

                category_said = bool(details.get('category'))
                said_details = details
                kind, details, missing_purchase = purchase_draft(db, user, details, msg, original.id, position)
                questions.extend(q for q in missing_purchase if q != 'project' or not any(
                    ' or ' in question for question in questions
                ))
            if kind == 'create_project':
                new_client = _draft_new_client_first(db, user, session, details, original.id, provider)
                if new_client:
                    new_clients.append(new_client)
            ticket,item=add_proposal(db,session,kind,details,original.id,provider=provider)
            if proposal.get('intent',intent) == 'record_cost' and kind == 'finance_expense':
                from .books_chat import suggest_usual

                if 'paid_through_id' in suggest_usual(db, user, item, msg, category_said=category_said):
                    questions = [q for q in questions if q != 'payment_mode']
                from .books_chat import new_payee
                if item.after_data.get('vendor_id') is None and new_payee(db, said_details.get('vendor')):
                    known = (item.field_evidence or {}).get('vendor_id') or {'marker': 'missing', 'source_words': None}
                    item.field_evidence = {**(item.field_evidence or {}),
                                           'vendor_id': {**known, 'payee': ' '.join(said_details['vendor'].split())[:120]}}
            unsure_day = proposal.get('unsure_day') or extracted.get('unsure_day')
            if unsure_day and (item.after_data or {}).get(unsure_day):
                item.field_evidence = {**(item.field_evidence or {}), unsure_day: {'marker': 'guessed', 'source_words': 'kal'}}
            if kind=='generic_record':
                from . import note_routes
                warning=note_routes.books_flag(db,details)
                if warning:item.flags=list(dict.fromkeys((item.flags or [])+[warning]))
            if extracted.get('flags'):
                item.flags=list(dict.fromkeys((item.flags or [])+list(extracted['flags'])))
            created.append(item)
    except ValueError as error:
        db.rollback()
        return _preview_reply(db, session, ask_after_draft_problem(error))
    except HTTPException as error:
        if error.status_code != 403:
            raise
        db.rollback()
        return _preview_reply(db, session, plain_refusal(error))
    # For an incomplete item, keep an item visible; follow-ups edit its DRAFT fields.
    missing=ask_missing(created[0].item_type,created[0].after_data,db) if len(created)==1 else None
    if missing and not questions:questions=[missing[0]]
    if missing and len(created)==1:
        session.pending={'intent':intent,'data':created[0].after_data,'missing':missing[0],
                         'item_id':created[0].id,'source_message_id':original.id}
    db.commit()
    raised = [f.casefold() for item in created for f in (item.flags or [])]
    # M17: a repeated contact is not a repeated payment. Its buttons sent "Yes, this is a new payment", which
    # started a payment; the draft card already offers review and Discard.
    same_contact = any(f.startswith(('possible_duplicate_client', 'possible_duplicate_vendor')) for f in raised)
    if any('possible_duplicate' in f and not f.startswith(('possible_duplicate_client', 'possible_duplicate_vendor')) for f in raised):
        questions.append('is_this_a_new_payment')
    text = missing[1] if missing else 'Draft preview ready. No business record was saved.'
    if same_contact and not missing:
        text = ('This may already be in your contacts. Check the note on the draft below, or press Discard if it is '
                'the same one. Nothing is saved until you approve it.')
    if new_clients:
        text = (f"{', '.join(new_clients)} is not in your contacts yet, so I drafted the client first. "
                'Check the client details, then approve the client and the project together. ' + text)
    return _preview_reply(db,session,text,
             item=created[0],pending=bool(missing),questions=list(dict.fromkeys(questions)))

# ---- v0.9.0 record types and the waiting area ---------------------------------
def _parked_text(db,user,parked,result):
    decision=(result.get('match_review') or {}).get('decision')
    request=rtypes.build_request_for(db,user,parked)
    if request and decision=='new_type':
        return (f"I don't have a place to store this yet, so it's kept safely in the waiting area. "
                f"Below is what a new **{request['title']}** record could look like. Answer the questions to shape it; "
                f"the Admin approves the build. Nothing is lost while it waits.")
    if request:
        return (f"This is the same kind of information as an earlier request, **{request['title']}**. "
                f"I've added it to that waiting list ({request['entries']} waiting). It will be offered for saving once that is built.")
    if decision in ('existing_fit','partial_fit'):
        return "This looks like it fits something StudioOS already stores. I've kept it in the waiting area so the Admin can place it; nothing was saved."
    return "I've kept this safely in the waiting area for the Admin to review. Nothing was saved and nothing was changed."

PROGRESS_PERCENT=re.compile(r'\b(\d{1,3})\s*%\s*(?:done|complete|completed|finished|over)\b',re.I)
PROGRESS_DONE=re.compile(r'\b(?:is|are|has been|have been)\s+(?:fully\s+)?(?:done|complete|completed|finished)\b',re.I)
_TASK_STOP={'at','in','for','the','a','an','is','are','of','on','to','and','work','works','done','complete','completed',
            'finished','has','have','been','fully','now','today','site','percent','over','project'}

def _stem(w):
    w=w.casefold()
    for suffix in ('ing','ings','es','s'):
        if len(w)>len(suffix)+3 and w.endswith(suffix):return w[:-len(suffix)]
    return w

def _task_progress(db,session,user,original,msg):
    """Progress on existing work -> a before/after update of the matching task (a ticket).
    One match: drafted. Several: asks which. None: returns None and the message is kept
    as a progress note instead, clearly labelled as not changing the task list."""
    pct_m=PROGRESS_PERCENT.search(msg)
    if pct_m:pct=int(pct_m.group(1))
    elif PROGRESS_DONE.search(msg):pct=100
    else:return None
    if not 0<=pct<=100:return None
    if user.role not in ('admin','manager','architect','site_engineer'):return None   # v0.9.5: site engineers too (F20)
    allowed=visible_project_ids(db,user)
    projects=[p for p in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all() if allowed is None or p.id in allowed]
    project=next((p for p in sorted(projects,key=lambda p:-len(p.name)) if p.name.casefold() in msg.casefold()),None)
    references=re.findall(r'\btask\s*#\s*(\d+)\b',msg,re.I)
    words=set()
    if references:
        if len(set(references))!=1 or len(references[0])>19 or not 0<int(references[0])<=9223372036854775807:
            return _preview_reply(db,session,'Please name one task reference to update. Nothing changed.')
        statement=select(Task).where(Task.id==int(references[0]),Task.deleted_at.is_(None),Task.status.notin_(CLOSED_TASK_STATUSES))
        if allowed is not None:statement=statement.where(Task.project_id.in_(allowed or {-1}))
        t=db.scalar(statement)
        target=next((p for p in projects if t and p.id==t.project_id),None)
        if not t or not target or (project is not None and project.id!=target.id):
            return _preview_reply(db,session,'That open task is not available in this project. Nothing changed.')
        if project is None and re.search(r'\b(?:at|for|in)\b',msg,re.I):
            return _preview_reply(db,session,'Please check the project name for that task reference. Nothing changed.')
        project=target
    else:
        if project is None:return None
        rest=msg.casefold().replace(project.name.casefold(),' ')
        words={_stem(w) for w in re.findall(r'[a-z]+',rest) if w not in _TASK_STOP and len(w)>2}
        if not words:return None
        tasks=db.scalars(select(Task).where(Task.project_id==project.id,Task.deleted_at.is_(None),Task.status.notin_(CLOSED_TASK_STATUSES))).all()
        scored=[]
        for candidate in tasks:
            title={_stem(w) for w in re.findall(r'[a-z]+',candidate.title.casefold()) if len(w)>2}
            hits=len(words&title)
            if hits:scored.append((hits,candidate))
        if not scored:return None
        best=max(h for h,_ in scored)
        matches=[task for h,task in scored if h==best]
        if len(matches)>1:
            reply=_preview_reply(db,session,f'Which task at {project.name} is {pct}% done?')
            reply['fixed_asks']=[{'id':'task','text':f'Which task at {project.name} is {pct}% done?','field':None,'item_id':None,'free_text':False,
                                  'choices':[{'label':task.title,'value':f'Task #{task.id} at {project.name} is {pct}% done'} for task in matches[:6]]}]
            return reply
        t=matches[0]
    details={'id':t.id,'title':t.title,'project':project.name,'progress':pct}
    if pct==100:details['status']='done'
    try:
        check_proposal_access(db,user,'update_task',details)
        ticket,item=add_proposal(db,session,'update_task',details,original.id,provider='rules')
    except ValueError as error:
        db.rollback();raise HTTPException(422,str(error))
    item.flags=[f for f in (item.flags or []) if 'Offline interpreter' not in f]
    item.field_evidence={**(item.field_evidence or {}),'progress':{'marker':'sourced','source_words':(pct_m.group(0) if pct_m else 'done')},
                         'title':{'marker':'sourced'if references else'guessed','source_words':('Task #'+references[0])if references else' '.join(sorted(words))}}
    db.commit()
    return _preview_reply(db,session,'Draft preview ready. No business record was saved.',item=item)

def _open_draft(db,session):
    t=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==session.id))
    return bool(t and t.status not in ('committed','reversed') and
                db.scalar(select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id==t.id,ApprovalTicketItem.status=='pending').limit(1)))

def _draft_record(db,session,user,original,rt):
    if user.role=='viewer':raise HTTPException(403,'Viewers cannot add records')
    names=[p['name'] for p in filter_projects(project_data(db),visible_project_ids(db,user))]
    data,evidence,project=rtypes.prefill(rt.design,original.content,names)
    details={'record_type':rt.key,'project':project,'data':data}
    try:
        check_proposal_access(db,user,'generic_record',details)
        ticket,item=add_proposal(db,session,'generic_record',details,original.id,provider='rules')
    except ValueError as error:
        db.rollback();raise HTTPException(422,str(error))
    item.field_evidence={**(item.field_evidence or {}),**evidence}
    item.flags=[f for f in (item.flags or []) if 'Offline interpreter' not in f]
    db.commit()
    return _preview_reply(db,session,'Draft preview ready. No business record was saved.',item=item)

def _answer_about_records(db,user,rt,question):
    """A question that names a kind of record, answered by the same reader as the Questions screen (the person's own access).
    When that reader is unsure, the newest records are listed instead. Nothing is drafted or saved, and no AI is asked:
    that reader's AI step does not hide client names the way chat does."""
    from . import chat_query, graph_card, views_wiring
    if graph_card.is_universal(rt):
        found=views_wiring.ask(db,user,question,use_ai=False)
        result=found.get('result')
        if found['status']=='ok' and result:
            if not result['matched']:return found['words']+'\n\nNo matching records.'
            return found['words']+'\n\n'+chat_query.reply({**result,'language':'en'})
    return _records_text(db,user,rt)

def _records_text(db,user,rt):
    rows=rtypes.records_of(db,rt.key,visible_project_ids(db,user),user.role in FINANCE_READ)
    if not rows:return f'No {rt.title} saved yet.'
    lines=[f"**{len(rows)} {rt.title}** (newest first):"]
    for r in rows[:8]:
        bits=[r['project'] or rtypes.NO_PROJECT]+[v['display'] for v in r['values'][:3] if v['display']!='—']
        lines.append('- '+' · '.join(bits))
    return '\n'.join(lines)

def run_waiting_check(db,actor,keys=None):
    """Draft every waiting entry that a built record type can now hold. Never saves."""
    if actor is None:
        actor=db.scalar(select(User).where(User.role=='admin',User.active.is_(True)).order_by(User.id))
        if actor is None:return []
    saved_info=dict(db.info)
    try:
        for key in ('ai_origin','ticket_commit','ticket_id','ticket_item_id','source_message_id'):db.info.pop(key,None)
        db.info['write_source']='system:waiting-check'
        names=[p.name for p in db.scalars(select(Project).where(Project.deleted_at.is_(None))).all()]
        out=rtypes.backfill(db,actor,names,keys)
        db.commit()
        return out
    except Exception as error:
        db.rollback()
        return [{'error':'Waiting-area check failed; nothing was drafted: '+str(error)[:200]}]
    finally:
        db.info.clear();db.info.update(saved_info)

@app.get('/api/waiting')
def waiting_area(user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Information that has no place yet, grouped by the build request that would hold it."""
    names=[p['name'] for p in filter_projects(project_data(db),visible_project_ids(db,user))]
    return rtypes.waiting_overview(db,user,names)

@app.post('/api/waiting/check')
def waiting_check(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    return {'drafted':run_waiting_check(db,user)}

@app.get('/api/record-types')
def record_types_list(user:User=Depends(current_user),db:Session=Depends(get_db)):
    allowed=visible_project_ids(db,user)
    out=[]
    for rt in db.scalars(select(RecordType).order_by(RecordType.title)).all():
        out.append({'key':rt.key,'title':rt.title,'status':rt.status,'activated_at':rt.activated_at.isoformat(),
                    'activated_by':rt.activated_by,'purpose':rt.design.get('purpose'),
                    'fields':[{'name':f['name'],'label':rtypes.field_label(f),'type':f.get('type'),'required':f.get('required_level')}
                              for f in rtypes.user_fields(rt.design)],
                    'records':len(rtypes.records_of(db,rt.key,allowed))})
    return out

@app.get('/api/record-types/{key}/records')
def record_type_records(key:str,user:User=Depends(current_user),db:Session=Depends(get_db)):
    try:rows=rtypes.records_of(db,key,visible_project_ids(db,user),user.role in FINANCE_READ)
    except LookupError:raise HTTPException(404,'Unknown record type')
    rt=db.get(RecordType,key)
    return {'key':rt.key,'title':rt.title,'status':rt.status,'records':rows}

@app.get('/api/system/integrity')
def history_integrity(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Has any conversation or audit entry been changed, removed or inserted afterwards?"""
    from .data_safety import read_status
    from collections import defaultdict

    external_anchors = read_status().get('chain_anchors') or []
    checks = [(anchor.get('file'), table, head) for anchor in external_anchors[-30:]
              for table, head in ((anchor or {}).get('heads') or {}).items() if table in chain.CHAINED]
    anchor_ids = defaultdict(set)
    for _, table, head in checks:
        anchor_ids[table].add(int(head['id']))
    tables=[]
    stored_hashes = {}
    for table,cols in chain.CHAINED.items():
        rows=db.execute(text(f"SELECT {', '.join(cols)}, chain_hash FROM {table} ORDER BY id")
                        .execution_options(yield_per=1000)).mappings()
        tables.append(chain.verify(table,rows))
    for model in (ChatMessage, Audit):
        table = model.__tablename__
        if anchor_ids[table]:
            stored_hashes[table] = dict(db.execute(select(model.id, model.chain_hash)
                                                  .where(model.id.in_(anchor_ids[table]))).all())
    anchors = [{'backup': backup, 'table': table, 'id': head['id'],
                'ok': stored_hashes[table].get(int(head['id'])) == head['hash']}
               for backup, table, head in checks]
    # v0.9.1 (audit F-07): approved ticket contents must still match the fingerprint
    # written into the audit log when they were saved.
    content_checked,content_bad=0,[]
    fingerprints=db.execute(select(Audit.entity_id,Audit.description)
                            .where(Audit.action=='ticket_content_fingerprint').order_by(Audit.id)
                            .execution_options(yield_per=500))
    # Check every saved fingerprint, including duplicates and missing items.
    # Bound SQL parameters rather than issuing one round trip for every ticket.
    for page in fingerprints.partitions(500):
        grouped={}
        for item in db.scalars(select(ApprovalTicketItem)
                              .where(ApprovalTicketItem.ticket_id.in_({a.entity_id for a in page}))):
            grouped.setdefault(item.ticket_id,[]).append(item)
        for a in page:
            content_checked+=1
            if a.description!='sha256:'+approved_content_digest(grouped.get(a.entity_id,[])):
                content_bad.append({'ticket_id':a.entity_id})
    # v0.9.1 (audit F-08): every flexible record must be a built-in note type or an Admin-built type.
    from .new_types import SUPPORTED_FLEXIBLE_REFERENCE_TYPES
    known=set(SUPPORTED_FLEXIBLE_REFERENCE_TYPES)|{k for k in db.scalars(select(RecordType.key)).all()}
    stray=sorted({t for t in db.scalars(select(FlexibleRecord.record_type).distinct()).all() if t not in known})
    broken=[t for t in tables if t['first_broken_id'] is not None]
    unchained=sum(t['unchained'] for t in tables)
    bad_anchor=[a for a in anchors if not a['ok']]
    if content_bad:
        verdict='fail';message='The saved contents of an approved ticket no longer match what was approved. Investigate before relying on it.'
    elif broken or bad_anchor:
        verdict='fail';message='History was changed after it was written. Restore from the last backup that passes and investigate.'
    elif unchained:
        verdict='warn';message=f'{unchained} entries have no fingerprint. Run the upgrade again to add them.'
    elif stray:
        verdict='warn';message='Some saved notes use a kind of record that was never approved: '+', '.join(stray[:5])
    else:
        verdict='ok';message='Every conversation message and audit entry is unchanged since it was written.'
    if verdict=='fail' and content_bad and (broken or bad_anchor):
        message+=' The message or audit history was also changed.'
    # v0.9.5 (review F16): say how far the proof reaches. Entries written after the last
    # backup are checked against each other only; removing the very newest ones cannot be
    # detected until the next backup records the new end of the chain.
    last = external_anchors[-1] if external_anchors else None
    proof=(f"Proven against backup {last.get('file')} ({last.get('time')}); entries after it are checked against each other only."
           if last else 'No backup has recorded the history yet, so the newest entries are checked against each other only.')
    message=message+' '+proof
    return {'overall':verdict,'message':message,'tables':tables,'anchors_checked':len(anchors),'anchor_failures':bad_anchor,
            'last_external_anchor':last,
            'approved_tickets_checked':content_checked,'approved_ticket_mismatches':content_bad,'unapproved_record_types':stray,
            'scope':'Fingerprinted: every chat message, every audit entry and the approved contents of every ticket saved from v0.9.1 on. '
                    'Business records themselves (costs, payments, tasks) are protected by the approval rules and backups, not by fingerprints, '
                    'because they legitimately change after saving (approvals, corrections).'}

# ---- v0.8.0 conversational chat ---------------------------------------------
def _review_block_reason(db, user, item):
    if user is None or not can_review(db, user.role, item.item_type, item, user_id=user.id):
        if user is not None and user.role != 'admin':
            over = over_limit_words(db, user, item)
            if over:
                return over
            return 'Your role cannot approve this change. The owner decides who can approve each kind of change under Approval rules.'
        return 'An authorized reviewer needs to review this change.'
    try:
        _reviewer_may_see(db, user, item)
    except HTTPException as error:
        return error.detail
    return ''


def ticket_view(db, user, ticket, *, items=None, include_conversation=False):
    """Serialize ticket actions using the same role, scope and author checks as review."""
    one_ticket = items is None
    if items is None:
        items = db.scalars(select(ApprovalTicketItem).where(
            ApprovalTicketItem.ticket_id == ticket.id,
        ).order_by(ApprovalTicketItem.id)).all()
    result = public_ticket(db, ticket, items=items, include_conversation=include_conversation)
    # F7: one shared status on every screen (see ticket_outcome).
    result['review_status'] = ticket_outcome(ticket, items)
    finalized = ticket.status in ('committed', 'reversed')
    if one_ticket and ticket.status == 'committed' and user.role == 'admin':
        from .ticket_reversal import undo_note
        result['undo_note'] = undo_note(db, ticket, items)
        result['can_undo'] = not result['undo_note']
    pending = [item for item in items if item.status == 'pending']
    approval_blocks = []
    save_blocks = []
    for item, payload in zip(items, result['items'], strict=True):
        block = _review_block_reason(db, user, item) if not finalized and item.status in ('pending', 'approved') else 'Closed'
        can_review_pending = item.status == 'pending' and not block
        payload.update(
            can_approve=False,
            can_return=can_review_pending and (user.role == 'admin' or ticket.submitter_id != user.id),
            can_reject=can_review_pending,
        )
        if item.status == 'approved' and block:
            save_blocks.append(block)
        if include_conversation and not finalized and item.item_type == 'finance_text_entry' and item.status in ('pending', 'returned') \
                and user.role in MONEY_WRITE_ROLES:
            from .chart_card import entry_fields
            payload['entry_fields'] = entry_fields(db, item)
        if item.status != 'pending' or finalized:
            continue
        if not block and item.item_type in RETIRED_TRACKER_KINDS:
            block = BOOKS_ENTRY_MESSAGE
        if not block:
            try:
                _require_second_person(ticket, item, user)
            except HTTPException as error:
                block = error.detail
        payload['can_approve'] = not block
        if block:
            approval_blocks.append(block)
    can_approve = bool(
        not finalized and pending and not approval_blocks and not save_blocks
        and all(item.status in ('pending', 'approved', 'rejected') for item in items)
    )
    can_commit = bool(
        not finalized and items and not save_blocks and all(item.status in ('approved', 'rejected') for item in items)
        and (any(item.status == 'approved' for item in items) or (user and user.role in APPROVERS))
    )
    if finalized:
        state, reason = ticket.status, ''
    elif can_approve:
        state, reason = 'draft', ''
    elif not pending:
        state, reason = 'decided', 'Every item has been decided.'
    else:
        state = 'waiting'
        reason = next(iter(approval_blocks or save_blocks), 'Review the other items before saving.')
    from .ai_drafts_store import chat_approve_enabled
    result.update(can_approve=can_approve, can_commit=can_commit, state=state, reason=reason,
                  chat_approve=chat_approve_enabled())      # the chat card shows Approve on a draft only with this on
    return result

def _needs_confirmation(item):
    """The ticks a person gives before approving: no duplicate entered, the amount checked."""
    return [c for c,word in (('duplicate','possible_duplicate'),('duplicate','near_match_existing'),('amount','unusually_high_amount'))
            if any(word in str(f).casefold() for f in item.get('flags') or [])]

def chat_card(db,user,ticket):
    card=ticket_view(db,user,ticket)
    from . import ai_turns
    if card['items']:
        from .ai_turn_models import AiDraft
        from .ai_drafts_store import effective_status
        by_item = {item['id']: item for item in card['items']}
        drafts = db.scalars(select(AiDraft).where(AiDraft.ticket_item_id.in_(list(by_item)),
                                                  AiDraft.session_id == ticket.session_id,
                                                  AiDraft.owner_id == user.id)).all()
        for draft in drafts:
            by_item[draft.ticket_item_id]['revision'] = {
                'id': draft.id, 'version': draft.version, 'status': effective_status(db, draft)
            }
    for item in card['items']:
        if item['item_type'] in coa.CHART_TYPES:
            item['ticket_id']=ticket.id
            from . import chart_card
            chart_card.fill(db,item)   # v0.9.14: drawn from the approved recipe and chart
            continue
        if item['item_type']=='metadata_record':
            from . import graph_card
            graph_card.fill(db,item,user)   # v0.10.0: labels, staff names and questions from the type
            if item.get('graph'):
                item['needs_confirmation']=[]
                continue
        item['title']=chat_ux.ITEM_TITLES.get(item['item_type'],'Draft')
        if type((item.get('after') or {}).get('project')) is int:      # the assistant's drafts hold the project's number
            named=resolve_project(db,item['after']['project'])
            if named:item['display_values']={**(item.get('display_values') or {}),'project':named.name}
        item['line']=chat_ux.item_line(item)
        from . import bill_photo
        if bill_photo.is_photo_bill(item['item_type'], item.get('field_evidence')):
            item['fields'], item['notes'] = bill_photo.card(db, item)   # a bill read from a photo: checked against the photo
            item['needs_confirmation']=_needs_confirmation(item)
            continue
        after=item.get('after') or {}
        display = item.get('display_values') or {}
        item['fields']=[{'key':k,'label':chat_ux.FIELD_LABELS.get(k,k.replace('_',' ').capitalize()),
                         'display':display.get(k, chat_ux.format_value(k,after.get(k))),'raw':after.get(k),
                         'marker':((item.get('field_evidence') or {}).get(k) or {}).get('marker') or ('missing' if after.get(k) in (None,'') else 'guessed'),
                         'source':((item.get('field_evidence') or {}).get(k) or {}).get('source_words')}
                        for k in chat_ux.ordered_fields(after)
                        if not _internal_field(item['item_type'], k, after)
                        # a project budget is optional: left blank it means "not decided yet", so the card does not ask for it
                        if not (item['item_type'] == 'create_project' and k == 'amount_paise' and after.get(k) in (None, ''))]
        if item['item_type'] in ('finance_po', 'finance_direct_bill_payment', 'finance_payment'):
            from . import chat_forms
            item['fields'] = chat_forms.merge(db, user, item, item['fields'], filter_projects(project_data(db), visible_project_ids(db, user)))
        if item['item_type'] == 'finance_expense':
            from .books_chat import expense_card_fields, is_ask_expense

            if item['status'] == 'pending' and (problem := _unsaved_supplier(after)):
                item['problems'] = [*(item.get('problems') or []), problem]   # the card then offers no Approve

            if is_ask_expense(after):
                from .books_chat import payee_fields

                item['fields'] = payee_fields([field for field in item['fields'] if field['key'] != 'request_key'],
                                              after, item.get('field_evidence'), item['status'] == 'pending')
                choices = expense_card_fields(db, user, after) if item['status'] == 'pending' else {}
                for field in item['fields']:
                    if field['key'] in choices:
                        options = choices[field['key']]
                        field.update(choices=options, type='record_id', locked=not options)
                    elif field['key'] == 'expense_account_id':
                        field['locked'] = True
        rt=db.get(RecordType,str((item.get('after') or {}).get('record_type') or '')) if item['item_type']=='generic_record' else None
        if rt is not None:
            item['record_type']=rt.key
            item['title']=rt.title[:1].upper()+rt.title[1:]
            item['line']=rtypes.record_line(rt,item.get('after') or {})
            item['fields']=rtypes.card_fields(db,rt,item)
        item['needs_confirmation']=_needs_confirmation(item)
    return card

def _unsaved_supplier(after):
    """What to do about a new supplier name that approval would refuse, or None when this draft can carry it."""
    from .expense_entry import ASK_EXPENSE_REQUEST_PREFIX

    name = after.get('suggested_vendor_name')
    if (not isinstance(name, str) or after.get('site_expense') is True
            or str(after.get('request_key', '')).startswith(ASK_EXPENSE_REQUEST_PREFIX)):
        return None
    return f'Add {name[:120]} as a supplier first, then draft this expense again.'


def _internal_field(item_type, key, after):
    """Codes and switches StudioOS keeps for itself: a person reviewing the draft has nothing to check in them."""
    if key in ('request_key', 'idempotency_key'):
        return True
    if item_type == 'sales_invoice':       # an optional box left blank is not something to check or fill in
        return after.get(key) in (None, '', [])
    if item_type == 'sales_receipt' and key == 'tds_paise':
        return not after.get(key)
    if item_type != 'finance_expense':
        return False
    return (key in ('site_expense', 'no_vendor') or (key == 'personal_payment' and after.get(key) is False))


def _naturalize(db,user,reply):
    """Card, tap-to-answer questions and natural wording for a reply. Writes nothing."""
    sid=reply.get('session_id')
    ticket=db.scalar(select(ApprovalTicket).where(ApprovalTicket.session_id==sid)) if sid else None
    if ticket and db.scalar(select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id==ticket.id).limit(1)):
        reply['preview']=chat_card(db,user,ticket)
    else:
        reply.pop('preview',None)
    items=(reply.get('preview') or {}).get('items') or []
    visible=[p['name'] for p in filter_projects(project_data(db),visible_project_ids(db,user))]
    reply['ask']=chat_ux.build_asks(reply.get('questions') or [],items,ALLOWED_FIELDS,visible)
    reply['ask']+=record_type_asks(db,items,visible,[a['field'] for a in reply['ask']])
    from . import chart_card, graph_card
    reply['ask']+=chart_card.asks(db,items)
    from .chat_forms import day_asks
    reply['ask']+=day_asks(items)
    reply['ask']+=graph_card.asks(db,items,user)
    from .books_chat import payee_asks
    reply['ask']=chat_ux.ask_once(reply['ask']+payee_asks(db,user,items))
    reply['ask']+=reply.get('fixed_asks') or []
    original=reply.get('reply','')
    if items and (original in chat_ux.BOILERPLATE or reply.get('pending') or reply.get('natural')):
        made=db.execute(select(ApprovalTicketItem.id,ApprovalTicketItem.source_message_id).where(ApprovalTicketItem.ticket_id==ticket.id)).all()
        latest=max((source or 0 for _,source in made),default=0)
        summary=chat_ux.draft_summary(items,reply['ask'],{ident for ident,source in made if latest and source==latest})
        if summary:reply['reply']=summary
    reply.pop('natural',None)
    return reply

def record_type_asks(db,items,visible,already):
    asks=[]
    for item in items:
        rt=db.get(RecordType,item.get('record_type') or '') if item.get('record_type') else None
        if rt is None or item.get('status')!='pending' or rt.status!='active':continue
        # Universal drafts use values.*, and graph_card asks their actual gaps.
        if item.get('item_type')=='metadata_record' and (rt.design or {}).get('runtime_fields')is not None:continue
        for a in rtypes.asks_for(db,rt,item['id'],item.get('after') or {},visible):
            if a['field'] not in already:asks.append(a)
    return asks[:4]

def enrich_chat_reply(db,user,reply):
    """Refresh the card and questions for the response. The stored wording is final."""
    text=reply.get('reply')
    reply=_naturalize(db,user,reply)
    reply['reply']=text
    held=reply.get('holding_item')
    if held:
        entry=db.get(NewTypeInbox,held.get('id'))
        names=[p['name'] for p in filter_projects(project_data(db),visible_project_ids(db,user))]
        reply['build_request']=rtypes.build_request_for(db,user,entry,names) if entry else None
        if reply.get('build_request'):reply.pop('preview',None)   # the build-request card replaces the raw design
    return reply

@app.get('/api/chat/sessions')
def chat_sessions(q:str=Query('',max_length=80),user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Your conversations for the history list: pinned first, then newest. With q, those whose title or messages hold those words."""
    from .chat_list import auto_title, found_in_messages
    wanted=' '.join(q.split())
    found=found_in_messages(db,user,wanted) if len(wanted)>1 else {}
    msg=ChatMessage
    counts=(select(msg.session_id.label('session_id'),func.count().label('messages'),
                   func.coalesce(func.min(case((msg.speaker=='user',msg.id))),func.min(msg.id)).label('first_id'),
                   func.max(msg.id).label('last_id'))
            .join(ChatSession,ChatSession.id==msg.session_id).where(ChatSession.user_id==user.id)
            # A form keeps its request in a conversation of its own, with no reply in it. Those are in Inbox, not in the chat history.
            .where(or_(~select(ApprovalTicket.id).where(ApprovalTicket.session_id==msg.session_id).exists(),
                       msg.session_id.in_(select(ChatMessage.session_id).where(ChatMessage.speaker=='assistant'))))
            .group_by(msg.session_id).subquery())
    first,last=aliased(msg),aliased(msg)
    ticket_items = select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id == ApprovalTicket.id)
    review_status = case((
        (ApprovalTicket.status != 'reversed')
        & ticket_items.exists()
        & ~ticket_items.where((ApprovalTicketItem.status != 'rejected')
                              | (func.coalesce(ApprovalTicketItem.review_note, '') != SUPERSEDED_REVIEW_NOTE)).exists(),
        'replaced',   # F7: every item was set aside by a newer submission
    ), (
        (ApprovalTicket.status != 'reversed')
        & ticket_items.exists()
        & ~ticket_items.where(ApprovalTicketItem.status != 'rejected').exists(),
        'rejected',
    ), else_=ApprovalTicket.status)
    stmt=(select(counts.c.session_id,counts.c.messages,first.content,last.created_at,ApprovalTicket.id,review_status,
                 ChatSession.title,ChatSession.pinned_at)
                    .select_from(counts).join(ChatSession,ChatSession.id==counts.c.session_id).join(first,first.id==counts.c.first_id).join(last,last.id==counts.c.last_id)
                    .outerjoin(ApprovalTicket,ApprovalTicket.session_id==counts.c.session_id)
                    # a quick form (Attendance, Meeting note …) writes its boxes as "Title:; box: value": that is a form, not a talk
                    .where(or_(~first.content.like('%:; %: %'),ChatSession.title.is_not(None),counts.c.messages>6))
                    .order_by(ChatSession.pinned_at.is_(None),last.created_at.desc(),last.id.desc()))
    if len(wanted)>1:
        from .search_routes import _like
        stmt=stmt.where(or_(ChatSession.title.ilike(_like(wanted),escape='\\'),counts.c.session_id.in_(list(found) or [''])))
    rows=db.execute(stmt.limit(60))
    return [{'id':sid,'title':named or auto_title(said),'renamed':bool(named),'pinned':pinned is not None,
             'updated_at':updated.isoformat(),'messages':count,'ticket_id':tid,'ticket_status':status,
             **({'found':found[sid]} if sid in found else {})}
            for sid,count,said,updated,tid,status,named,pinned in rows]

class AnswerIn(BaseModel):
    session_id: str = Field(min_length=1,max_length=70)
    item_id: int
    field: str = Field(min_length=1,max_length=80)
    value: str | int | float | bool | None
    label: str = Field(default='',max_length=200)
    also: list[int] = Field(default_factory=list,max_length=20)      # the other drafts from the same message that this one tap answers

@app.post('/api/chat/answer')
def chat_answer(v:AnswerIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """A tapped answer to the AI's question updates the DRAFT only, never business data."""
    if v.also and v.field not in chat_ux.SHARED_ANSWERS:
        raise HTTPException(422,'Answer each draft on its own for that detail.')
    for ident in dict.fromkeys(v.also):
        if ident!=v.item_id:_answer_draft(v.model_copy(update={'item_id':ident}),user,db,quiet=True)
    return _answer_draft(v,user,db)


def _answer_draft(v,user,db,quiet=False):
    """One draft's answer. ``quiet``: part of a tap for several drafts, so the conversation shows the answer once."""
    session=db.get(ChatSession,v.session_id)
    if not session or session.user_id!=user.id:raise HTTPException(404,'Conversation not found')
    ticket,item=_item_for_edit(db,v.item_id,user)
    if ticket.session_id!=session.id:raise HTTPException(404,'That draft is not in this conversation')
    if item.status!='pending':raise HTTPException(409,'This item has already been decided')
    if item.item_type in form_fields.PRIVATE_TYPES:
        raise HTTPException(422, 'Review private staff details in the Inbox.')
    if item.item_type in ('finance_expense', 'finance_reimburse_staff') and v.field in ('request_key', 'site_expense', 'claim_id', 'receipt_intake_id'):
        raise HTTPException(422,'Keep the original expense reference.')
    if item.item_type in BOOKS_BILL_PAYMENT_KINDS and v.field == 'idempotency_key':
        raise HTTPException(422, 'Keep the original payment request reference.')
    if item.item_type == 'finance_petty_cash_topup' and v.field in ('request_key', 'account_id'):
        raise HTTPException(422,'Keep the original petty cash request and account.')
    if item.item_type == 'finance_reverse_expense' and v.field == 'expense_id':
        raise HTTPException(422,'Keep the original expense. Open a new reversal to choose another.')
    if item.item_type == 'finance_correct_expense' and v.field in ('expense_id', 'before_amount_paise'):
        raise HTTPException(422, 'Keep the original expense and amount. Open a new correction to choose another.')
    if item.item_type=='finance_text_entry':
        # v0.9.14: an answer about an entry; the draft is worked out again from its recipe.
        from . import chart_card
        said=(v.label.strip() or str(v.value))[:500]
        if not quiet:db.add(ChatMessage(session_id=session.id,user_id=user.id,speaker='user',content=said));db.flush()
        try:chart_card.change(db,user,ticket,item,{v.field:v.value},how='answered',said=said)
        except ValueError as ex:db.rollback();raise HTTPException(422,str(ex))
        db.commit()
        if quiet:return None
        return enrich_chat_reply(db,user,_preview_reply(db,session,chart_card.summary(db,item),item=item))
    if item.item_type=='metadata_record' and (v.field.startswith('values.') or v.field=='project_id'):
        # v0.10.0: an answer about a universal record draft, checked for the field's type.
        from . import graph_card
        said=(v.label.strip() or str(v.value))[:500]
        if not quiet:db.add(ChatMessage(session_id=session.id,user_id=user.id,speaker='user',content=said));db.flush()
        try:graph_card.change(db,user,ticket,item,{v.field:v.value},how='answered',said=said)
        except ValueError as ex:db.rollback();raise HTTPException(422,str(ex))
        db.commit()
        return enrich_chat_reply(db,user,_preview_reply(db,session,graph_card.summary(db,user,item),item=item))
    rt=db.get(RecordType,str((item.after_data or {}).get('record_type') or '')) if item.item_type=='generic_record' else None
    if v.field.startswith('data.'):
        # v0.9.0: a detail of a built record type, checked against its approved design.
        if rt is None or rt.status!='active':raise HTTPException(422,'That detail does not apply to this draft')
        try:value=rtypes.coerce_field(rt,v.field[5:],v.value)
        except ValueError as ex:raise HTTPException(422,str(ex))
        said=v.label.strip() or rtypes.display(None,value)
    else:
        if rt is not None and v.field=='project' and rtypes.is_no_project(v.value):value=rtypes.NO_PROJECT
        else:
            try:value=chat_ux.coerce_answer(v.field,v.value,ALLOWED_FIELDS.get(item.item_type,set()))
            except ValueError as ex:raise HTTPException(422,str(ex))
            if v.field=='project':
                if not resolve_project(db,value):raise HTTPException(422,'Project not found')
                check_proposal_access(db,user,item.item_type,{'project':value})
        said=v.label.strip() or chat_ux.format_value(v.field,value)
    if not quiet:db.add(ChatMessage(session_id=session.id,user_id=user.id,speaker='user',content=said));db.flush()
    after=dict(item.after_data or {})
    if v.field.startswith('data.'):
        data=dict(after.get('data') or {});previous=data.get(v.field[5:]);data[v.field[5:]]=value;after['data']=data
    else:
        previous=after.get(v.field);after[v.field]=value
    old_after=dict(item.after_data or {})
    if item.item_type in BOOKS_BILL_PAYMENT_KINDS:
        _validate_edited_bill_payment(db, ticket, item, after)
    if item.item_type == 'finance_expense':
        from .books_chat import is_ask_expense, set_expense_account
        from .expense_entry import submitter, validate
        try:
            actor = submitter(db, item)
            if is_ask_expense(after):
                from .books_chat import clean_new_supplier, settle_payee
                if v.field == 'suggested_vendor_name':
                    after[v.field] = clean_new_supplier(db, user, value)
                settle_payee(old_after, after)
                if v.field not in ('date', 'suggested_vendor_name'):
                    set_expense_account(db, actor, after)
            if v.field == 'date' and is_ask_expense(after):
                from .accounting_kernel import _calendar_date
                _calendar_date(after.get('date'), 'Expense date')     # one tap for the day, while other details may still be blank
            elif not (v.field == 'suggested_vendor_name' and is_ask_expense(after)):     # checked in full when it is approved
                validate(db, after, actor)
        except ValueError as ex:
            raise HTTPException(422, str(ex)) from ex
    if item.item_type == 'finance_petty_cash_topup' and any(
        v.after.get(key) != (item.after_data or {}).get(key) for key in ('request_key', 'account_id')
    ):
        raise HTTPException(422, 'Keep the original petty cash request and account.')
    if old_after!=after:item.last_edited_by=user.id
    item.after_data=after
    evidence=dict(item.field_evidence or {});evidence[v.field]={'marker':'answered','source_words':said,'raw_answer':v.value,'previous':previous}
    item.field_evidence=evidence;item.flags=review_flags(db,item.item_type,after)
    if session.pending and session.pending.get('missing')==v.field:session.pending=None
    add_audit(db,'answer_ticket_question','ticket_item',item.id,f'{v.field} set to {value!r} by tapping an answer in chat',actor=user.username)
    changes=item_changes(db,item.item_type,old_after,after)
    if changes:log_decision(db,ticket,user,'answered '+'; '.join(changes))
    db.commit()
    remaining=ask_missing(item.item_type,after,db)
    if remaining:
        session.pending={'intent':item.item_type,'data':after,'missing':remaining[0],'item_id':item.id,'source_message_id':item.source_message_id}
        db.commit()
    if quiet:return None
    reply=_preview_reply(db,session,'Draft updated. No business record changed. Review the ticket preview.',item=item,
                         pending=bool(remaining),question=remaining[0] if remaining else None)
    return enrich_chat_reply(db,user,reply)

class QuickFormIn(BaseModel):
    kind: Literal['expense', 'task', 'personal_task', 'site_update']
    project_id: int | None = Field(default=None, gt=0)
    after: dict | None = None        # left out: show the form; sent: the person pressed OK
    request_key: str = Field(default='', max_length=80)


QUICK_FORMS = {'expense': ('finance_expense', 'record_cost', 'Log an expense'), 'task': ('create_task', 'create_task', 'Add a task'),
               'personal_task': ('create_task', 'create_task', 'Add a personal task'),
               'site_update': ('site_update', 'site_update', 'Site update')}


@app.post('/api/chat/quick-form')
def chat_quick_form(v: QuickFormIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A chat shortcut's form. Asking for it saves nothing at all. OK makes one ordinary draft in a new conversation,
    under the same role, project and checking rules as a typed message, and a person still approves it on its card."""
    kind, intent, said = QUICK_FORMS[v.kind]
    if user.role == 'viewer':
        raise HTTPException(403, 'Viewers can look things up but cannot add records.')
    authorize_intent(user, intent, {'task_type': 'personal'} if v.kind == 'personal_task' else None)
    allowed = visible_project_ids(db, user)
    if v.after is not None and len(v.request_key) < 12:
        raise HTTPException(422, 'Open the form and try again.')
    project = db.get(Project, v.project_id) if v.project_id else None
    if v.project_id and (not project or project.deleted_at or not can_access_project(db, user, project.id)):
        raise HTTPException(404, 'Project not found')
    session_id = _form_session_id(user, 'quick:' + v.kind, v.request_key) if v.after is not None else str(uuid.uuid4())
    again = _first_ticket_for(db, session_id) if v.after is not None else None
    if again:
        return {'session_id': session_id, **again}
    session = ChatSession(id=session_id, user_id=user.id, pending=None)
    db.add(session)
    try:
        db.flush()
        pin_scope(db, session, user, allowed, new=True)
        source = ChatMessage(session_id=session_id, user_id=user.id, speaker='user', content=said)
        db.add(source); db.flush()
        if kind == 'finance_expense':
            from .books_chat import purchase_draft, set_expense_account, suggest_usual
            _, data, _ = purchase_draft(db, user, {'project': project.id if project else None}, '', source.id, 0)
            changeable = set(data) - {'request_key', 'expense_account_id'} | {'category_id', 'no_vendor_name'}
        else:
            from .chart_of_accounts import local_today
            data = {'project': project.name if project else None}
            if kind == 'site_update':
                data.update(note='', date=local_today().isoformat())
            else:
                data.update(title='', assignee='', due_date='')
                if v.kind == 'personal_task':
                    data = task_panel.settle_personal_task({**data, 'task_type': 'personal'}, user)
            changeable = set(ALLOWED_FIELDS[kind])
        blank = dict(data)
        if v.after is not None:
            sent = {key: value for key, value in v.after.items() if value != blank.get(key)}
            if kind == 'finance_expense':
                for key in ('expense_account_id', 'request_key'):     # always worked out here, never taken from the browser
                    sent.pop(key, None)
            if set(sent) - changeable or (v.kind == 'personal_task' and sent.keys() & {'task_type', 'project'}):
                raise HTTPException(422, 'Check the details on this form.')
            data.update(sent)
            check_proposal_access(db, user, kind, data)
            if kind == 'finance_expense':
                from .books_chat import settle_payee
                settle_payee(blank, data)
                set_expense_account(db, user, data)
        _, item = add_proposal(db, session, kind, data, source.id, provider='form')
        # What the form starts with (today's date, the project in view) and what the person typed are not AI guesses.
        item.field_evidence = {**(item.field_evidence or {}),
                               **{key: {'marker': 'answered', 'source_words': None} for key, value in data.items() if value not in (None, '')}}
        if kind == 'finance_expense':
            suggest_usual(db, user, item)
        if v.after is None:
            db.flush()
            shown = chat_card(db, user, db.get(ApprovalTicket, item.ticket_id))['items'][0]
            db.rollback()                                  # only a look at an empty form: nothing is kept
            return {'item': {**shown, 'id': 0}}
        validate_item(db, item)
        return enrich_chat_reply(db, user, _preview_reply(
            db, session, 'Draft preview ready. No business record was saved.', item=item))
    except ValueError as error:
        db.rollback()
        raise HTTPException(422, str(error)) from error
    except IntegrityError:
        db.rollback()
        again = _first_ticket_for(db, session_id)
        if not again:
            raise
        return {'session_id': session_id, **again}
    except HTTPException:
        db.rollback()
        raise


class ApproveSaveIn(BaseModel):
    note: str = Field(default='',max_length=1000)
    confirmed: list[str] = Field(default_factory=list,max_length=5)
    review_fingerprints: dict[int, str] | None = None


class BatchApproveIn(BaseModel):
    ticket_ids: list[int] = Field(min_length=1, max_length=50)
    note: str = Field(default='', max_length=500)


@app.post('/api/tickets/batch-approve-and-save')
def batch_approve_and_save(v: BatchApproveIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Approve and save multiple clean, unflagged tickets in one action.
    Any ticket with warning flags, post-draft edits, schema changes, two-person conflicts,
    or limit/permission blocks is safely skipped and reported with a plain-English reason."""
    from fastapi.responses import JSONResponse
    from .intake_documents import evidence_operation

    seen: set[int] = set()
    ordered_ids: list[int] = []
    for tid in v.ticket_ids:
        if tid not in seen:
            seen.add(tid)
            ordered_ids.append(tid)

    approved: list[dict] = []
    skipped: list[dict] = []
    note = v.note.strip() or 'Batch approved clean request'

    for tid in ordered_ids:
        ticket = db.get(ApprovalTicket, tid)
        if not ticket:
            skipped.append({'ticket_id': tid, 'reason': 'Request not found'})
            continue
        if ticket.status in ('committed', 'reversed', 'rejected'):
            skipped.append({'ticket_id': tid, 'reason': 'Already decided'})
            continue
        items = db.scalars(
            select(ApprovalTicketItem)
            .where(ApprovalTicketItem.ticket_id == ticket.id)
            .order_by(ApprovalTicketItem.id)
        ).all()
        pending = [i for i in items if i.status == 'pending']
        if not pending:
            skipped.append({'ticket_id': tid, 'reason': 'No pending items to approve'})
            continue
        if any(i.item_type == 'propose_data_type' for i in pending):
            skipped.append({'ticket_id': tid, 'reason': 'New record type designs require individual review'})
            continue
        if any(has_blocking_flags(i) for i in pending):
            skipped.append({'ticket_id': tid, 'reason': 'Flagged for individual review (check duplicate or amount)'})
            continue
        if any(i.last_edited_by is not None for i in pending):
            skipped.append({'ticket_id': tid, 'reason': 'Edited after drafting — review individually'})
            continue
        try:
            with evidence_operation(db):
                res = _approve_and_save(tid, ApproveSaveIn(confirmed=[], note=note), user, db)
            if isinstance(res, JSONResponse):
                db.rollback()
                try:
                    detail = json.loads(res.body.decode('utf-8')).get('detail') or 'Needs individual confirmation'
                except Exception:
                    detail = 'Needs individual confirmation'
                skipped.append({'ticket_id': tid, 'reason': detail})
                continue
            approved.append({
                'ticket_id': tid,
                'committed_records': res.get('committed_records', []) if isinstance(res, dict) else [],
            })
        except HTTPException as ex:
            db.rollback()
            skipped.append({'ticket_id': tid, 'reason': str(ex.detail)})

    return {
        'approved': approved,
        'skipped': skipped,
        'approved_count': len(approved),
        'skipped_count': len(skipped),
    }


@app.post('/api/tickets/{ticket_id}/approve-and-save')
def approve_and_save(ticket_id:int,v:ApproveSaveIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    from .intake_documents import evidence_operation
    with evidence_operation(db):
        return _approve_and_save(ticket_id,v,user,db)


def _approve_and_save(ticket_id,v,user,db):
    """One deliberate tap: approve every pending item and save them together, in one
    transaction. The same checks as the separate approve and commit steps apply."""
    from fastapi.responses import JSONResponse
    _lock_ticket_changes(db)
    ticket=db.get(ApprovalTicket,ticket_id,with_for_update=True,populate_existing=True)
    if not ticket:raise HTTPException(404,'Ticket not found')
    if ticket.status in ('committed','reversed'):raise HTTPException(409,'Already saved')
    items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id)
                     .order_by(ApprovalTicketItem.id).with_for_update().execution_options(populate_existing=True)).all()
    if v.review_fingerprints is not None and v.review_fingerprints!={i.id:review_fingerprint(i) for i in items}:
        raise HTTPException(409,REVIEW_AGAIN_MESSAGE)
    pending=[i for i in items if i.status=='pending']
    if not pending and not any(i.status=='approved' for i in items):raise HTTPException(409,'Nothing to approve')
    from .accounting_kernel import prepare_bank_review
    try:prepare_bank_review(db,items,user)
    except PermissionError as ex:
        db.rollback();raise HTTPException(403,str(ex))
    except ValueError as ex:
        db.rollback();raise HTTPException(422,str(ex))
    except OperationalError:
        db.rollback();raise HTTPException(409,'Approval could not finish; nothing saved. Refresh and retry.')
    confirmed={c.strip().casefold() for c in v.confirmed}
    # Bank batches are one review action. Preserve every per-item decision, but
    # append their audit/chat rows together after all individual checks succeed.
    review_decisions=[] if items and all(i.item_type in ('finance_bank_statement_line','finance_reconcile_bank','finance_bank_match')for i in items)else None
    for item in pending:
        if not can_review(db,user.role,item.item_type,item,user_id=user.id):raise HTTPException(403,'Your role may not approve this item')
        _reviewer_may_see(db,user,item)
        _require_second_person(ticket,item,user)
        if v.review_fingerprints is None and item.last_edited_by is not None:
            raise HTTPException(409,REVIEW_AGAIN_MESSAGE)
        try:
            from .finance_review import refresh
            refresh(db,item)
            validate_item(db,item)
        except ValueError as ex:
            db.rollback();raise HTTPException(422,f"{chat_ux.ITEM_TITLES.get(item.item_type,'Item')}: {ex}")
        flags=' '.join(str(f).casefold() for f in item.flags or [])
        notes=[]
        if 'possible_duplicate' in flags or 'near_match_existing' in flags:
            if 'duplicate' not in confirmed:
                db.rollback()
                return JSONResponse(status_code=409,content={'detail':'This may duplicate an existing entry. Confirm you checked it.','needs_confirmation':'duplicate','item_id':item.id})
            notes.append('duplicate reviewed: confirmed in chat')
        if 'unusually_high_amount' in flags or 'amount_from_file'in flags:
            if 'amount' not in confirmed:
                db.rollback()
                return JSONResponse(status_code=409,content={'detail':'Check the amount and GST against the source, then confirm it is correct.','needs_confirmation':'amount','item_id':item.id})
            notes.append('amount confirmed: confirmed in chat')
        decided_at=now()
        _require_within_monthly_total(db,user,item,decided_at)
        _flag_owner_self_approval(db,user,ticket,item)
        item.status='approved';item.decided_by=user.id;item.decided_at=decided_at
        item.review_note=' · '.join([x for x in [v.note.strip()]+notes if x]) or 'Approved in chat'
        decision=f'approved the {item_title(db,item)}'+(' after checking the possible duplicate' if 'duplicate reviewed' in item.review_note else '')+(' after confirming the amount' if 'amount confirmed' in item.review_note else '')
        if review_decisions is not None:
            review_decisions.append((item,decision))
        else:
            add_audit(db,'approve_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: approved and saved',actor=user.username)
            log_decision(db,ticket,user,decision)
    for item,decision in review_decisions or ():
        add_audit(db,'approve_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: approved and saved',actor=user.username)
        log_decision(db,ticket,user,decision,flush=False)
    ticket.status='in_review';db.flush()
    # commit_ticket saves everything in one transaction, or rolls back these approvals too.
    return commit_ticket(ticket_id,user,db)

class TicketDecisionIn(BaseModel):
    note: str = Field(default='',max_length=1000)
    review_fingerprint: str | None = Field(default=None,max_length=64)

class TicketEditIn(BaseModel):
    after: dict
    note: str = Field(default='',max_length=1000)

class TicketPolicyIn(BaseModel):
    approvers: dict[str,list[str]]

class TypedRecordProposal(BaseModel):
    kind: str = Field(min_length=3,max_length=60)
    data: dict
    evidence: str = Field(min_length=3,max_length=4000)


@app.post('/api/tickets/proposals')
def typed_record_proposal(v:TypedRecordProposal,user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    from .document_categories import DOC_CATEGORY_TYPE, validate as validate_doc_category
    from .project_parties import FIELDS as project_party_fields

    if v.kind in RETIRED_TRACKER_KINDS:
        raise HTTPException(422, BOOKS_ENTRY_MESSAGE)
    if v.kind not in {'create_project','update_project','create_client','update_client','create_vendor','update_vendor','create_task','update_task','site_update',DOC_CATEGORY_TYPE} and v.kind not in project_party_fields:
        raise HTTPException(422,'Use an approved business action; money uses the protected books path')
    if v.kind == DOC_CATEGORY_TYPE:
        try:
            validate_doc_category(db, v.data, actor=user)
        except ValueError as err:
            raise HTTPException(422, str(err))
    try:return _manual_draft(db,user,v.kind,v.data,v.evidence)
    except ValueError as ex:raise HTTPException(422,str(ex))


def _waiting_ticket_filter(item_statuses=('pending', 'approved', 'returned')):
    # New record-type designs have their own queue under Waiting for a place.
    active_item = select(ApprovalTicketItem.id).where(
        ApprovalTicketItem.ticket_id == ApprovalTicket.id,
        ApprovalTicketItem.status.in_(item_statuses),
        ApprovalTicketItem.item_type != 'propose_data_type',
    ).exists()
    return ApprovalTicket.status.not_in(('committed', 'reversed', 'rejected')) & active_item


def _ticket_words(db, words):
    """Requests that hold these words: in what was sent, or as the number, project, client, supplier or person they name."""
    from sqlalchemy import String, cast
    from .search_routes import _like
    number=words.lstrip('#')
    pat=_like(words)
    held=[cast(ApprovalTicketItem.after_data,String).ilike(pat,escape='\\')]
    for keys,model in ((('project_id',),Project),(('client_id','supplier_id','vendor_id','party_id'),Party)):
        for ident in db.scalars(select(model.id).where(model.name.ilike(pat,escape='\\')).limit(20)):
            held+=[cast(ApprovalTicketItem.after_data,String).like(f'%"{key}": {ident}{end}%') for key in keys for end in (',','}')]
    people=select(User.id).where(or_(User.display_name.ilike(pat,escape='\\'),User.username.ilike(pat,escape='\\')))
    return or_(ApprovalTicket.id==(int(number) if number.isdigit() and len(number)<10 else -1),ApprovalTicket.summary.ilike(pat,escape='\\'),ApprovalTicket.submitter_id.in_(people),
               select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id==ApprovalTicket.id,or_(*held)).exists())


@app.get('/api/tickets')
def tickets_list(limit:int=100,offset:int=0,waiting:bool=False,status:str|None=None,q:str=Query('',max_length=80),user:User=Depends(current_user),db:Session=Depends(get_db)):
    from .tickets import visible_ticket_query

    if not 1<=limit<=200 or offset<0:raise HTTPException(422,'Invalid ticket page')
    stmt=visible_ticket_query(user).order_by(ApprovalTicket.id.desc())
    # Hide empty drafts (older versions created one for every chat). A ticket is
    # shown if it has proposal items or parked new-information evidence.
    has_items=select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id==ApprovalTicket.id).exists()
    has_inbox=select(NewTypeInbox.id).where(NewTypeInbox.ticket_id==ApprovalTicket.id).exists()
    stmt=stmt.where(_waiting_ticket_filter() if waiting else has_items | has_inbox)
    if status:
        st = status.strip().lower()
        if st == 'approved':
            stmt = stmt.where(ApprovalTicket.status == 'committed')
        elif st == 'rejected':
            has_rejected_item = select(ApprovalTicketItem.id).where(
                ApprovalTicketItem.ticket_id == ApprovalTicket.id,
                ApprovalTicketItem.status == 'rejected',
            ).exists()
            stmt = stmt.where(ApprovalTicket.status.in_(('rejected', 'reversed')) | has_rejected_item)
        elif st == 'pending':
            stmt = stmt.where(_waiting_ticket_filter())
    if q.strip():stmt=stmt.where(_ticket_words(db,' '.join(q.split())))
    tickets=db.scalars(stmt.limit(limit).offset(offset)).all()
    ids=[t.id for t in tickets];by_ticket={i:[]for i in ids}
    if ids:
        for item in db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id.in_(ids)).order_by(ApprovalTicketItem.id)):
            by_ticket[item.ticket_id].append(item)
    return _plain_json([ticket_view(db,user,t,items=by_ticket[t.id]) for t in tickets])

def _timesheets_to_decide(db, user):
    """Submitted time this person may decide on: the owner decides on everyone's, a manager on everyone's but their own."""
    if user.role not in APPROVERS:
        return 0
    from .time_models import TimeEntry
    waiting = select(func.count()).select_from(TimeEntry).where(TimeEntry.status == 'submitted')
    if user.role != 'admin':
        waiting = waiting.where(TimeEntry.user_id != user.id)
    return int(db.scalar(waiting) or 0)


@app.get('/api/work-queue')
def work_queue(user:User=Depends(current_user),db:Session=Depends(get_db)):
    """What is waiting for this person, counted over ALL their tickets (not one page): tickets with items to review, tickets whose
    items are all decided and only need saving, tickets with an item sent back for correction, and parked new-information items.
    Admin and Manager see everything; everyone else sees what they started."""
    from sqlalchemy import exists
    from .tickets import visible_ticket_query

    visible = visible_ticket_query(user).with_only_columns(func.count(), maintain_column_froms=True)
    live=ApprovalTicket.status.not_in(['committed','reversed'])
    def has(status):return exists().where(ApprovalTicketItem.ticket_id==ApprovalTicket.id,ApprovalTicketItem.status==status)
    def count(*conds):return int(db.scalar(visible.where(live,*conds)) or 0)
    parked_done=('approved_design_only','revoked_design_only','kept','rejected')
    parked=select(func.count()).select_from(NewTypeInbox).where(NewTypeInbox.state.not_in(parked_done))
    if user.role not in ('admin','manager'):parked=parked.where(NewTypeInbox.user_id==user.id)
    from .tickets import waiting_for
    return {'waiting_tickets':int(db.scalar(visible.where(_waiting_ticket_filter())) or 0),
            'to_review':count(has('pending')) if user.role not in ('manager',) else len(waiting_for(db,user)),
            'approved_to_save':count(has('approved'),~has('pending'),~has('returned')),
            'returned_for_correction':count(has('returned')),
            'timesheets':_timesheets_to_decide(db,user),
            'parked':int(db.scalar(parked) or 0)}

@app.get('/api/tickets/policy')
def get_ticket_policy(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    return policy(db)

def _owner_only_kind(typ):
    """Kinds only the Admin (owner) may approve: schema changes, book entries and undoing saved changes."""
    return typ in ('suggest_schema','propose_data_type','reverse_saved_ticket') or typ in form_fields.OWNER_ONLY_TYPES or typ.startswith(('metadata_','finance_'))

POLICY_GROUPS=(('Projects and clients',('create_project','update_project','project_','add_project_party','remove_project_party','create_client','update_client','client_','create_vendor','update_vendor','party_')),
               ('Tasks and plans',('create_task','update_task','task_','work_')),
               ('Money and sales',('record_cost','update_cost','record_payment','sales_','budget_','legacy_money','tax_rule','period_area')),
               ('People, time and leave',('person_','people_','leave_','holiday_','time_','rate_set')),
               ('Files, notes and views',('document_','intake_','site_update','sitework_','generic_record','view_','legal_hold')))

@app.get('/api/tickets/policy/kinds')
def get_ticket_policy_kinds(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Read only: a plain name and a group for every kind of change, and whether only the Admin may approve it."""
    from .chat_ux import ITEM_TITLES
    def group(typ):
        return next((g for g,prefixes in POLICY_GROUPS if typ.startswith(prefixes)),'Other changes')
    return [{'type':t,'label':ITEM_TITLES.get(t,t.replace('_',' ').capitalize()),'group':group(t),'admin_only':_owner_only_kind(t)} for t in sorted(ITEM_TYPES)]

@app.put('/api/tickets/policy')
def set_ticket_policy(v:TicketPolicyIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    import json
    from .security import ROLES
    if set(v.approvers)!=ITEM_TYPES:raise HTTPException(400,'Policy must specify every ticket item type')
    for typ,roles in v.approvers.items():
        if not roles or not set(roles).issubset(set(ROLES)):raise HTTPException(400,'Invalid approval roles')
        if _owner_only_kind(typ) and set(roles)!={'admin'}:
            raise HTTPException(400,'Only admin (owner) may approve schema changes')
    data={t:sorted(set(roles)|{'admin'}) for t,roles in v.approvers.items()}
    entry=db.get(Config,'ticket_approvers')
    if entry: entry.value=json.dumps(data)
    else: db.add(Config(key='ticket_approvers',value=json.dumps(data)))
    add_audit(db,'policy','ticket',0,'Ticket approval policies updated',actor=user.username)
    db.commit();return policy(db)

@app.get('/api/my-approval-rights')
def my_approval_rights(user:User=Depends(current_user),db:Session=Depends(get_db)):
    """What this person's role may approve, in plain words (not a new permission: it only reads the existing rules)."""
    from .tickets import effective_limits,approved_this_month_paise
    labels=sorted({t.replace('_',' ') for t in ITEM_TYPES if can_review(db,user.role,t)})
    limit,monthly=effective_limits(db,user.id,user.role)
    monthly=monthly if limit else 0
    return {'role':user.role,'can_approve_everything':user.role=='admin','can_approve':labels,
            'money_limit_rupees':(limit/100 if limit else None) if user.role=='manager' else None,
            'monthly_total_rupees':monthly/100 if monthly else None,'approved_this_month_rupees':approved_this_month_paise(db,user.id)/100 if monthly else None,
            'own_entry_rule':'Money entries you made yourself must be approved by someone else'+(' (only the owner may approve their own).' if user.role!='admin' else '; as the owner you may approve your own.')}

class ApprovalLimitIn(BaseModel):
    manager_per_transaction_paise: int=Field(ge=0,le=10**12,strict=True)
    monthly_per_manager_paise: int | None=Field(default=None,ge=0,le=10**12,strict=True)   # None keeps what is stored

@app.get('/api/approval-limits')
def get_approval_limits(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    from .tickets import manager_limit_paise,manager_monthly_paise
    return {'manager_per_transaction_paise':manager_limit_paise(db),'monthly_per_manager_paise':manager_monthly_paise(db)}

def _load_limit_settings(db):
    import json
    entry=db.get(Config,'approval_limits')
    try:data=json.loads(entry.value) if entry else {}
    except (ValueError,TypeError):data={}
    return entry,(data if isinstance(data,dict) else {})

def _save_limit_settings(db,entry,data):
    import json
    value=json.dumps(data)
    if entry:entry.value=value
    else:db.add(Config(key='approval_limits',value=value))

@app.put('/api/approval-limits')
def set_approval_limits(v:ApprovalLimitIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Owner only. Lets the Manager role approve cost and payment items up to this amount each (0 switches it off), and
    optionally up to a monthly total each. Personal entries for individual Managers are kept. The two-person rule still
    applies: nobody but the owner approves an entry they made themselves."""
    entry,data=_load_limit_settings(db)
    monthly=v.monthly_per_manager_paise if v.monthly_per_manager_paise is not None else data.get('monthly_per_manager_paise',0)
    data['manager_per_transaction_paise']=v.manager_per_transaction_paise;data['monthly_per_manager_paise']=monthly
    _save_limit_settings(db,entry,data)
    add_audit(db,'policy','ticket',0,f'Approval limit for Managers set to ₹{v.manager_per_transaction_paise/100:,.2f} per transaction'+(' (off)' if not v.manager_per_transaction_paise else '')+(f' and ₹{monthly/100:,.2f} a month each' if monthly else ''),actor=user.username)
    db.commit();return {'manager_per_transaction_paise':v.manager_per_transaction_paise,'monthly_per_manager_paise':monthly}

class PersonLimitIn(BaseModel):
    per_transaction_paise: int=Field(ge=0,le=10**12,strict=True)
    monthly_paise: int=Field(ge=0,le=10**12,strict=True)

def _manager_or_404(db,user_id):
    person=db.get(User,user_id)
    if not person or person.role!='manager':raise HTTPException(404,'Only a Manager can be given approval limits')
    return person

@app.get('/api/approval-limits/people')
def get_person_limits(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Every active Manager with the limits that apply to them, and whether they inherit the role-wide ones."""
    from .tickets import effective_limits,person_entry
    out=[]
    for person in db.scalars(select(User).where(User.role=='manager',User.active.is_(True)).order_by(User.display_name)).all():
        per,monthly=effective_limits(db,person.id,'manager')
        out.append({'user_id':person.id,'username':person.username,'display_name':person.display_name,'per_transaction_paise':per,'monthly_paise':monthly,'inherits_role':person_entry(db,person.id) is None})
    return out

@app.put('/api/approval-limits/people/{user_id}')
def set_person_limits(user_id:int,v:PersonLimitIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Owner only. This Manager's own limits replace the role-wide ones. A per-transaction limit of 0 means they may not approve money; a monthly total of 0 means no monthly cap."""
    person=_manager_or_404(db,user_id)
    entry,data=_load_limit_settings(db)
    people=data.get('people') if isinstance(data.get('people'),dict) else {}
    people[str(person.id)]={'per_transaction_paise':v.per_transaction_paise,'monthly_paise':v.monthly_paise}
    data['people']=people;_save_limit_settings(db,entry,data)
    add_audit(db,'policy','user',person.id,f'Approval limits for {person.username} set to ₹{v.per_transaction_paise/100:,.2f} per transaction'+(f' and ₹{v.monthly_paise/100:,.2f} a month' if v.monthly_paise else ' with no monthly total')+(' (cannot approve money)' if not v.per_transaction_paise else ''),actor=user.username)
    db.commit();return {'user_id':person.id,'per_transaction_paise':v.per_transaction_paise,'monthly_paise':v.monthly_paise,'inherits_role':False}

@app.delete('/api/approval-limits/people/{user_id}')
def clear_person_limits(user_id:int,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Owner only. Takes the Manager back to the role-wide limits."""
    person=_manager_or_404(db,user_id)
    entry,data=_load_limit_settings(db)
    people=data.get('people') if isinstance(data.get('people'),dict) else {}
    people.pop(str(person.id),None);data['people']=people;_save_limit_settings(db,entry,data)
    add_audit(db,'policy','user',person.id,f'Approval limits for {person.username} cleared: they follow the role-wide limits again',actor=user.username)
    db.commit();return {'user_id':person.id,'inherits_role':True}

def _require_within_monthly_total(db,user,item,decided_at):
    """A Manager's approvals of costs and payments are also held to the owner's optional monthly total. The owner is never held back."""
    from .tickets import effective_limits,approved_this_month_paise,LIMITED_MONEY_TYPES,lock_approver
    if user.role!='manager' or item.item_type not in LIMITED_MONEY_TYPES:return
    lock_approver(db,user.id)
    cap=effective_limits(db,user.id,'manager')[1]
    amount=(item.after_data or {}).get('amount_paise')
    if cap and type(amount) is int and approved_this_month_paise(db,user.id,at=decided_at,exclude_item_id=item.id)+amount>cap:
        raise HTTPException(403,f'This would take your approvals this month past the monthly total the owner set (₹{cap/100:,.0f}). The owner can approve it.')

@app.get('/api/tickets/{ticket_id}')
def ticket_detail(ticket_id:int,user:User=Depends(current_user),db:Session=Depends(get_db),preview_item:int|None=None):
    ticket=db.get(ApprovalTicket,ticket_id)
    if not ticket:raise HTTPException(404,'Ticket not found')
    if user.role not in ('admin','manager') and ticket.submitter_id!=user.id:
        raise HTTPException(403,'Not allowed to view this ticket')
    if user.role == 'manager':
        from .tickets import visible_ticket_query
        if db.scalar(visible_ticket_query(user).where(ApprovalTicket.id == ticket_id)) is None:
            raise HTTPException(404, 'Ticket not found')
    if preview_item is not None:
        from . import work_hub_tickets
        item = db.get(ApprovalTicketItem, preview_item)
        if not item or item.ticket_id != ticket.id or item.item_type != work_hub_tickets.TYPE:
            raise HTTPException(404, 'Work Hub proposal not found.')
        _reviewer_may_see(db, user, item)
        if ticket.status in ('committed', 'reversed') or item.status not in ('pending', 'approved'):
            raise HTTPException(409, 'This proposal is no longer open.')
        try:
            return work_hub_tickets.preview(db, item, user)
        except ValueError:
            raise HTTPException(409, 'Refresh the register and prepare a new proposal.') from None
    return ticket_view(db,user,ticket,include_conversation=True)

def _reviewer_may_see(db,user,item):
    """v0.9.5 (review F13): a reviewer must still be active and allowed on every project
    the item touches, at review time and again at saving."""
    if user is None or not getattr(user,'active',True):
        raise HTTPException(403,'The approver is no longer active')
    check_proposal_access(db,user,item.item_type,item.after_data or {})

REVIEW_AGAIN_MESSAGE = 'This change has been updated. Open it and review again before approving.'


def _lock_ticket_changes(db):
    from .db import lock_history_chain
    # Use the same lock order as saving. SQLite has a single writer and no row locks.
    lock_history_chain(db)
    if db.bind.dialect.name=='sqlite' and not db.connection().connection.driver_connection.in_transaction:
        start_finance_lock(db)


def _lock_chat_draft(db,item):
    expected=review_fingerprint(item)
    _lock_ticket_changes(db)
    current=db.get(ApprovalTicketItem,item.id,with_for_update=True,populate_existing=True)
    ticket=db.get(ApprovalTicket,item.ticket_id,populate_existing=True)
    if not current or expected!=review_fingerprint(current) or ticket.status in ('committed','reversed'):
        raise HTTPException(409,'This draft has changed. Open it and check the latest details before editing.')


def _item_for_review(db:Session,item_id:int,user:User,approving:bool=False,expected=None):
    _lock_ticket_changes(db)
    item=db.get(ApprovalTicketItem,item_id,with_for_update=True,populate_existing=True)
    if not item:raise HTTPException(404,'Ticket item not found')
    ticket=db.get(ApprovalTicket,item.ticket_id)
    if ticket.status in ('committed','reversed'):raise HTTPException(409,'Ticket already finalized')
    if not can_review(db,user.role,item.item_type,item,user_id=user.id):raise HTTPException(403,'Your role may not review this item')
    _reviewer_may_see(db,user,item)
    if approving:
        _require_second_person(ticket,item,user)
        if (expected is not None or item.last_edited_by is not None) and expected!=review_fingerprint(item):
            raise HTTPException(409,REVIEW_AGAIN_MESSAGE)
    return ticket,item

# Money entries a person types in. Bank-statement lines, setup and reversal items are not flagged (one audit row per bank line would swamp the log).
OWNER_FLAGGED_ENTRY_TYPES=('record_cost','update_cost','record_payment','legacy_money_action','finance_text_entry','finance_bill','finance_direct_bill','finance_direct_bill_payment','finance_payment','finance_po','finance_advance','finance_expense','finance_reimburse_staff')

def _flag_owner_self_approval(db,user,ticket,item):
    """The owner may approve their own money entry; it is recorded so it can be reviewed later."""
    if item.item_type in OWNER_FLAGGED_ENTRY_TYPES and any(is_owner_self_approval(user.role,user.id,author)
                                                            for author in (ticket.submitter_id,item.last_edited_by)):
        add_audit(db,'owner_self_approval','ticket',ticket.id,f'Owner approved their own money entry (ticket #{ticket.id}, {item.item_type.replace("_"," ")})',actor=user.username)

def _require_second_person(ticket,item,user):
    """The submitter and the last person to change the values need a separate reviewer."""
    if item.item_type in MONEY_ITEM_TYPES:
        if is_own_entry(user.role,user.id,ticket.submitter_id):
            raise HTTPException(403,OWN_TICKET_MESSAGE)
        if is_own_entry(user.role,user.id,item.last_edited_by):
            raise HTTPException(403,'Ask someone else to approve this money entry because you changed its details.')

def _item_for_edit(db:Session,item_id:int,user:User):
    _lock_ticket_changes(db)
    item=db.get(ApprovalTicketItem,item_id,with_for_update=True,populate_existing=True)
    if not item:raise HTTPException(404,'Ticket item not found')
    ticket=db.get(ApprovalTicket,item.ticket_id)
    if ticket.status in ('committed','reversed'):raise HTTPException(409,'Ticket finalized')
    if not can_review(db,user.role,item.item_type,item,user_id=user.id) and not (ticket.submitter_id==user.id and item.status in ('pending','returned')):
        raise HTTPException(403,'Only a reviewer or the draft submitter may edit')
    if item.item_type in RETIRED_TRACKER_KINDS:
        raise HTTPException(422, BOOKS_ENTRY_MESSAGE)
    return ticket,item

@app.post('/api/tickets/items/{item_id}/approve')
def approve_ticket_item(item_id:int,v:TicketDecisionIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    ticket,item=_item_for_review(db,item_id,user,approving=True,expected=v.review_fingerprint)
    if item.status=='rejected':raise HTTPException(409,'Rejected item cannot be approved; edit it first')
    if item.status=='returned':raise HTTPException(409,'This item was returned for correction; it can be approved after the person sends it again')
    # Final validation repeats in the actual commit transaction.
    try:
        from .finance_review import refresh
        refresh(db,item)
        validate_item(db,item)
    except ValueError as ex:
        raise HTTPException(422,f'Cannot approve invalid item: {ex}')
    if any('possible_duplicate' in str(x).casefold() or 'near_match_existing' in str(x).casefold() for x in (item.flags or [])) and 'duplicate reviewed' not in v.note.casefold():
        raise HTTPException(409,'Potential duplicate. Add reviewer note: duplicate reviewed, followed by your reason to proceed.')
    if any(any(word in str(x).casefold()for word in ('unusually_high_amount','amount_from_file'))for x in (item.flags or []))and 'amount confirmed'not in v.note.casefold():
        raise HTTPException(409,'Unusually high amount. Add reviewer note: amount confirmed, with supporting explanation.')
    decided_at=now()
    _require_within_monthly_total(db,user,item,decided_at)
    _flag_owner_self_approval(db,user,ticket,item)
    item.status='approved';item.decided_by=user.id;item.decided_at=decided_at;item.review_note=v.note
    ticket.status='in_review'
    add_audit(db,'approve_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: approved proposed item',actor=user.username)
    log_decision(db,ticket,user,f'approved the {item_title(db,item)}'+(f' (note: {v.note.strip()})' if v.note.strip() else ''))
    db.commit();return ticket_view(db,user,ticket)

@app.post('/api/tickets/items/{item_id}/reject')
def reject_ticket_item(item_id:int,v:TicketDecisionIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    ticket,item=_item_for_review(db,item_id,user)
    item.status='rejected';item.decided_by=user.id;item.decided_at=now();item.review_note=v.note
    ticket.status='in_review'
    add_audit(db,'reject_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: rejected proposed item',actor=user.username)
    log_decision(db,ticket,user,f'rejected the {item_title(db,item)}'+(f': {v.note.strip()}' if v.note.strip() else ''))
    db.commit();return ticket_view(db,user,ticket)

@app.post('/api/tickets/{ticket_id}/reject-all')
def reject_ticket(ticket_id:int,v:TicketDecisionIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """Refuse everything still waiting in one request. The same checks as refusing each item; if one may not be refused, none is."""
    ids=db.scalars(select(ApprovalTicketItem.id).where(ApprovalTicketItem.ticket_id==ticket_id,
                   ApprovalTicketItem.status.in_(('pending','returned'))).order_by(ApprovalTicketItem.id)).all()
    if not ids:raise HTTPException(409,'Nothing in this request is waiting for a decision')
    decided_at=now()
    for item_id in ids:
        ticket,item=_item_for_review(db,item_id,user)
        if item.status not in ('pending','returned'):raise HTTPException(409,REVIEW_AGAIN_MESSAGE)
        item.status='rejected';item.decided_by=user.id;item.decided_at=decided_at;item.review_note=v.note
        add_audit(db,'reject_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: rejected proposed item',actor=user.username)
    ticket.status='in_review'
    log_decision(db,ticket,user,f'rejected all {len(ids)} changes'+(f': {v.note.strip()}' if v.note.strip() else ''))
    db.commit();return ticket_view(db,user,ticket)

@app.post('/api/tickets/{ticket_id}/withdraw')
def withdraw_ticket(ticket_id:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """The person who sent a request takes it back while nobody has approved it. It stays in the history as taken back."""
    from .tickets import WITHDRAWN_NOTE
    _lock_ticket_changes(db)
    ticket=db.get(ApprovalTicket,ticket_id,with_for_update=True,populate_existing=True)
    if not ticket or (ticket.submitter_id!=user.id and user.role!='admin'):raise HTTPException(404,'Request not found')
    if ticket.submitter_id!=user.id:raise HTTPException(403,'Only the person who sent this request can take it back. You can reject it.')
    if ticket.status in ('committed','reversed'):raise HTTPException(409,'This request is already saved, so it cannot be taken back.')
    items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id)).all()
    if any(i.status=='approved' for i in items):raise HTTPException(409,'Part of this request is already approved. Ask the approver to reject the rest.')
    open_items=[i for i in items if i.status in ('pending','returned')]
    if not open_items:raise HTTPException(409,'This request is already decided.')
    for item in open_items:
        item.status='rejected';item.decided_by=user.id;item.review_note=WITHDRAWN_NOTE
    ticket.status='in_review'
    add_audit(db,'withdraw_ticket','ticket',ticket.id,f'Request #{ticket.id} taken back by the person who sent it',actor=user.username)
    log_decision(db,ticket,user,'took this request back')
    db.commit();return ticket_view(db,user,ticket)

@app.post('/api/tickets/items/{item_id}/return')
def return_ticket_item(item_id:int,v:TicketDecisionIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """A reviewer sends an item back for correction, with a reason. The submitter fixes it and sends it again."""
    ticket,item=_item_for_review(db,item_id,user)
    if item.status!='pending':raise HTTPException(409,'Only an item waiting for approval can be returned')
    if len(v.note.strip())<3:raise HTTPException(400,'Say what needs correcting, so the person knows what to fix')
    if ticket.submitter_id==user.id and user.role!='admin':raise HTTPException(403,'Ask someone else to review your own entry')
    item.status='returned';item.decided_by=user.id;item.decided_at=now();item.review_note=v.note.strip()
    ticket.status='in_review'
    add_audit(db,'return_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: item returned for correction',actor=user.username)
    log_decision(db,ticket,user,f'returned the {item_title(db,item)} for correction: {v.note.strip()}')
    db.commit();return ticket_view(db,user,ticket)

@app.post('/api/tickets/items/{item_id}/resubmit')
def resubmit_ticket_item(item_id:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    """The person who made the entry sends a returned item again (after fixing it, or as it is)."""
    _lock_ticket_changes(db)
    item=db.get(ApprovalTicketItem,item_id,with_for_update=True,populate_existing=True)
    if not item:raise HTTPException(404,'Ticket item not found')
    ticket=db.get(ApprovalTicket,item.ticket_id)
    if ticket.status in ('committed','reversed'):raise HTTPException(409,'Ticket already finalized')
    if item.status!='returned':raise HTTPException(409,'Only an item returned for correction can be sent again')
    if ticket.submitter_id!=user.id and user.role!='admin':raise HTTPException(403,'Only the person who made this entry can send it again')
    try:validate_item(db,item)
    except ValueError as ex:db.rollback();raise HTTPException(422,str(ex))
    item.status='pending';item.decided_by=None
    ticket.status='in_review'
    add_audit(db,'resubmit_ticket_item','ticket_item',item.id,f'Ticket #{ticket.id}: item sent again after correction',actor=user.username)
    log_decision(db,ticket,user,f'sent the {item_title(db,item)} again after correction')
    db.commit();return ticket_view(db,user,ticket)

def _validate_edited_bill_payment(db, ticket, item, after):
    from .accounting_kernel import validate_finance_item
    from .bill_payment_drafts import check_reservation, complete
    from .purchase_path import enforce

    if after.get('idempotency_key') != (item.after_data or {}).get('idempotency_key'):
        raise HTTPException(422, 'Keep the original payment request reference.')
    if complete(after):
        try:
            enforce(db, item.item_type, after)
            validate_finance_item(db, item.item_type, after, db.get(User, ticket.submitter_id))
            check_reservation(db, item.item_type, after, skip_item_id=item.id)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error


@app.patch('/api/tickets/items/{item_id}')
def edit_ticket_item(item_id:int,v:TicketEditIn,user:User=Depends(current_user),db:Session=Depends(get_db)):
    ticket = _apply_ticket_edit(item_id, v, user, db)
    db.commit()
    return ticket_view(db, user, ticket)


def _apply_ticket_edit(item_id, v, user, db):
    """Apply normal ticket validation and audit. The caller owns the transaction."""
    ticket,item=_item_for_edit(db,item_id,user)
    # Only replace values; do not permit mutation of identity, item type, or provenance.
    allowed=ALLOWED_FIELDS
    if not isinstance(v.after,dict) or set(v.after)-allowed[item.item_type] or (item.item_type.startswith('update_') and v.after.get('id')!=item.after_data.get('id')):
        raise HTTPException(422,'Unknown or forbidden fields')
    from . import work_hub_tickets
    if item.item_type == work_hub_tickets.TYPE:
        try:
            work_hub_tickets.validate(db, item, after=v.after)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    if item.item_type=='intake_file_accept':
        if v.after.get('intake_id')!=(item.after_data or {}).get('intake_id'):
            raise HTTPException(422,'Keep the original Inbox source; start a new draft instead')
        from . import intake_wiring as W
        try:W.validate_file_accept(db,v.after,actor=user)
        except ValueError as ex:raise HTTPException(422,str(ex))
    if item.item_type=='reverse_saved_ticket' and any(v.after.get(k)!=(item.after_data or {}).get(k)for k in ('original_ticket_id','expected_digest')):
        raise HTTPException(422,'Keep the original saved ticket and fingerprint')
    if item.item_type in BOOKS_BILL_PAYMENT_KINDS:
        _validate_edited_bill_payment(db, ticket, item, v.after)
    from . import bill_photo
    if bill_photo.is_photo_bill(item.item_type, item.field_evidence):
        try:v.after=bill_photo.after_edit(db, item.after_data or {}, v.after)
        except ValueError as ex:raise HTTPException(422,str(ex)) from None
    if item.item_type == 'finance_expense':
        from .books_chat import is_ask_expense, set_expense_account
        from .expense_entry import submitter, validate
        if any(v.after.get(k) != (item.after_data or {}).get(k) for k in ('request_key', 'site_expense', 'receipt_intake_id')):
            raise HTTPException(422, 'Keep the original expense reference.')
        try:
            actor = submitter(db, item)
            if is_ask_expense(v.after):
                from .books_chat import clean_new_supplier, settle_payee
                if v.after.get('suggested_vendor_name') not in (None, '', (item.after_data or {}).get('suggested_vendor_name')):
                    v.after['suggested_vendor_name'] = clean_new_supplier(db, user, v.after['suggested_vendor_name'])
                settle_payee(item.after_data, v.after)
                set_expense_account(db, actor, v.after)
            validate(db, v.after, actor)
        except ValueError as ex:
            raise HTTPException(422, str(ex)) from ex
    if item.item_type == 'finance_reverse_expense' and v.after.get('expense_id') != (item.after_data or {}).get('expense_id'):
        raise HTTPException(422, 'Keep the original expense. Open a new reversal to choose another.')
    if item.item_type == 'finance_correct_expense' and any(
        v.after.get(field) != item.after_data.get(field) for field in ('expense_id', 'before_amount_paise')
    ):
        raise HTTPException(422, 'Keep the original expense and amount. Open a new correction to choose another.')
    if item.item_type == 'finance_reimburse_staff':
        from .expense_entry import submitter
        from .staff_reimbursements import validate_payment
        if any(v.after.get(k) != (item.after_data or {}).get(k) for k in ('request_key', 'claim_id')):
            raise HTTPException(422, 'Keep the original claim and payment reference.')
        try:
            validate_payment(db, v.after, submitter(db, item))
        except ValueError as ex:
            raise HTTPException(422, str(ex)) from ex
    from . import people_rules
    if item.item_type in people_rules.PEOPLE_TYPES:
        # A changed people request meets the same rules as a new one (leave dates, balances, overlaps).
        if item.item_type==people_rules.LEAVE_REQUEST_TYPE and v.after.get('user_id')!=(item.after_data or {}).get('user_id'):
            raise HTTPException(422,'Keep the person the leave is for. Ask for leave again to choose someone else.')
        from types import SimpleNamespace
        try:people_rules.validate(db,SimpleNamespace(id=item.id,ticket_id=item.ticket_id,item_type=item.item_type,after_data=dict(v.after)))
        except ValueError as ex:raise HTTPException(422,str(ex)) from None
    if item.item_type=='metadata_import':
        from . import native_imports as N, intake_wiring as W
        old=item.after_data or {}
        if old.get('type_key') in N.FIELDS or v.after.get('type_key') in N.FIELDS:
            if any(v.after.get(k)!=old.get(k) for k in ('intake_id','type_key')):
                raise HTTPException(422,'Keep the original import file and kind of record')
            try:
                N.check_actor(db,user,v.after.get('type_key'),v.after.get('project_id'))
                W.validate_import(db,v.after)
            except ValueError as ex:raise HTTPException(422,str(ex))
    if item.item_type in coa.CHART_TYPES:
        from . import chart_card
        try:chart_card.edit(db,user,ticket,item,v.after,v.note)
        except ValueError as ex:db.rollback();raise HTTPException(422,str(ex))
        return ticket
    if item.item_type=='metadata_record':
        from . import graph_card
        if graph_card.is_universal(db.get(RecordType,str((item.after_data or {}).get('type_key') or ''))):
            try:graph_card.edit(db,user,ticket,item,v.after,v.note)
            except ValueError as ex:db.rollback();raise HTTPException(422,str(ex))
            return ticket
    if item.item_type=='generic_record' and v.after.get('record_type')!=(item.after_data or {}).get('record_type'):
        raise HTTPException(422,'The kind of record cannot be changed; reject this draft instead')
    built=db.get(RecordType,str(v.after.get('record_type') or '')) if item.item_type=='generic_record' else None
    if built is not None:
        # v0.9.0: typed values are checked against the approved design as they are entered.
        if built.status!='active':raise HTTPException(422,built.title+' is no longer accepted')
        if not isinstance(v.after.get('data') or {},dict):raise HTTPException(422,'Record details must be a set of fields')
        try:v.after['data']={k:rtypes.coerce_field(built,k,x) for k,x in (v.after.get('data') or {}).items()}
        except ValueError as ex:raise HTTPException(422,str(ex))
        v.after['data']={k:x for k,x in v.after['data'].items() if x is not None}
        if rtypes.is_no_project(v.after.get('project')):v.after['project']=rtypes.NO_PROJECT
        elif v.after.get('project') and not resolve_project(db,v.after['project']):raise HTTPException(422,'Project not found')
    if not (item.item_type=='generic_record' and rtypes.is_no_project(v.after.get('project'))):
        check_proposal_access(db,user,item.item_type,v.after)
    old=dict(item.after_data)
    item.after_data=dict(v.after)
    evidence=dict(item.field_evidence or {})
    for field,value in v.after.items():
        if value!=old.get(field):evidence[field]={'marker':'edited','source_words':None,'message_id':None,'previous':old.get(field)}
    if item.item_type=='generic_record':
        od,nd=old.get('data') or {},v.after.get('data') or {}
        for k in set(od)|set(nd):
            if od.get(k)!=nd.get(k):evidence['data.'+k]={'marker':'edited','source_words':None,'message_id':None,'previous':od.get(k)}
    item.field_evidence=evidence
    if item.after_data!=old:item.last_edited_by=user.id
    item.status='pending';item.decided_by=None;item.review_note=v.note
    item.flags=review_flags(db,item.item_type,item.after_data)+['Edited by reviewer; requires reapproval']
    ticket.status='in_review'
    audit_edit = f'Ticket #{ticket.id} item edited.'
    if item.item_type not in form_fields.PRIVATE_TYPES:
        audit_edit += f' Previous proposal: {json.dumps(old,ensure_ascii=False)[:260]}'
    add_audit(db, 'edit_ticket_item', 'ticket_item', item.id, audit_edit, actor=user.username)
    changes=item_changes(db,item.item_type,old,item.after_data)
    log_decision(db,ticket,user,f'edited the {item_title(db,item)}: '+('; '.join(changes) if changes else 'no values changed')
                 +(f' (note: {v.note.strip()})' if v.note.strip() else ''))
    return ticket

@app.post('/api/tickets/{ticket_id}/commit')
def commit_ticket(ticket_id:int,user:User=Depends(current_user),db:Session=Depends(get_db)):
    from .intake_documents import evidence_operation
    with evidence_operation(db):
        return _commit_ticket(ticket_id,user,db)


def _commit_ticket(ticket_id,user,db):
    # All approved items apply in exactly ONE DB transaction. Rejected items are omitted.
    try:
        _lock_ticket_changes(db)
        ticket=db.get(ApprovalTicket,ticket_id,with_for_update=True,populate_existing=True)
        if not ticket:raise HTTPException(404,'Ticket not found')
        if ticket.status=='committed':raise HTTPException(409,'Already committed')
        if ticket.status=='reversed':raise HTTPException(409,'This change was already undone')
        items=db.scalars(select(ApprovalTicketItem).where(ApprovalTicketItem.ticket_id==ticket.id)
                         .order_by(ApprovalTicketItem.id).with_for_update().execution_options(populate_existing=True)).all()
        if not items:raise HTTPException(409,'Ticket has no items')
        if any(i.status not in ('approved','rejected') for i in items):
            raise HTTPException(409,'Decide every item before committing')
        approved=[i for i in items if i.status=='approved']
        # v0.9.14: a chart is installed, then suggested accounts opened, before the entries that use them.
        approved.sort(key=lambda i:({'finance_install_chart':0,'finance_open_account':1,'metadata_pack_install':0,
                                     'metadata_type':0,'metadata_type_adopt':0,'metadata_relation':1}.get(i.item_type,2),i.id))
        from .accounting_kernel import prepare_bank_review
        prepare_bank_review(db,approved,user)
        for item in approved:
            if not can_review(db,user.role,item.item_type,item,user_id=user.id):
                raise HTTPException(403,'Your role cannot commit this item type')
            if not item.decided_by:raise HTTPException(403,'Approved item is missing a reviewer')
            decider=db.get(User,item.decided_by)
            _reviewer_may_see(db,decider,item)
            _reviewer_may_see(db,user,item)
            # Preserve the save-time check even when somebody else saves the change.
            if item.item_type in MONEY_ITEM_TYPES and is_own_entry(decider.role,decider.id,ticket.submitter_id):
                raise HTTPException(403,SUBMITTER_APPROVED_MESSAGE)
            _require_second_person(ticket,item,decider)
        db.info.update(write_source='ai:ticket-commit',ai_origin=True,
                       ticket_commit=True,ticket_id=ticket.id)
        results=[]
        for item in approved:
            db.info['ticket_item_id']=item.id
            db.info['source_message_id']=item.source_message_id
            results.append(apply_item(db,item,user.username))
        from .budget_rules import log_posted_breaches
        log_posted_breaches(db, approved, results)
        ticket.status='committed';ticket.committed_at=now()
        add_audit(db,'commit_ticket','ticket',ticket.id,
                  f'Committed {len(results)} approved items; skipped {len(items)-len(results)} rejected items',actor=user.username)
        skipped=len(items)-len(results)
        record_content_fingerprint(db,ticket,items,user.username)
        # v0.9.0: the conversation is frozen here. Later messages are marked "after saving".
        saved=log_decision(db,ticket,user,f"saved {len(results)} {'record' if len(results)==1 else 'records'}"
                           +(f' ({skipped} not saved)' if skipped else ''))
        if saved:ticket.committed_through_message_id=saved.id
        db.commit()
        # A client drafted ahead of its project is saved first but listed last, so the first record is what was asked for.
        listed = list(zip(approved, results))
        if any(i.item_type == 'create_project' for i in approved):
            listed.sort(key=lambda pair: pair[0].item_type == 'create_client')
        out={'ticket_id':ticket.id,'status':'committed','committed_records':[r for _, r in listed],'rejected_items':skipped}
        if any(i.item_type=='propose_data_type' for i in approved):
            out['waiting_check']=run_waiting_check(db,user)
        return out
    except HTTPException:
        db.rollback();raise
    except (ValueError,PermissionError,IntegrityError,OperationalError) as ex:
        db.rollback()
        raise HTTPException(409,f'Nothing was saved, because one part could not be: {str(ex)[:350]}' if isinstance(ex,(ValueError,PermissionError)) else 'Nothing was saved. Something else changed the same records at that moment. Refresh, check the request and approve it again.')
    finally:
        for key in ('ticket_commit','ticket_id','ticket_item_id','source_message_id','ai_origin','finance_created'):
            db.info.pop(key,None)

@app.post('/api/tickets/{ticket_id}/reverse')
def reverse_ticket(ticket_id:int,v:ReversalIn,user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Propose a compensating ticket. The saved creation stays intact until review."""
    from .ticket_reversal import plan
    if not db.get(ApprovalTicket,ticket_id):raise HTTPException(404,'Ticket not found')
    try:
        _,_,digest=plan(db,ticket_id)
        return _manual_draft(db,user,'reverse_saved_ticket',{'original_ticket_id':ticket_id,'reason':v.reason,'expected_digest':digest},'Requested undo of saved ticket #'+str(ticket_id)+': '+v.reason)
    except ValueError as ex:
        db.rollback();raise HTTPException(409,'Reversal blocked; nothing changed: '+str(ex)[:260])

@app.get('/api/export')
def export_data(user:User=Depends(permit('admin')),db:Session=Depends(get_db)):
    """Provider-independent JSON snapshot. Not a substitute for tested DB backups."""
    from fastapi.responses import Response
    from .ledger_export import posted_ledger
    def serialize(model, fields):
        return [{field:(getattr(row,field).isoformat() if isinstance(getattr(row,field),datetime) else getattr(row,field)) for field in fields}
                for row in db.scalars(select(model)).all()]
    data={
      'format':'studioos-export-v2','currency':'INR','amount_unit':'paise',
      'exported_at':datetime.now(timezone.utc).isoformat(),
      'ledger':posted_ledger(db),
      'projects':serialize(Project,['id','name','client','client_id','company_id','stage','budget_paise','approved_budget_paise',
                                    'budget_status','contract_value_paise','contract_status','project_code','cost_centre',
                                    'location','client_phone','deleted_at','created_at']),
      'tasks':serialize(Task,['id','project_id','title','assignee','due_date','status','created_at']),
      'costs':serialize(Cost,['id','project_id','kind','title','vendor','amount_paise','status','created_at']),
      'payments':serialize(Payment,['id','project_id','cost_id','amount_paise','status','idempotency_key','created_at']),
      'site_reports':serialize(SiteReport,['id','project_id','note','created_at']),
      'documents':serialize(Document,['id','project_id','name','relative_path','doc_type','category','size_bytes','created_at']),
      'schema_suggestions':serialize(SchemaSuggestion,['id','idea','status','created_at']),
      'audit_events':serialize(Audit,['id','actor','action','entity_type','entity_id','description','created_at']),
      'financial_adjustments':serialize(FinancialAdjustment,['id','cost_id','delta_paise','reason','created_by','created_at']),
      'payment_reversals':serialize(PaymentReversal,['id','payment_id','reason','created_by','created_at']),
      'chat_messages':serialize(ChatMessage,['id','session_id','user_id','speaker','content','created_at']),
      'context_summaries':serialize(ContextSummary,['id','session_id','through_message_id','summary','created_at']),
      'write_journal':serialize(WriteJournal,['id','source','original_chat_message_id','entity_type','entity_id','operation','created_at'])}
    return Response(content=json.dumps(data,ensure_ascii=False,indent=2),media_type='application/json',
       headers={'Content-Disposition':'attachment; filename="studioos-export.json"'})

@app.get('/api/schema-suggestions')
def schema_suggestions(user:User=Depends(permit('admin','manager')),db:Session=Depends(get_db)):
    return [{"id":s.id,"idea":s.idea,"status":s.status} for s in db.scalars(select(SchemaSuggestion).order_by(SchemaSuggestion.id.desc())).all()]

# v0.9.3: AI connector (MCP) endpoint and connector keys. Off unless STUDIOOS_MCP_ENABLED=true.
from .mcp_routes import router as mcp_router
app.include_router(mcp_router)

# Client portal routers go last so the registration order of every existing route stays as reviewed.
from .client_portal_routes import router as client_portal_router
app.include_router(client_portal_router)
from .client_portal_content import router as client_portal_content_router
app.include_router(client_portal_content_router)
from .client_portal_chat import router as client_portal_chat_router
app.include_router(client_portal_chat_router)
from .client_portal_ui import router as client_portal_ui_router
app.include_router(client_portal_ui_router)
from .client_portal_conversations import router as client_portal_conversations_router
app.include_router(client_portal_conversations_router)
from .client_portal_money import router as client_portal_money_router
app.include_router(client_portal_money_router)
from .client_portal_staff import router as client_portal_staff_router
app.include_router(client_portal_staff_router)
from .work_mgmt_routes import router as work_mgmt_router  # noqa: E402
app.include_router(work_mgmt_router)
from .schedule_routes import router as schedule_router   # the plan with links, critical path, baselines, imports and weekly workload
app.include_router(schedule_router)
from .passkey_routes import router as passkey_router
app.include_router(passkey_router)
from .passkey_enrol_routes import router as passkey_enrol_router
app.include_router(passkey_enrol_router)
from .client_passkey_routes import router as client_passkey_router
app.include_router(client_passkey_router)
from .studio_facts import router as studio_facts_router   # one place for the shared values screens use
app.include_router(studio_facts_router)
# AI Chat V2 routes go last so every older route keeps its place in the order (tests/test_api_surface_snapshot.py).
from .ai_turn_routes import router as ai_turn_router
app.include_router(ai_turn_router)
from .ai_draft_routes import router as ai_draft_router
app.include_router(ai_draft_router)
from .project_updates import router as project_updates_router   # written updates, waiting on client, pins
app.include_router(project_updates_router)
from .record_social import router as record_social_router
app.include_router(record_social_router)
