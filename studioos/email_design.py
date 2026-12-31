"""How a StudioOS email looks: one clean card per notice, in the StudioOS colours, easy to read on a phone.

Every email is sent twice over in one message: a plain-text version (what older mail apps and screen readers use) and
this HTML card. The card is built only from text StudioOS already decided the person may read (see email_notices), and
every piece of text is escaped, so nothing in a notice can add links, pictures or code to the email.

Emails carry their styles inline because mail apps drop style sheets. That is different from the app's own pages,
which keep their strict "no inline styles" rule. Nothing in the card loads from the internet: no pictures, fonts or
tracking, so it looks the same in Gmail, Outlook and phone mail apps, and nobody learns when it was opened.

Colours come from static/tokens.css (light theme): page #EFEEEA, card #F7F6F3, ink #1B1C1E, muted #6E6B65,
brand amber #D7923C, urgent #A83232, needs-action #9A621A, information #4A6B66.
"""
from __future__ import annotations

from html import escape

PAGE, CARD, INK, MUTED, LINE, BRAND = '#EFEEEA', '#F7F6F3', '#1B1C1E', '#6E6B65', '#DEDCD6', '#D7923C'
FONT = "Inter,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

# urgency -> (label people read, text colour, background colour)
BADGES = {
    'urgent': ('Urgent', '#A83232', '#F2DEDC'),
    'needs_action': ('Needs your action', '#9A621A', '#F3E5D0'),
    'normal': ('For your information', '#4A6B66', '#E3EAE7'),
}


def badge(urgency: str) -> tuple[str, str, str]:
    return BADGES.get(urgency, BADGES['normal'])


def _row(text: str, *, muted: bool = False, first: bool = False, meta: str = '') -> str:
    colour = MUTED if muted else INK
    border = '' if first else f'border-top:1px solid {LINE};'
    dot = (f'<td width="18" valign="top" style="padding:14px 0 0 0;{border}">'
           f'<div style="width:8px;height:8px;border-radius:4px;background:{MUTED if muted else BRAND};'
           f'margin-top:6px;font-size:0;line-height:0;">&nbsp;</div></td>')
    return (f'<tr>{dot}<td style="padding:12px 0;{border}font-family:{FONT};font-size:15px;line-height:22px;'
            f'color:{colour};{"font-style:italic;" if muted else ""}">{escape(text)}'
            + (f'<div style="font-size:13px;line-height:19px;color:{MUTED};margin-top:2px;">{escape(meta)}</div>' if meta else '')
            + '</td></tr>')


def card(*, greeting: str, urgency: str, title: str, items: list, notes: list[str], button_url: str,
         footer: str, action: str = '', data: str = '', button_text: str = 'Open in StudioOS') -> str:
    """The whole email as HTML. items are the things the notice is about (each on its own row): a name, or a
    (name, detail line) pair. notes are muted rows such as "and 2 more in StudioOS". action says what to do next.
    button_url is a checked address, or '' when StudioOS's address is not set. data is a JSON-LD block that is
    already safe to place in HTML (see email_notices.json_ld), so a mail app or an assistant can read the facts."""
    label, fg, bg = badge(urgency)
    pairs = [(i, '') if isinstance(i, str) else (i[0], i[1]) for i in items]
    items = [t for t, _ in pairs]
    rows = [_row(t, first=i == 0, meta=m) for i, (t, m) in enumerate(pairs)]
    rows += [_row(t, muted=True, first=not rows and i == 0) for i, t in enumerate(notes)]
    listing = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
               f'style="margin:20px 0 4px 0;">{"".join(rows)}</table>') if rows else ''
    preview = items[0] if items else (notes[0] if notes else title)
    todo = (f'<p style="margin:18px 0 0 0;font-family:{FONT};font-size:15px;line-height:22px;color:{INK};">'
            f'<strong>What to do:</strong> {escape(action)}</p>') if action else ''
    if button_url:
        action = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:20px 0 4px 0;">'
                  f'<tr><td style="border-radius:10px;background:{INK};">'
                  f'<a href="{escape(button_url, quote=True)}" style="display:inline-block;padding:12px 22px;'
                  f'font-family:{FONT};font-size:15px;font-weight:600;line-height:20px;color:#F3F2EE;'
                  f'text-decoration:none;border-radius:10px;">{escape(button_text)}</a></td></tr></table>')
    else:
        action = (f'<p style="margin:20px 0 4px 0;font-family:{FONT};font-size:15px;line-height:22px;color:{MUTED};">'
                  f'Open StudioOS to see it.</p>')
    return f'''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<title>{escape(title)}</title>{data}</head>
<body style="margin:0;padding:0;background:{PAGE};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{PAGE};">{escape(preview)}</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:{PAGE};">
<tr><td align="center" style="padding:28px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="max-width:560px;">
<tr><td style="padding:0 4px 14px 4px;font-family:{FONT};font-size:15px;font-weight:600;letter-spacing:0.4px;color:{INK};">
<span style="color:{BRAND};">&#9679;</span>&nbsp;StudioOS</td></tr>
<tr><td style="background:{CARD};border:1px solid {LINE};border-radius:16px;padding:24px;">
<span style="display:inline-block;padding:4px 10px;border-radius:999px;background:{bg};color:{fg};font-family:{FONT};
font-size:12px;font-weight:600;line-height:16px;letter-spacing:0.3px;">{escape(label)}</span>
<h1 style="margin:14px 0 4px 0;font-family:{FONT};font-size:22px;line-height:28px;font-weight:600;color:{INK};">{escape(title)}</h1>
<p style="margin:0;font-family:{FONT};font-size:14px;line-height:22px;color:{MUTED};">{escape(greeting)}</p>
{listing}{todo}{action}
</td></tr>
<tr><td style="padding:16px 8px 0 8px;font-family:{FONT};font-size:12px;line-height:18px;color:{MUTED};">{escape(footer)}</td></tr>
</table></td></tr></table></body></html>'''
