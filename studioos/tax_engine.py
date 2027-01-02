"""M3-4: Deterministic Indian GST & TDS tax engine tailored for an Interior Design
& Turnkey Execution Sole Proprietorship (<Rs 5 Cr, private clients only) per CA_RULES_DRAFT.md.
Pure integer paise arithmetic; no LLM touches tax math.
"""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import AccountingEntity, FinanceTaxSetting, GLAccount
from .sales_invoices import round_nearest_rupee_paise

TAX_SETTING_TYPES = frozenset({'finance_tax_setting'})
TAX_SETTING_FIELDS = {
    'finance_tax_setting': {'entity_id', 'gstin', 'state_code', 'tds_deductor_active', 'composition_scheme'},
}

IMMOVABLE_PROPERTY_SACS = frozenset({'998391', '998321', '9954', '995411', '995479'})
BLOCKED_17_5_CATEGORIES = frozenset({'food_beverages', 'club_membership', 'motor_vehicle_personal', 'own_office_construction', 'personal'})
RCM_RATES_BPS = {
    'gta_unregistered': 500,          # 5% RCM on Goods Transport Agency
    'legal_advocate': 1800,           # 18% RCM on legal services from advocate
    'import_of_services': 1800,       # 18% RCM on import of services
    'commercial_rent_unreg': 1800,    # 18% RCM on commercial rent from unregistered landlord
}


_GSTIN_CHARS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def gstin_check_letter(gstin: str) -> str:
    """The 15th character of a GSTIN is worked out from the first 14, so one mistyped character shows at once."""
    total = 0
    for place, char in enumerate(gstin[:14]):
        value = _GSTIN_CHARS.index(char) * (2 if place % 2 else 1)
        total += value // 36 + value % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def check_gstin(gstin: str) -> None:
    """Refuse a GSTIN whose shape is right but whose last character does not fit the rest."""
    if gstin_check_letter(gstin) != gstin[14]:
        raise ValueError(f'GSTIN {gstin} has a mistake in it: its last character does not match the rest. '
                         'Copy it again from the GST certificate.')


def resolve_place_of_supply(firm_state_code: str, counterparty_state_code: str,
                            site_state_code: str | None = None, sac_hsn: str = '') -> dict:
    """IGST Sec 12(3): Immovable-property services (interior design / works contract) use site state."""
    firm = str(firm_state_code or '').strip()
    sac = str(sac_hsn or '').strip()
    if site_state_code and (sac in IMMOVABLE_PROPERTY_SACS or sac.startswith('9954')):
        pos = str(site_state_code).strip()
        rule = 'IGST Sec 12(3) — location of immovable property (site)'
    else:
        pos = str(counterparty_state_code or firm).strip()
        rule = 'IGST Sec 12(2) — location of recipient'
    supply_type = 'intra' if pos == firm else 'inter'
    return {'place_of_supply_state': pos, 'supply_type': supply_type, 'rule': rule}


# The one list of GST rates StudioOS offers and accepts on new supplier bills and expenses, in basis points.
# Every form reads it from the server (GET /api/studio-facts), so no screen keeps its own copy.
GST_RATES_BPS = (0, 500, 1200, 1800, 2800)
# The rate a new quote, invoice or calculator line starts at (the usual rate for interior design work).
DEFAULT_GST_RATE_BPS = 1800


def check_gst_rate(bps, label: str = 'GST rate') -> int:
    """One of GST_RATES_BPS, or a plain message naming the real rates (quotes, invoices, bills, the calculator)."""
    if type(bps) is not int or bps not in GST_RATES_BPS:
        raise ValueError(f'{label} must be one of ' + ', '.join(f'{b // 100}%' for b in GST_RATES_BPS) + '.')
    return bps

# The one list of TDS sections: code, label and the rate shown beside it. compute_tds below works out every one of
# them, so a section a form offers is always one the books can calculate.
TDS_SECTIONS = (
    ('194C', 'Contractor', '1% individual or HUF, 2% others'),
    ('194J', 'Professional', '10%'),
    ('194J_TECH', 'Technical services', '2%'),
    ('194I', 'Rent', '10%'),
    ('194H', 'Commission', '2%'),
)
NEW_TAX_LAW = '2026-04-01'      # the Income-tax Act, 2025 puts all of these under section 393


def tds_words(code: str, day: str | None = None) -> str:
    """How a TDS section is written for a bill of that day: 'section 393 (earlier 194C)' from 1 April 2026, 'section 194C' before.
    The saved code never changes, so older bills and reports keep adding up."""
    old = str(code or '').replace('_TECH', '')
    return f'section 393 (earlier {old})' if (day or NEW_TAX_LAW) >= NEW_TAX_LAW else f'section {old}'


TDS_SECTION_CODES = tuple(code for code, _label, _rate in TDS_SECTIONS)


def payee_type_from_pan(pan: str) -> str:
    """The payee type the 4th letter of a PAN gives: P individual, H HUF, anything else (company, firm, trust) other."""
    pan = str(pan or '').strip().upper()
    if len(pan) == 10 and pan[3] == 'P':
        return 'individual'
    if len(pan) == 10 and pan[3] == 'H':
        return 'huf'
    return 'company' if len(pan) == 10 else 'individual'


def compute_gst_line(taxable_paise: int, gst_rate_bps: int, supply_type: str) -> dict:
    """Compute exact integer-paise CGST/SGST or IGST on a taxable base."""
    if taxable_paise < 0 or not (0 <= gst_rate_bps <= 2800):
        raise ValueError('Taxable base must be non-negative and GST rate between 0% and 28%.')
    if supply_type not in ('intra', 'inter'):
        raise ValueError('supply_type must be intra or inter.')
    from .number_input import gst_amounts
    cgst, sgst, igst = gst_amounts(taxable_paise, gst_rate_bps, inter=supply_type == 'inter')
    tax_paise = cgst + sgst + igst
    return {'taxable_paise': taxable_paise, 'cgst_paise': cgst, 'sgst_paise': sgst,
            'igst_paise': igst, 'total_tax_paise': tax_paise}


def check_itc_eligibility(category: str, gstr2b_matched: bool = True, days_unpaid: int = 0,
                          for_turnkey_resupply: bool = False) -> dict:
    """CGST Sec 16(2) & Sec 17(5) ITC eligibility + 180-day supplier payment warning."""
    cat = str(category or '').strip().lower()
    if cat == 'works_contract_input' and for_turnkey_resupply:
        eligible, reason = True, 'Allowed under Sec 17(5)(c) exception (input for further works contract supply).'
    elif cat in BLOCKED_17_5_CATEGORIES:
        eligible, reason = False, f'Blocked under CGST Sec 17(5) ({cat}); capitalize/expense GST.'
    elif not gstr2b_matched:
        eligible, reason = False, 'Pending GSTR-2B match under Sec 16(2)(aa); hold ITC in provisional bucket.'
    else:
        eligible, reason = True, 'Eligible Input Tax Credit.'
    warn_180 = days_unpaid > 180
    return {
        'itc_eligible': eligible,
        'reason': reason,
        'sec_16_2_180_day_warning': warn_180,
        'warning_text': 'Unpaid >180 days from invoice date — reverse ITC with interest under Sec 16(2) second proviso.' if warn_180 else '',
    }


def compute_rcm(rcm_kind: str, taxable_paise: int, supply_type: str = 'intra') -> dict:
    """Sole-Proprietorship RCM computation (GTA 5%, Legal 18%, Import 18%, Unreg Commercial Rent 18%)."""
    kind = str(rcm_kind or '').strip().lower()
    if kind not in RCM_RATES_BPS:
        raise ValueError(f'Unsupported RCM category: {kind!r}.')
    rate_bps = RCM_RATES_BPS[kind]
    gst = compute_gst_line(taxable_paise, rate_bps, supply_type)
    return {
        'rcm_kind': kind,
        'rate_bps': rate_bps,
        **gst,
        'cash_rcm_payable_paise': gst['total_tax_paise'],
        'eligible_rcm_itc_paise': gst['total_tax_paise'],
    }


def compute_tds(section: str, taxable_paise: int, *, tds_deductor_active: bool = True,
                payee_entity_type: str = 'individual', vendor_has_pan: bool = True,
                fy_cumulative_paise: int = 0) -> dict:
    """FY 2026-27 TDS computation on taxable base (excluding GST, per CBDT Circular 23/2017)."""
    if not tds_deductor_active:
        return {'applicable': False, 'section': section, 'rate_bps': 0, 'tds_paise': 0,
                'reason': 'Sole proprietorship not subject to TDS deduction in this FY.'}
    sec = str(section or '').strip().upper()
    payee = str(payee_entity_type or 'individual').strip().lower()
    if taxable_paise <= 0:
        return {'applicable': False, 'section': sec, 'rate_bps': 0, 'tds_paise': 0, 'reason': 'Zero base.'}

    if sec == '194C':
        limit = '₹30,000 for one bill, or ₹1,00,000 in the year'
        # Threshold: Rs 30,000 single bill (3,000,000 paise) OR Rs 1,00,000 FY aggregate (10,000,000 paise)
        crossed = taxable_paise > 3_000_000 or (fy_cumulative_paise + taxable_paise) > 10_000_000
        rate_bps = 100 if payee in ('individual', 'huf') else 200
    elif sec == '194J':
        limit = '₹50,000 in the year'
        # FY 2025-26+ threshold Rs 50,000 (5,000,000 paise); 10% professional
        crossed = (fy_cumulative_paise + taxable_paise) > 5_000_000
        rate_bps = 1000
    elif sec == '194J_TECH':
        limit = '₹50,000 in the year'
        crossed = (fy_cumulative_paise + taxable_paise) > 5_000_000
        rate_bps = 200
    elif sec == '194I':
        limit = '₹50,000 in the month'
        # FY 2025-26+ monthly threshold Rs 50,000 (5,000,000 paise)
        crossed = taxable_paise > 5_000_000
        rate_bps = 1000
    elif sec == '194H':
        limit = '₹20,000 in the year'
        # Commission: 2% from 1 Oct 2024; FY aggregate threshold Rs 20,000 (2,000,000 paise) from FY 2025-26
        crossed = (fy_cumulative_paise + taxable_paise) > 2_000_000
        rate_bps = 200
    else:
        raise ValueError(f'Unsupported TDS section: {sec!r}.')

    if not crossed:
        return {'applicable': False, 'section': sec, 'rate_bps': 0, 'tds_paise': 0,
                'reason': f'No TDS yet: it starts above {limit} for one payee.'}

    if not vendor_has_pan:
        rate_bps = max(rate_bps, 2000)  # Sec 206AA 20% override

    tds_paise = (taxable_paise * rate_bps + 5000) // 10000
    return {
        'applicable': True,
        'section': sec,
        'rate_bps': rate_bps,
        'tds_paise': tds_paise,
        'pan_missing_206aa': not vendor_has_pan,
        'reason': f'{sec} @ {rate_bps / 100:.1f}% on taxable base (excl. GST)',
    }


def _party_pan(party) -> str:
    """A supplier's PAN as typed, or read from characters 3 to 12 of their GSTIN when only that was entered."""
    if party is None:
        return ''
    pan = (getattr(party, 'pan', '') or '').strip().upper()
    gstin = (getattr(party, 'gstin', '') or '').strip().upper()
    return pan or (gstin[2:12] if len(gstin) == 15 else '')


def preview_tax_calculation(payload: dict) -> dict:
    """Unified deterministic preview for GST + PoS + §170 rounding + ITC + RCM + TDS."""
    # The firm's state is chosen, never assumed (it used to fall back to Karnataka, 29).
    firm = str(payload.get('firm_state_code') or '').strip()
    if len(firm) != 2 or not firm.isdecimal():
        raise ValueError("Choose the firm's GST state.")
    pos = resolve_place_of_supply(
        firm,
        payload.get('counterparty_state_code') or firm,
        payload.get('site_state_code'),
        payload.get('sac_hsn', ''),
    )
    taxable = int(payload.get('taxable_paise') or 0)
    gst_bps = check_gst_rate(int(payload.get('gst_rate_bps') or 0))
    gst = compute_gst_line(taxable, gst_bps, pos['supply_type'])
    raw_total = taxable + gst['total_tax_paise']
    rounded_total, rounding_paise = round_nearest_rupee_paise(raw_total)
    out = {
        'place_of_supply': pos,
        'gst': gst,
        'raw_total_paise': raw_total,
        'rounding_paise': rounding_paise,
        'invoice_total_paise': rounded_total,
    }
    if payload.get('itc_category') is not None:
        out['itc'] = check_itc_eligibility(
            payload['itc_category'],
            bool(payload.get('gstr2b_matched', True)),
            int(payload.get('days_unpaid', 0)),
            bool(payload.get('for_turnkey_resupply', False)),
        )
    if payload.get('rcm_kind'):
        out['rcm'] = compute_rcm(payload['rcm_kind'], taxable, pos['supply_type'])
    if payload.get('tds_section'):
        tds = compute_tds(
            payload['tds_section'],
            taxable,
            tds_deductor_active=bool(payload.get('tds_deductor_active', True)),
            payee_entity_type=payload.get('payee_entity_type', 'individual'),
            vendor_has_pan=bool(payload.get('vendor_has_pan', True)),
            fy_cumulative_paise=int(payload.get('fy_cumulative_paise', 0)),
        )
        out['tds'] = tds
        out['net_cash_settlement_paise'] = rounded_total - tds['tds_paise']
    return out


def validate_setting(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ != 'finance_tax_setting':
        raise ValueError(f'Unknown tax setting item type: {typ}')
    ent_id = int(d.get('entity_id') or 0)
    if not db.get(AccountingEntity, ent_id):
        raise ValueError('Choose a valid company.')
    state_code = str(d.get('state_code') or '').strip()
    if len(state_code) != 2 or not state_code.isdigit():
        raise ValueError('State code must be a 2-digit GST state code (e.g., 29 for Karnataka).')
    gstin = str(d.get('gstin') or '').strip().upper()
    if gstin and len(gstin) != 15:
        raise ValueError('GSTIN must be 15 characters when provided.')
    if gstin:
        saved = db.scalar(select(FinanceTaxSetting.gstin).where(FinanceTaxSetting.entity_id == ent_id)
                          .order_by(FinanceTaxSetting.id.desc()).limit(1))
        if gstin != str(saved or '').strip().upper():      # a number already saved can stay; only a new one is checked
            from .tickets import GSTIN_PATTERN
            if not re.fullmatch(GSTIN_PATTERN, gstin):
                raise ValueError('Enter the GSTIN as it is on the GST certificate (for example 29ABCDE1234F1ZW).')
            check_gstin(gstin)
    if gstin and gstin[:2] != state_code:
        # The GSTIN starts with the state it is registered in. The state code decides CGST+SGST or IGST on every bill
        # and invoice, so the two must name the same state, as they must for a client or supplier.
        raise ValueError(f'This GSTIN is registered in state {gstin[:2]}, but the state code is {state_code}. '
                         'Use the state the GSTIN starts with.')
    return {
        'entity_id': ent_id,
        'gstin': gstin,
        'state_code': state_code,
        'tds_deductor_active': bool(d.get('tds_deductor_active', False)),
        'composition_scheme': bool(d.get('composition_scheme', False)),
    }


def preview_setting(db: Session, typ: str, d: dict, actor=None) -> dict:
    clean = validate_setting(db, typ, d, actor)
    return {'summary': f"Update tax settings for company #{clean['entity_id']} (state {clean['state_code']}, TDS active={clean['tds_deductor_active']})", 'lines': []}


def apply_setting(db: Session, item, actor) -> dict:
    clean = validate_setting(db, item.item_type, item.after_data, actor)
    row = FinanceTaxSetting(**clean, ticket_id=item.ticket_id)
    db.add(row)
    db.flush()
    return {'record_type': 'finance_tax_setting', 'id': row.id}


def _in_range(day: str, date_from: str | None, date_to: str | None) -> bool:
    if date_from and day < date_from:
        return False
    if date_to and day > date_to:
        return False
    return True


def _gst_bucket(code: str | None, name: str | None) -> str:
    """Which GST column a tax account feeds, read from its code or, for number codes like 2201, its name."""
    for text in ((code or '').upper(), (name or '').upper()):
        if 'CGST' in text:
            return 'cgst_paise'
        if 'SGST' in text or 'UTGST' in text:
            return 'sgst_paise'
        if 'IGST' in text:
            return 'igst_paise'
    return 'igst_paise'


_GST_PURPOSE = re.compile(r'^(input|output)_(cgst|sgst|igst)$')


def gst_purpose_heads(db: Session, entity_id: int) -> dict[int, tuple[str, str]]:
    """account id -> (direction, column) for every account whose PURPOSE says it holds GST ('input_cgst', 'output_sgst'...).
    The purpose is the account's system key, which a rename never changes. Names are only the fallback for older charts."""
    from .chart_of_accounts import chart_rows
    out = {}
    for aid, row in chart_rows(db, entity_id).items():
        m = _GST_PURPOSE.match(row.get('system_key') or '')
        if m:
            out[aid] = (m.group(1), f'{m.group(2)}_paise')
    return out


def gst_column(heads: dict, account_id, code, name) -> str:
    """The GST column an account feeds: its purpose first, its code or name only when it has no purpose."""
    head = heads.get(account_id)
    return head[1] if head else _gst_bucket(code, name)


def _names_gst(code: str | None, name: str | None) -> bool:
    """True when an account's code or name says it holds CGST, SGST, UTGST or IGST."""
    text = f'{code or ""} {name or ""}'.upper()
    return any(tag in text for tag in ('CGST', 'SGST', 'UTGST', 'IGST'))


def check_gst_account(acc, side: str, label: str):
    """A GST account must really hold GST, so GSTR-3B counts what is posted to it: an Output Tax account (or an
    Other Current Liability named for CGST, SGST or IGST) for sales, an Input Tax account for purchases."""
    if side == 'output':
        ok = acc.kind == 'output_tax' or (acc.kind == 'liability' and _names_gst(acc.code, acc.name))
        need = 'an Output Tax account (or a liability account named for CGST, SGST or IGST)'
    else:
        ok = acc.kind == 'input_tax'
        need = 'an Input Tax account'
    if not ok:
        raise ValueError(f'{acc.name} cannot hold {label}. Choose {need}, so the GST shows in GSTR-3B.')
    return acc


# GSTR-1 table 5 (B2C Large): an inter-state invoice to an unregistered buyer worth more than ₹1 lakh is reported
# invoice by invoice; every other B2C invoice goes into the B2C Small summary (table 7).
B2CL_LIMIT_PAISE = 1_00_000_00


def gstr1_section(gstin: str, supply_type: str | None, total_paise: int) -> str:
    if gstin:
        return 'B2B'
    return 'B2CL' if supply_type == 'inter' and int(total_paise or 0) > B2CL_LIMIT_PAISE else 'B2CS'


def gstr1_summary(db: Session, entity_id: int, *, date_from: str | None = None, date_to: str | None = None) -> dict:
    """GSTR-1 outward supplies summary: B2B, B2C, and Credit Notes from posted sales records."""
    from .db import FinanceReversal, Party, SalesCreditNote, SalesInvoice, SalesInvoiceLine
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    parties = {p.id: p for p in db.scalars(select(Party)).all()}
    b2b, b2c, credit_notes = [], [], []
    notes_without_hsn = 0
    hsn: dict[tuple[str, int], dict] = {}   # GSTR-1 table 12: HSN / SAC summary of outward supplies
    tot_taxable = tot_cgst = tot_sgst = tot_igst = 0

    for inv in db.scalars(select(SalesInvoice).where(SalesInvoice.entity_id == entity_id, SalesInvoice.journal_id.is_not(None)).order_by(SalesInvoice.invoice_date, SalesInvoice.id)).all():
        if inv.journal_id in rev_ids or not _in_range(inv.invoice_date, date_from, date_to):
            continue
        client = parties.get(inv.client_id)
        gstin = (client.gstin or '').strip() if client else ''
        row = {
            'invoice_id': inv.id, 'invoice_number': inv.invoice_number, 'invoice_date': inv.invoice_date,
            'client_name': client.name if client else f'Client #{inv.client_id}', 'gstin': gstin,
            'place_of_supply': inv.place_of_supply, 'supply_type': inv.supply_type,
            'taxable_paise': inv.subtotal_paise, 'cgst_paise': inv.cgst_paise,
            'sgst_paise': inv.sgst_paise, 'igst_paise': inv.igst_paise, 'total_paise': inv.total_paise,
            'section': gstr1_section(gstin, inv.supply_type, inv.total_paise),
        }
        (b2b if gstin else b2c).append(row)
        for ln in db.scalars(select(SalesInvoiceLine).where(SalesInvoiceLine.invoice_id == inv.id)).all():
            code = (ln.sac_hsn or '').strip()
            rec = hsn.setdefault((code, ln.tax_rate_bps or 0), {
                'sac_hsn': code, 'tax_rate_bps': ln.tax_rate_bps or 0, 'quantity_milli': 0, 'taxable_paise': 0,
                'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0})
            rec['quantity_milli'] += ln.quantity_milli or (ln.quantity or 0) * 1000
            for key in ('taxable_paise', 'cgst_paise', 'sgst_paise', 'igst_paise'):
                rec[key] += getattr(ln, key) or 0
        tot_taxable += inv.subtotal_paise
        tot_cgst += inv.cgst_paise
        tot_sgst += inv.sgst_paise
        tot_igst += inv.igst_paise

    # A sale typed as a sentence has no invoice record, but it is a sale and its GST is already in GSTR-3B.
    from .typed_entries import typed_number, typed_sales
    typed = typed_sales(db, entity_id, date_from=date_from, date_to=date_to)
    for sale in typed:
        entry = sale['entry']
        client = parties.get(entry.party_id)
        gstin = (client.gstin or '').strip() if client else ''
        supply = 'inter' if sale['igst_paise'] else 'intra'
        values = {key: sale[key] for key in ('taxable_paise', 'cgst_paise', 'sgst_paise', 'igst_paise')}
        (b2b if gstin else b2c).append({
            'invoice_id': None, 'text_entry_id': entry.id, 'typed': True, 'invoice_number': typed_number(entry),
            'invoice_date': entry.entry_date, 'client_name': client.name if client else '', 'gstin': gstin,
            'place_of_supply': '', 'supply_type': supply, **values, 'total_paise': sale['total_paise'],
            'section': gstr1_section(gstin, supply, sale['total_paise']),
        })
        tax = values['cgst_paise'] + values['sgst_paise'] + values['igst_paise']
        rate = round(tax * 200 / values['taxable_paise']) * 50 if values['taxable_paise'] else 0   # nearest half percent
        rec = hsn.setdefault(('', rate), {
            'sac_hsn': '', 'tax_rate_bps': rate, 'quantity_milli': 0, 'taxable_paise': 0,
            'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0})
        for key, amount in values.items():
            rec[key] += amount
        tot_taxable += values['taxable_paise']
        tot_cgst += values['cgst_paise']
        tot_sgst += values['sgst_paise']
        tot_igst += values['igst_paise']
    for rows in (b2b, b2c):
        rows.sort(key=lambda r: r['invoice_date'])

    heads = gst_purpose_heads(db, entity_id)
    for cn in db.scalars(select(SalesCreditNote).where(SalesCreditNote.entity_id == entity_id, SalesCreditNote.journal_id.is_not(None)).order_by(SalesCreditNote.note_date, SalesCreditNote.id)).all():
        if cn.journal_id in rev_ids or not _in_range(cn.note_date, date_from, date_to):
            continue
        client = parties.get(cn.client_id)
        # The note's tax comes off the column of the tax account it was posted to, as in the ledger and GSTR-3B.
        # A note split into CGST and SGST (v88) takes each half off its own column.
        from .credit_debit_notes import tax_parts
        parts = {'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0}
        for acc_id, amt in tax_parts(cn):
            acc = db.get(GLAccount, acc_id)
            parts[gst_column(heads, acc_id, acc.code if acc else '', acc.name if acc else '')] += amt
        cn_gstin = (client.gstin or '').strip() if client else ''
        # CDNUR is only for notes on large sales to another state. Any other note to an unregistered buyer comes off the B2C Small total.
        inv = db.get(SalesInvoice, cn.invoice_id) if cn.invoice_id else None
        large = gstr1_section('', inv.supply_type, inv.total_paise) == 'B2CL' if inv else False
        credit_notes.append({
            'credit_note_id': cn.id, 'note_number': cn.note_number, 'note_date': cn.note_date,
            'client_name': client.name if client else f'Client #{cn.client_id}',
            'gstin': cn_gstin, 'section': 'CDNR' if cn_gstin else 'CDNUR' if large else 'B2CS',
            'taxable_paise': cn.taxable_paise, **parts, 'tax_paise': cn.tax_paise, 'total_paise': cn.total_paise,
        })
        tot_taxable -= cn.taxable_paise
        tot_cgst -= parts['cgst_paise']
        tot_sgst -= parts['sgst_paise']
        tot_igst -= parts['igst_paise']
        # The HSN summary is filed net of credit notes. A note on an invoice with one HSN / SAC code and rate comes
        # off that row; any other note is counted so the screen can say which to take off by hand.
        codes = set(db.execute(select(SalesInvoiceLine.sac_hsn, SalesInvoiceLine.tax_rate_bps).where(
            SalesInvoiceLine.invoice_id == cn.invoice_id)).all()) if cn.invoice_id else set()
        if len(codes) == 1:
            code, rate = next(iter(codes))
            rec = hsn.setdefault(((code or '').strip(), rate or 0), {
                'sac_hsn': (code or '').strip(), 'tax_rate_bps': rate or 0, 'quantity_milli': 0, 'taxable_paise': 0,
                'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0})
            rec['taxable_paise'] -= cn.taxable_paise
            for key in ('cgst_paise', 'sgst_paise', 'igst_paise'):
                rec[key] -= parts[key]
        else:
            notes_without_hsn += 1

    return {
        'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to,
        'b2b': b2b, 'b2c': b2c, 'credit_notes': credit_notes,
        'b2cl': [r for r in b2c if r['section'] == 'B2CL'], 'b2cs': [r for r in b2c if r['section'] == 'B2CS'],
        'cdnr': [r for r in credit_notes if r['section'] == 'CDNR'],
        'cdnur': [r for r in credit_notes if r['section'] == 'CDNUR'],
        'b2cs_notes': [r for r in credit_notes if r['section'] == 'B2CS'],
        'hsn_summary': [{**r, 'total_tax_paise': r['cgst_paise'] + r['sgst_paise'] + r['igst_paise']}
                        for _, r in sorted(hsn.items(), key=lambda kv: (kv[0][0] == '', kv[0]))],
        'lines_without_hsn': sum(1 for (code, _) in hsn if not code),
        'credit_notes_without_hsn': notes_without_hsn, 'typed_sales': len(typed),
        'totals': {
            'taxable_paise': tot_taxable, 'cgst_paise': tot_cgst,
            'sgst_paise': tot_sgst, 'igst_paise': tot_igst,
            'total_tax_paise': tot_cgst + tot_sgst + tot_igst,
        },
    }


def gstr3b_summary(db: Session, entity_id: int, *, date_from: str | None = None, date_to: str | None = None) -> dict:
    """GSTR-3B summary: Output GST vs Eligible Input Tax Credit (from posted GL tax lines)."""
    from .db import GLAccount, GLJournal, GLLine
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    from .db import FinanceReversal
    stmt = (
        select(GLAccount.id, GLAccount.code, GLAccount.name, GLAccount.kind, GLJournal.entry_date, GLJournal.posted_at, GLLine.side,
               GLLine.amount_paise, GLJournal.id, GLJournal.source_event)
        .join(GLLine, GLLine.account_id == GLAccount.id)
        .join(GLJournal, GLJournal.id == GLLine.journal_id)
        .where(GLJournal.entity_id == entity_id, GLJournal.status == 'posted',
               GLAccount.kind.in_(['input_tax', 'output_tax', 'liability']))
    )
    out_tax = {'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0}
    in_tax = {'cgst_paise': 0, 'sgst_paise': 0, 'igst_paise': 0}
    heads = gst_purpose_heads(db, entity_id)
    guessed: dict[int, str] = {}
    rows = []
    for aid, code, name, kind, edate, pat, side, amt, jid, event in db.execute(stmt).all():
        # Invoices and credit notes may post GST to an "Other Current Liability" account such as
        # "Output CGST" (the sales form offers those). Count it as outward tax like an output-tax account.
        if kind == 'liability':
            if not ((heads.get(aid) or ('',))[0] == 'output' or (aid not in heads and _names_gst(code, name))):
                continue
            kind = 'output_tax'
        rows.append((aid, code, name, kind, edate, pat, side, amt, jid, event))
    # Paying GST, or setting Input GST off against Output GST, is entered as a manual journal that lowers Output GST
    # (as Zoho's "Record GST payment"). That is a payment of tax already counted, not a sale or a purchase, so it stays
    # out of 3.1 and 4; counted in, the month it was paid showed Output GST short by the tax paid, often below zero.
    # Undoing such a journal stays out with it.
    paid_ids = {jid for _, _, _, kind, _, _, side, _, jid, event in rows
                if event == 'MANUAL_JOURNAL_POSTED' and kind == 'output_tax' and side == 'debit'}
    if paid_ids:
        paid_ids |= set(db.scalars(select(FinanceReversal.reversal_journal_id).where(
            FinanceReversal.original_journal_id.in_(paid_ids))))
    gst_paid = 0
    has_activity = False
    for aid, code, name, kind, edate, pat, side, amt, jid, event in rows:
        day = edate or (pat.date().isoformat() if pat else '')
        if not _in_range(day, date_from, date_to):
            continue
        has_activity = True
        if jid in paid_ids:
            if kind == 'output_tax':
                gst_paid += amt if side == 'debit' else -amt
            continue
        bucket = gst_column(heads, aid, code, name)
        if aid not in heads and not _names_gst(code, name):
            guessed[aid] = name   # no purpose and no GST in its name: this account is counted as IGST by default
        if kind == 'output_tax':
            out_tax[bucket] += amt if side == 'credit' else -amt
        else:
            in_tax[bucket] += amt if side == 'debit' else -amt

    out_total = sum(out_tax.values())
    in_total = sum(in_tax.values())
    net_payable = out_total - in_total
    return {
        'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to,
        'has_activity': has_activity,
        'tax_accounts_to_check': [{'account_id': a, 'name': n} for a, n in sorted(guessed.items())],
        'outward_tax': {**out_tax, 'total_paise': out_total},
        'eligible_itc': {**in_tax, 'total_paise': in_total},
        'net_payable_paise': max(0, net_payable),
        'itc_carry_forward_paise': max(0, -net_payable),
        'gst_paid_paise': gst_paid,
    }


def tds_payable_register(db: Session, entity_id: int, *, date_from: str | None = None, date_to: str | None = None) -> dict:
    """Section-wise and vendor-wise TDS Payable register from posted direct supplier bills."""
    from .db import FinanceDirectBill, FinanceReversal, Party
    if not db.get(AccountingEntity, entity_id):
        raise ValueError('Company not found.')
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    parties = {p.id: p for p in db.scalars(select(Party)).all()}
    rows = []
    by_section: dict[str, int] = {}
    for bill in db.scalars(
        select(FinanceDirectBill).where(
            FinanceDirectBill.entity_id == entity_id,
            FinanceDirectBill.journal_id.is_not(None),
            FinanceDirectBill.tds_paise > 0,
        ).order_by(FinanceDirectBill.bill_date, FinanceDirectBill.id)
    ).all():
        if bill.journal_id in rev_ids or not _in_range(bill.bill_date, date_from, date_to):
            continue
        sup = parties.get(bill.supplier_id)
        sec = bill.tds_section or '194C'
        by_section[sec] = by_section.get(sec, 0) + bill.tds_paise
        rows.append({
            'bill_id': bill.id, 'invoice_number': bill.invoice_number, 'bill_date': bill.bill_date,
            'supplier_id': bill.supplier_id, 'supplier_name': sup.name if sup else f'Vendor #{bill.supplier_id}',
            'gstin': (sup.gstin or '').strip() if sup else '',
            # Form 26Q is filed against each supplier's PAN; without one the TDS cannot be credited to them.
            'pan': _party_pan(sup),
            'tds_section': sec, 'tds_words': tds_words(sec, bill.bill_date).replace('section ', 'Section '), 'taxable_paise': bill.taxable_paise or bill.amount_paise,
            'tds_paise': bill.tds_paise,
        })
    return {
        'entity_id': entity_id, 'date_from': date_from, 'date_to': date_to,
        'rows': rows, 'by_section_paise': by_section,
        'total_tds_paise': sum(r['tds_paise'] for r in rows),
        'suppliers_without_pan': sorted({r['supplier_name'] for r in rows if not r['pan']}),
    }
