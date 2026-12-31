"""Admin view of metered usage and opt-in routing for the selected provider."""
from datetime import datetime, timedelta, timezone
import json
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from . import ai_usage
from .db import ChatFeedback, ChatMessage, Config, User, add_audit
from .deps import get_db
from .security import permit

router = APIRouter(prefix='/api/settings/ai-experience')
ADMIN = permit('admin')
from .providers import PROVIDERS as _PROVIDERS, chosen_provider

LIVE_PROVIDERS = tuple(_PROVIDERS)   # every real provider; the offline demo parser is not one
MODEL_NAME = re.compile(r'[A-Za-z0-9._:/-]{1,120}')
COMPLEX = re.compile(r'\b(?:compare|analyse|analyze|explain why|summari[sz]e|step by step|and then)\b', re.I)


class RoutingIn(BaseModel):
    fast_model: str = Field(default='', max_length=120)
    strong_model: str = Field(default='', max_length=120)


def _config_key(provider):
    return f'ai_chat_routing:{provider}'


def configured_routing(db, provider):
    row = db.get(Config, _config_key(provider))
    if row:
        return json.loads(row.value)
    return {'fast_model': '', 'strong_model': ''}


def available_models(provider):
    values = []
    prefix = provider + ':'
    if provider in LIVE_PROVIDERS:
        for key in ai_usage.price_lines():
            if key.startswith(prefix) and MODEL_NAME.fullmatch(name := key[len(prefix):]):
                ai_usage.model_prices(provider, name)
                values.append(name)
    return sorted(values)


def model_for(db, provider, message, *, has_attachment=False):
    if provider not in LIVE_PROVIDERS:
        return None
    row = db.get(Config, _config_key(provider))
    if not row:
        return None
    routing = json.loads(row.value)
    complex_turn = has_attachment or len(message) > 700 or bool(COMPLEX.search(message))
    model = routing['strong_model' if complex_turn else 'fast_model']
    if model and model in available_models(provider):
        return model
    return None


def _operation_summary(db, since):
    from .ai_turn_models import AiTurn

    rows = ai_usage.usage_by_turn(since)
    turn_ids = [row['turn_id'] for row in rows]
    outcomes = {}
    # Keep the SQLite and PostgreSQL query parameter count bounded.
    for i in range(0, len(turn_ids), 400):
        outcomes.update(db.execute(select(AiTurn.id, AiTurn.status)
                                   .where(AiTurn.id.in_(turn_ids[i:i + 400]))).all())
    counts = {key: 0 for key in ('done', 'failed', 'cancelled', 'interrupted', 'running', 'queued', 'unavailable')}
    for turn_id in turn_ids:
        status = outcomes.get(turn_id)
        counts[status if status in counts else 'unavailable'] += 1
    totals = {key: sum(row[key] for row in rows) for key in ('calls', 'charged_micro', 'reserved_micro', 'blocked', 'unresolved')}
    return {
        'outcomes': counts,
        **totals,
        'reported_micro_per_completed': totals['charged_micro'] / counts['done'] if counts['done'] else None,
    }


def _not_helpful(db, admin, recent) -> list[dict]:
    """The latest answers marked not helpful, with the question, so they can be put right. Client names, amounts, phone
    numbers and e-mail addresses are replaced before they are shown."""
    from .agent_chat import _client_names
    from .privacy_mask import Masker
    masker = Masker(_client_names(db, admin))
    out = []
    for reason, when, message_id in db.execute(
            select(ChatFeedback.reason, ChatFeedback.created_at, ChatFeedback.message_id)
            .where(recent, ChatFeedback.rating == 'down')
            .order_by(ChatFeedback.created_at.desc(), ChatFeedback.message_id.desc()).limit(20)):
        answer = db.get(ChatMessage, message_id)
        question = answer and db.scalar(select(ChatMessage).where(
            ChatMessage.session_id == answer.session_id, ChatMessage.speaker == 'user', ChatMessage.id < answer.id)
            .order_by(ChatMessage.id.desc()).limit(1))
        out.append({'reason': masker.mask(reason or ''), 'date': when.date().isoformat(),
                    'question': masker.mask(question.content)[:500] if question else '',
                    'answer': masker.mask(answer.content)[:800] if answer else ''})
    return out


@router.get('')
def quality(_user: User = Depends(ADMIN), db=Depends(get_db)):
    provider = chosen_provider(db)
    from .time_rules import studio_today, studio_zone   # the last seven studio days, as the AI usage day counts
    start = studio_today() - timedelta(days=6)
    recent = ChatFeedback.created_at >= datetime.combine(start, datetime.min.time(), studio_zone()).astimezone(timezone.utc)
    counts = dict(db.execute(
        select(ChatFeedback.rating, func.count()).where(recent).group_by(ChatFeedback.rating)
    ).all())
    reasons = _not_helpful(db, _user, recent)
    from .chat_briefing import admin_status
    from .improve_wiring import _studio_local
    from .db import now
    from . import chat_automations
    local = _studio_local(now())
    briefing = admin_status(db, _user, local.date())
    briefing['automations'] = chat_automations.status(db, _user, local)
    return {'provider': provider, 'models': available_models(provider), 'briefing': briefing, 'routing': configured_routing(db, provider),
            'days': 7, 'usage': ai_usage.usage_report(start.isoformat()), 'operations': _operation_summary(db, start.isoformat()),
            'feedback': counts, 'reasons': reasons}


@router.post('/routing')
def save_routing(value: RoutingIn, user: User = Depends(ADMIN), db=Depends(get_db)):
    provider = chosen_provider(db)
    choices = set(available_models(provider))
    route = {'fast_model': value.fast_model.strip(), 'strong_model': value.strong_model.strip()}
    if any(model and model not in choices for model in route.values()):
        raise HTTPException(422, 'Choose a model with a price configured for the active provider.')
    key = _config_key(provider)
    row = db.get(Config, key)
    if row is None:
        row = Config(key=key)
        db.add(row)
    row.value = json.dumps(route, separators=(',', ':'))
    add_audit(db, 'update', 'setting', 0, 'Updated the model choices for StudioOS chat', actor=user.username)
    db.commit()
    return quality(user, db)
