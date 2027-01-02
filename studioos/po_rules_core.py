"""Purchase order approval rule (owner's answer of 16 Nov, as read in the App Flows doc): an order needs the owner when
there is a new vendor, a rate above that vendor's last rate for the same item, or a quantity above the estimate. Anything
else may be approved by a manager. A PO with no line detail cannot be judged, so it needs the owner. Pure functions."""
from __future__ import annotations

import re

from .quantity import line_amount, parse_quantity

MAX_LINES = 50
# How far above the BOQ quantity an item may be ordered (wastage, cut-offs, breakage) before the owner decides.
# One setting for every trade for now (owner's default, 9 Dec 2026); a per-trade table would go here.
BOQ_ALLOWANCE_PERCENT = 8


def item_key(name) -> str:
    """One key for one item however it is typed: 'Plywood 18 mm', '18mm plywood' and '18-MM plywood.' are the same item.
    Numbers are glued to the unit that follows them, then the words are sorted. Used only to FIND an earlier rate."""
    text = re.sub(r'(\d)[\s\-]*(mm|cm|m|kg|g|ltr|l|inch|in|ft|sqft|rft|nos)\b', r'\1\2', str(name).casefold())
    return ' '.join(sorted(re.findall(r'[a-z0-9]+', text)))


def units() -> tuple:
    """The firm's one unit list."""
    from .work_mgmt_models import BOQ_UNITS
    return BOQ_UNITS


def validate_lines(lines, amount_paise):
    """lines: [{'item','qty','unit_rate_paise','unit' and 'estimate_qty'(optional)}]; a quantity may have three decimals, and the lines must add up to the PO value."""
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINES:
        raise ValueError(f'A PO with line detail needs 1 to {MAX_LINES} lines')
    total, seen = 0, set()
    for ln in lines:
        if not isinstance(ln, dict) or set(ln) - {'item', 'qty', 'unit', 'unit_rate_paise', 'estimate_qty', 'boq_item_id'} or not {'item', 'qty', 'unit_rate_paise'} <= set(ln):
            raise ValueError('Each line needs an item, a quantity and a unit rate')
        item = ln['item']
        if not isinstance(item, str) or not 1 <= len(item.strip()) <= 120:
            raise ValueError('Each line needs an item name of up to 120 characters')
        if item.strip().casefold() in seen:
            raise ValueError(f"The item {item.strip()} appears on two lines; combine them")
        seen.add(item.strip().casefold())
        if type(ln['unit_rate_paise']) is not int or ln['unit_rate_paise'] <= 0:
            raise ValueError(f'Enter the rate of {item.strip()}, above zero.')
        milli = parse_quantity(ln['qty'] if type(ln['qty']) in (int, float) else None, f'The quantity of {item.strip()}')
        if 'estimate_qty' in ln:
            parse_quantity(ln['estimate_qty'] if type(ln['estimate_qty']) in (int, float) else None, f'The estimate for {item.strip()}')
        if 'unit' in ln and ln['unit'] not in units():
            raise ValueError(f"Choose a unit from the list: {', '.join(units())}.")
        if 'boq_item_id' in ln and (type(ln['boq_item_id']) is not int or ln['boq_item_id'] <= 0):
            raise ValueError('The BOQ item must be chosen from the project\'s BOQ')
        total += line_amount(milli, ln['unit_rate_paise'])
    if total != amount_paise:
        raise ValueError('The lines (quantity times rate) must add up to the PO value')


def owner_reasons(lines, supplier_has_prior_po, last_rate_for, boq_room_for=None):
    """Why this PO needs the owner; an empty list means a manager may approve it.
    last_rate_for(item) -> that vendor's last unit rate in paise for the item, or None.
    boq_room_for(boq_item_id) -> (planned quantity, quantity already ordered on earlier orders) or None."""
    if not lines:
        return ['no line detail, so it cannot be judged']
    out = []
    if not supplier_has_prior_po:
        out.append('new supplier')
    this_order = {}                       # the same BOQ item on two lines of one order counts together
    for ln in lines:
        last = last_rate_for(ln['item'])
        if last is not None and ln['unit_rate_paise'] > last:
            out.append(f"rate above the last rate for {ln['item']}")
        est = ln.get('estimate_qty')
        if est is not None and ln['qty'] > est:
            out.append(f"quantity above the estimate for {ln['item']}")
        boq = ln.get('boq_item_id')
        if boq is not None and boq_room_for is not None:
            this_order[boq] = this_order.get(boq, 0) + ln['qty']
            room = boq_room_for(boq)
            if room is not None:
                planned, ordered = room
                limit = planned * (100 + BOQ_ALLOWANCE_PERCENT) / 100
                if ordered + this_order[boq] > limit + 1e-9:
                    message = (f"quantity above the BOQ for {ln['item']} ({planned:g} planned, {limit:g} with the "
                               f"{BOQ_ALLOWANCE_PERCENT}% allowance)")
                    if message not in out:
                        out.append(message)
    return out
