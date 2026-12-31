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


# Words for things the studio keeps records of. Used only to decide whether a lookup should be tried before asking back.
_RECORDS = re.compile(
    r"\b(?:tasks?|projects?|sites?|snags?|issues?|drawings?|rfis?|milestones?|boq|invoices?|bills?|payments?|receipts?|"
    r"clients?|suppliers?|vendors?|expenses?|leaves?|hours|timesheets?|team|staff|approvals?|tickets?|overdue|late|delayed|"
    r"behind|pending|due|dues|owes?|owed|deadline|progress|kaam|baaki|outstanding|collections?|quotations?|quotes?|"
    r"attendance|orders?)\b"
    # Hindi and Telugu words for work, task, project, bill and payment (no \b: their vowel signs are not word characters)
    r"|काम|टास्क|प्रोजेक्ट|बिल|भुगतान|बाकी|పని|టాస్క్|ప్రాజెక్ట్|బిల్|చెల్లింపు", re.I)
# A question in any of the studio's languages, wherever the question word sits in it.
_QUESTION = re.compile(
    r"\?\s*$|^\s*(?:how|any|anything)\b|\b(?:kya|kaun|kitn[aei]|kab|kahan|kaisa|kaise|dikhao|batao|enti|emiti|eppudu|ekkada|"
    r"evaru|entha|cheppu|chupinchu)\b|क्या|कौन|कितन|कब|कहाँ|कहां|कैसा|बताओ|दिखाओ|ఏమి|ఎవరు|ఎంత|ఎప్పుడు|ఎక్కడ|చెప్పు|చూపించు", re.I)
# "How should an architect charge?" asks for advice, not for a record.
_ADVICE = re.compile(r"^\s*(?:how\s+(?:should|would|do\s+(?:i|we|you)|can|to)|what\s+should)\b", re.I)
_MONEY = re.compile(
    r"\b(?:money|invoices?|bills?|billed|billing|pay|paid|payments?|payables?|receivables?|receipts?|owes?|owed|owing|cost\w*|"
    r"budget\w*|profit\w*|loss|margin|cash|bank|ledger|balance|gst|tds|tax|revenue|sales|income|expens\w*|fees?|spen[dt]\w*|"
    r"advances?|credit|debit|ageing|aging|accounts?|books|rupees?|lakhs?|crores?|paisa|paise|hisab|outstanding|dues|"
    r"(?:un)?settled|settlements?|collections?|collected|arrears|udhaa?r|vasooli)\b|\u20b9|\[AMOUNT_"
    r"|पैसा|पैसे|बकाया|भुगतान|డబ్బు|బాకీ|చెల్లింపు", re.I)
_ASKS_WHICH = re.compile(
    r"\bwhich\s+(?:specific\s+|particular\s+)?(?:project|site|client|person|company|one|task|month|record)|"
    r"\b(?:could|can|would)\s+you\s+(?:please\s+)?(?:tell|specify|clarify|provide|confirm|share|name|let)|"
    r"\b(?:let\s+me\s+know|please\s+(?:specify|provide|tell|clarify|share))\b", re.I)


def about_records(message):
    """True when a question is about things StudioOS keeps, so an answer (or a question back) needs a lookup first."""
    if not isinstance(message, str):
        return False
    text = message.strip()
    if _ADVICE.match(text) or not _RECORDS.search(text):
        return False
    return bool(_OPENING.match(text) or (_QUESTION.search(text) and not _CHANGE.search(text)))


def about_money(*texts):
    return any(isinstance(text, str) and _MONEY.search(text) for text in texts)


def asks_back(reply):
    """True when a reply asks the person to say more, instead of answering."""
    text = (reply or '').strip()
    return bool(text) and (text.endswith('?') or bool(_ASKS_WHICH.search(text)))


_FILE_WORDS = re.compile(r"\b(?:file|pdf|photo|scan|document|attachment|page|quote|quotation|invoice|bill|receipt|letter|agreement|"
                         r"total|amount|date|it|its|that|this|they|them|there|line|clause|item)\b", re.I)


def follows_a_file(message):
    """True for a short question that may still be about the file sent a moment ago ("and what is the total?")."""
    text = message.strip() if isinstance(message, str) else ''
    return 0 < len(text) <= 160 and bool(_FILE_WORDS.search(text)) and not _CHANGE.search(text)
