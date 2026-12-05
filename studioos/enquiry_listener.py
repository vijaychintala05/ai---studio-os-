"""The PUBLIC website-enquiry listener: the only thing the website talks to.

It is a separate tiny app, not the StudioOS app. It has one route, POST /enquiry (plus the browser's OPTIONS check), and every
other address is "Not found" because nothing else exists in it. A visitor's enquiry becomes a quarantined inbox item; nothing is
created, saved or approved from here. It does nothing at all until STUDIOOS_ENQUIRY_ENABLED=true."""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from html import escape

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from .db import SessionLocal  # noqa: F401  (imported first: the database module must load before the routes below)
from .auth_routes import client_ip
from . import website_enquiry as W

TURNSTILE_URL = 'https://challenges.cloudflare.com/turnstile/v0/siteverify'
SAFE_HEADERS = {
    'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'",
}

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware('http')
async def safe_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in SAFE_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


def _verify_turnstile(secret: str, token: str, ip: str) -> bool:
    """Cloudflare Turnstile (a free robot check). Fails closed: any problem counts as not verified."""
    if not token or len(token) > 2048:
        return False
    body = urllib.parse.urlencode({'secret': secret, 'response': token, 'remoteip': ip}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TURNSTILE_URL, data=body), timeout=5) as response:
            return json.loads(response.read().decode()).get('success') is True
    except (OSError, ValueError):
        return False


verify_turnstile = _verify_turnstile


def _cors(origin: str) -> dict:
    return {'Access-Control-Allow-Origin': origin, 'Vary': 'Origin'}


def _page(title: str, message: str, status: int = 200) -> HTMLResponse:
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            f'initial-scale=1"><title>{escape(title)}</title></head><body><h1>{escape(title)}</h1><p>{escape(message)}</p>'
            '</body></html>')
    return HTMLResponse(html, status_code=status)


def _fail(form: bool, status: int, message: str, headers: dict) -> Response:
    if form:
        response = _page('We could not send your enquiry', message, status)
        response.headers.update(headers)
        return response
    return JSONResponse({'error': message}, status_code=status, headers=headers)


async def _body(request: Request) -> bytes | None:
    declared = request.headers.get('content-length', '')
    if declared.isdigit() and int(declared) > W.MAX_BODY:
        return None
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > W.MAX_BODY:
            return None
        chunks.append(chunk)
    return b''.join(chunks)


def _parse(kind: str, raw: bytes) -> dict | None:
    try:
        if kind == 'application/json':
            data = json.loads(raw.decode('utf-8'))
            return data if isinstance(data, dict) else None
        fields = urllib.parse.parse_qs(raw.decode('utf-8', 'replace'), keep_blank_values=True, max_num_fields=30)
        return {key: values[0] for key, values in fields.items()}
    except (ValueError, UnicodeDecodeError):
        return None


@app.options('/enquiry')
async def preflight(request: Request):
    origin = request.headers.get('origin', '').rstrip('/')
    if not W.enabled() or origin.casefold() not in W.allowed_origins():
        return Response(status_code=403)
    return Response(status_code=204, headers={**_cors(origin), 'Access-Control-Allow-Methods': 'POST',
                                              'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Max-Age': '600'})


@app.post('/enquiry')
async def enquiry(request: Request):
    if not W.enabled():
        return JSONResponse({'detail': 'Not found'}, status_code=404)
    kind = request.headers.get('content-type', '').split(';')[0].strip().lower()
    form = kind == 'application/x-www-form-urlencoded'
    origin = request.headers.get('origin', '').rstrip('/')
    headers = _cors(origin) if origin else {}
    if origin and origin.casefold() not in W.allowed_origins():
        return _fail(form, 403, 'This form can only be sent from our website.', {})
    if kind not in ('application/json', 'application/x-www-form-urlencoded'):
        return _fail(False, 415, 'Unsupported content type.', headers)
    raw = await _body(request)
    if raw is None:
        return _fail(form, 413, 'That message is too large.', headers)
    data = _parse(kind, raw)
    if data is None:
        return _fail(form, 400, 'We could not read that form.', headers)
    from starlette.concurrency import run_in_threadpool
    ip = client_ip(request)
    secret = os.getenv('STUDIOOS_ENQUIRY_TURNSTILE_SECRET', '').strip()
    if secret and not await run_in_threadpool(verify_turnstile, secret, str(data.get('cf-turnstile-response') or ''), ip):
        return _fail(form, 400, 'Please complete the robot check and try again.', headers)

    def _save_enquiry():
        with SessionLocal() as db:
            db.info['write_source'] = 'webhook:website'
            try:
                W.accept(db, data, ip)
                db.commit()
                return None
            except W.EnquiryError as error:
                db.rollback()
                return (422, str(error))
            except W.Refused as error:
                db.rollback()
                return (error.status, str(error))

    err = await run_in_threadpool(_save_enquiry)
    if err is not None:
        return _fail(form, err[0], err[1], headers)
    if form:
        thanks = os.getenv('STUDIOOS_ENQUIRY_THANKS_URL', '').strip()
        if thanks.startswith('https://'):
            return Response(status_code=303, headers={**headers, 'Location': thanks})
        response = _page('Thank you', 'We have your enquiry and will get back to you soon.')
        response.headers.update(headers)
        return response
    return JSONResponse({'received': True}, headers=headers)
