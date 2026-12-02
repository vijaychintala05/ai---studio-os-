"""Decide when a chat message is plainly a read-only question, so the prompt can leave out the draft actions.

Leaving actions out of what the model SEES only narrows its choices. It never widens them: the server still
checks the person's role on every action, and every change is still a draft a person approves. When there is
any doubt the full list is sent, so the only cost of a wrong guess is a slightly bigger prompt.
"""
import re

MAX_LENGTH = 300

# The message must start like a question or a request to see something.
_OPENING = re.compile(
    r"^\s*(?:what|which|who|whom|whose|when|where|why|how\s+(?:many|much|long|far|often)|show|list|tell\s+me|give\s+me|"
    r"display|find|look\s*up|search|open|view|check|status|summar(?:y|ise|ize)|is|are|do|does|did|has|have|can\s+you\s+show|"
    r"kya|kaun|kitna|kitne|kab|kahan|dikhao|batao)\b", re.I)

# Anything that could create or change something keeps the full list. Several languages' common verbs are
# included; anything in another script never matches the opening above, so it also keeps the full list.
_CHANGE = re.compile(
    r"\b(?:record|create|add|new|draft|make|raise|log|enter|book|pay|paid|payment\s+of|send|remind|approve|reject|cancel|"
    r"delete|remove|change|update|edit|move|reassign|assign|mark|set|rename|reverse|correct|post|submit|import|upload|"
    r"invite|reset|disable|enable|grant|revoke|transfer|reimburse|issue|generate|schedule|close|reopen|"
    r"banao|bana\s*do|likho|jodo|bhejo|badlo|hatao|karo|kar\s*do|kardo)\b|top[\s-]?up", re.I)


def read_only_question(message):
    """True only for a short message that opens like a question and contains no word that could change anything."""
    if not isinstance(message, str):
        return False
    text = message.strip()
    if not text or len(text) > MAX_LENGTH:
        return False
    return bool(_OPENING.match(text)) and not _CHANGE.search(text)
