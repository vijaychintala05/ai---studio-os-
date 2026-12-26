"""The shape of one chat message sent to the assistant. One definition, used by the older chat route and the V2 turn route,
so a limit can never differ between them."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, StrictInt, model_validator


class Mention(BaseModel):
    """A record the person picked with @ in the message box."""
    kind: Literal['project', 'task', 'snag', 'site_report', 'document', 'party', 'invoice', 'bill']
    id: StrictInt = Field(gt=0)


_DAY = r'^\d{4}-\d{2}-\d{2}$'


class OnScreen(BaseModel):
    """What the person has open next to the chat: one contact, invoice or bill, or one Books report with its filters."""
    kind: Literal['party', 'invoice', 'bill', 'report']
    id: StrictInt | None = Field(default=None, gt=0)
    report: Literal['pnl', 'balance-sheet', 'trial-balance', 'project-profitability', 'cash-flow', 'ar-ageing', 'ap-ageing',
                    'sales-by-client', 'purchases-by-supplier', 'gstr1', 'gstr3b', 'tds-register', 'budget-vs-actual'] | None = None
    entity_id: StrictInt | None = Field(default=None, gt=0)
    project_id: StrictInt | None = Field(default=None, gt=0)
    date_from: str | None = Field(default=None, pattern=_DAY)
    date_to: str | None = Field(default=None, pattern=_DAY)
    as_of: str | None = Field(default=None, pattern=_DAY)
    year_month: str | None = Field(default=None, pattern=r'^\d{4}-(0[1-9]|1[0-2])$')

    @model_validator(mode='after')
    def _one_thing(self):
        if (self.report and self.entity_id) if self.kind == 'report' else self.id:
            return self
        raise ValueError('Say which record or report is open.')


class ChatIn(BaseModel):
    message: str = Field(min_length=1,max_length=5000)
    session_id: str | None = Field(default="",max_length=70)
    project_id: int | None = None   # the project the person is looking at: the chat starts narrowed to it (scope strip)
    active_task_id: int | None = None   # optional task open in the Details drawer so chat knows which task is being discussed
    attachment_ids: list[StrictInt] = Field(default_factory=list, max_length=5)
    revision: Literal['edit', 'regenerate'] | None = None
    revise_reply_id: int | None = Field(default=None, gt=0)
    card_protocol: Literal['studioos', 'a2ui-v0.9.1'] = 'studioos'
    mentions: list[Mention] = Field(default_factory=list, max_length=5)
    on_screen: OnScreen | None = None
