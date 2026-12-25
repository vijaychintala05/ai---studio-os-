"""The shape of one chat message sent to the assistant. One definition, used by the older chat route and the V2 turn route,
so a limit can never differ between them."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, StrictInt


class Mention(BaseModel):
    """A record the person picked with @ in the message box."""
    kind: Literal['project', 'task', 'snag', 'site_report', 'document', 'party']
    id: StrictInt = Field(gt=0)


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
