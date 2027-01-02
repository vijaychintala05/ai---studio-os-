"""M2-5: Bank feed CSV import, match suggestions, suggest-only bank rules, and
append-only unreconciliations with a required reason.
Rules NEVER auto-post; every statement line, rule, reconciliation, and unreconciliation
travels through an approval ticket.
"""
from __future__ import annotations

import csv
import re
from datetime import date
from io import StringIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .books_extras import bank_rule_stopped
from .chart_rules import account_is_postable, bank_mask, postable_clause
from .db import (AccountingEntity, FinanceBankReconciliation, FinanceBankRule,
                 FinanceBankStatementLine, FinanceBankUnreconcile, FinanceReversal,
                 Document, GLAccount, GLJournal, GLLine, Party, Project, RegisteredBank)

from .bank_matching import BANK_MATCH_FIELDS, BANK_MATCH_TYPES
from .amount_text import AmountError, paise_from_digits
from .validators import typed_day

BANK_FEED_TYPES = frozenset({'finance_bank_rule', 'finance_unreconcile_bank'}) | BANK_MATCH_TYPES
BANK_FEED_FIELDS = {
    **BANK_MATCH_FIELDS,
    'finance_bank_rule': {'entity_id', 'bank_id', 'match_text', 'direction',
                          'suggested_account_id', 'suggested_party_id', 'suggested_project_id', 'note',
                          'criteria', 'match_all', 'record_as'},
    'finance_unreconcile_bank': {'reconciliation_id', 'reason'},
}
DIRECTIONS = ('outflow', 'inflow', 'any')
RECORD_AS = ('expense', 'charges', 'interest', 'drawing', 'contribution', 'refund', 'loan', 'transfer', 'supplier_payment', 'client_receipt')
TEXT_FIELDS = ('payee', 'narration', 'reference')
TEXT_OPS = ('is', 'contains', 'starts with', 'is empty')
AMOUNT_OPS = ('=', '>', '>=', '<', '<=')


def clean_criteria(raw) -> list[dict]:
    """The conditions of a rule: text conditions on the line's wording, amount conditions in paise."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or len(raw) > 5:
        raise ValueError('A rule can have at most five conditions.')
    out = []
    for c in raw:
        if not isinstance(c, dict) or set(c) - {'field', 'op', 'value'} or c.get('field') is None or c.get('op') is None:
            raise ValueError('Each condition needs a field, a test and a value.')
        field, op, value = c['field'], c['op'], c.get('value')
        if field == 'amount':
            if op not in AMOUNT_OPS or type(value) is not int or value < 0:
                raise ValueError('An amount condition needs one of = > >= < <= and a whole number of paise.')
        elif field in TEXT_FIELDS:
            if op not in TEXT_OPS:
                raise ValueError('A wording condition is: is, contains, starts with or is empty.')
            value = str(value or '').strip()[:120]
            if op != 'is empty' and len(value) < 2:
                raise ValueError('A wording condition needs at least 2 characters.')
        else:
            raise ValueError('A condition is on the payee, narration, reference or amount.')
        out.append({'field': field, 'op': op, 'value': value})
    return out


def rule_hits(rule, line) -> bool:
    """Does a rule recognise a statement line? Old rules are one 'contains' on the line's wording. A line keeps its
    reference and, when the bank gives one, a description; a condition on wording passes when either of them fits."""
    words = [w.casefold() for w in (line.statement_reference, getattr(line, 'description', None)) if w]
    if not getattr(rule, 'criteria', None):
        return any(rule.match_text.casefold() in w for w in words)
    amount = abs(line.signed_amount_paise)
    results = []
    for c in rule.criteria:
        if c['field'] == 'amount':
            v = c['value']
            results.append({'=': amount == v, '>': amount > v, '>=': amount >= v, '<': amount < v, '<=': amount <= v}[c['op']])
        else:
            v = str(c['value']).casefold()
            results.append({'is': v in words, 'contains': any(v in w for w in words),
                            'starts with': any(w.startswith(v) for w in words), 'is empty': not words}[c['op']])
    return all(results) if rule.match_all else any(results)


def _parse_rupees_to_paise(raw: str) -> int:
    clean = re.sub(r'(?i)\b(?:rs\.?|inr)', '', str(raw or '').replace(',', '').replace('₹', '')).strip()
    if not clean or clean in ('-', '--'):
        return 0
    # Indian statements often write the direction after the amount: "1,250.00 Cr" is money in, "500.00 Dr" money out.
    marked = re.fullmatch(r'(?i)(.*?)\s*(?<![a-z])(cr|dr)\.?', clean)
    if marked and marked.group(1):
        body = marked.group(1).strip()
        if body[:1] in '+-(':
            raise ValueError(f'Invalid amount in CSV: {raw!r} (it has both a sign and Cr or Dr)')
        paise = _parse_rupees_to_paise(body)
        return -paise if marked.group(2).lower() == 'dr' else paise
    neg = clean.startswith('-') or (clean.startswith('(') and clean.endswith(')'))
    if clean[0] in '+-':
        clean = clean[1:].strip()
    elif neg:
        clean = clean[1:-1].strip()
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,2})?', clean):
        raise ValueError(f'Invalid amount in CSV: {raw!r}')
    paise = paise_from_digits(clean)
    return -paise if neg else paise


def _parse_indian_date(raw: str, row_num: int) -> str:
    s = str(raw or '').strip()
    # Some banks add the time of the transaction ("15/11/2026 10:30:00"); the day is what matters.
    s = re.sub(r'(?i)[ T]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:\s*[ap]m)?$', '', s).strip()
    day = typed_day(s)
    if day:
        return day.isoformat()
    raise ValueError(f'Row {row_num}: unrecognized date {raw!r} (expected YYYY-MM-DD, DD/MM/YYYY, or DD-MMM-YYYY).')


# The bank's own number for a line (UTR or cheque), under the names Indian banks give that column, spaces for any other sign.
BANK_REFERENCES = ('chq ref no', 'chq ref number', 'cheque ref no', 'ref no cheque no', 'ref no chq no', 'chq no', 'cheque no', 'cheque number',
                   'ref no', 'ref number', 'reference no', 'reference number', 'utr no', 'utr number', 'transaction id', 'tran id')
CSV_COLUMNS = {
    'date': ('date', 'booking_date', 'txn date', 'transaction date', 'value date', 'posting date'),
    'reference': ('reference', 'statement_reference', 'utr', 'ref', 'narration', 'description', 'particulars',
                  'transaction remarks', 'remarks', *BANK_REFERENCES),
    # The bank's wording, when the file also has a column for the reference (or the other way round). It never
    # decides whether a line was already imported: that stays with 'reference'.
    'description': ('narration', 'description', 'particulars', 'transaction remarks', 'remarks', *BANK_REFERENCES),
    'amount': ('signed_amount', 'amount'),
    'amount_paise': ('signed_amount_paise',),
    'debit': ('debit', 'withdrawal', 'withdrawal amt.', 'withdrawal amount', 'withdrawals', 'debit amount', 'dr'),
    'credit': ('credit', 'deposit', 'deposit amt.', 'deposit amount', 'deposits', 'credit amount', 'cr'),
    # The bank's own running balance: the only outside check on what the lines add up to.
    'balance': ('balance', 'closing balance', 'running balance', 'available balance', 'balance amount'),
}


def _csv_rows(csv_text):
    try:
        rows = [row for row in csv.reader(StringIO(csv_text.lstrip('\ufeff'), newline=''), strict=True)
                if any(value.strip() for value in row)]
    except csv.Error as error:
        raise ValueError('This CSV has invalid quoting. Export it again and retry.') from error
    if not rows:
        raise ValueError('CSV is empty or missing a header row.')
    first_table_row = next((index for index, row in enumerate(rows[:15]) if sum(bool(cell.strip()) for cell in row) >= 2), 0)
    header_index = next(
        (index for index, row in enumerate(rows[:15]) if any(
            value.strip().casefold() in CSV_COLUMNS['date'] for value in row
        )), first_table_row,
    )
    headers = [value.strip() for value in rows[header_index]]
    if len(headers) < 2 or len(headers) > 100:
        raise ValueError('The CSV needs a row of comma-separated column names.')
    if len({value.casefold() for value in headers if value}) != sum(bool(value) for value in headers):
        raise ValueError('The CSV has repeated column names. Give each column a different name.')
    return headers, rows[header_index + 1:], header_index + 2


def _header_key(name):
    """'Withdrawal Amount (INR )' and 'withdrawal amount' are the same column."""
    key = re.sub(r'\(\s*(?:inr|rs\.?|₹)\s*\)', '', str(name).casefold())
    return ' '.join(re.sub(r'[^\w\s]|_', ' ', key).split())


def _suggest_columns(headers):
    by_name = {}
    for value in headers:
        by_name.setdefault(_header_key(value), value)
    result = {}
    for field, aliases in CSV_COLUMNS.items():
        if match := next((by_name[name] for name in map(_header_key, aliases) if name in by_name and by_name[name] not in result.values()), None):
            result[field] = match
    if 'amount_paise' in result:
        result.pop('amount', None)
    if 'amount' in result or 'amount_paise' in result:
        result.pop('debit', None)
        result.pop('credit', None)
    return result


def inspect_bank_csv(csv_text):
    headers, rows, _ = _csv_rows(csv_text)
    return {'headers': [column for column in headers if column], 'rows': len(rows),
            'suggested_columns': _suggest_columns(headers)}


def parse_bank_csv(csv_text: str, columns: dict | None = None) -> list[dict]:
    """Normalize mapped or recognized bank statement columns into integer paise."""
    headers, raw_rows, first_line = _csv_rows(csv_text)
    mapping = columns if columns is not None else _suggest_columns(headers)
    if (set(mapping) - CSV_COLUMNS.keys() or not all(column and column in headers for column in mapping.values())
            or len(set(mapping.values())) != len(mapping)):
        raise ValueError('Choose a different CSV column for each statement field.')
    signed = [field for field in ('amount', 'amount_paise') if field in mapping]
    separate = {'debit', 'credit'} & mapping.keys()
    if 'date' not in mapping or not (signed or separate):
        raise ValueError('Choose the date and amount columns before importing.')
    if len(signed) > 1 or (signed and separate):
        raise ValueError('Choose one signed amount column or separate money-out and money-in columns.')

    indices = {field: headers.index(name) for field, name in mapping.items()}

    def pick(row, field):
        index = indices.get(field)
        return row[index].strip() if index is not None and index < len(row) else ''

    rows = []
    for row_num, row in enumerate(raw_rows, start=first_line):
        raw_date, reference = pick(row, 'date'), pick(row, 'reference')
        if not raw_date and not reference and not any(pick(row, field) for field in (*signed, *separate)):
            continue
        iso_date = _parse_indian_date(raw_date, row_num)
        if signed == ['amount_paise']:
            raw_paise = pick(row, 'amount_paise')
            if not re.fullmatch(r'[+-]?\d+', raw_paise):
                raise ValueError(f'Row {row_num}: enter a whole number for an amount in paise.')
            amount = int(raw_paise)
        elif signed:
            amount = _parse_rupees_to_paise(pick(row, 'amount'))
        else:
            debit = abs(_parse_rupees_to_paise(pick(row, 'debit')))
            credit = abs(_parse_rupees_to_paise(pick(row, 'credit')))
            if debit and credit:
                raise ValueError(f'Row {row_num}: enter either money in or money out.')
            amount = credit - debit
        if not amount:
            raise ValueError(f'Row {row_num}: amount cannot be zero.')
        reference = reference or f'CSV-{iso_date}-{row_num}'
        try:
            balance = _parse_rupees_to_paise(pick(row, 'balance')) if pick(row, 'balance') else None
        except ValueError:
            balance = None          # a balance the file writes oddly never stops the lines themselves
        rows.append({'booking_date': iso_date, 'statement_reference': reference[:120], 'signed_amount_paise': amount,
                     **({'narration': words[:300]} if (words := pick(row, 'description')) else {}),
                     **({'balance_paise': balance} if balance is not None else {})})
    if not rows:
        raise ValueError('No statement rows found in CSV.')
    return rows


def closing_row(rows: list[dict]) -> dict | None:
    """The line that carries the statement's closing balance. Banks print the newest line first or last; the dates say
    which, and for a one-day statement the balances themselves do."""
    if not rows or any('balance_paise' not in r for r in rows):
        return None
    first, last = rows[0], rows[-1]
    if first['booking_date'] != last['booking_date']:
        return last if first['booking_date'] < last['booking_date'] else first
    if len(rows) == 1 or rows[1]['balance_paise'] - rows[0]['balance_paise'] == rows[1]['signed_amount_paise']:
        return last
    return first


def bank_closing_balance(db: Session, bank_id: int, as_of: str | None = None) -> tuple[str, int] | None:
    """(date, paise) of the newest closing balance an approved statement gave for this bank, on or before ``as_of``."""
    from .db import ApprovalTicketItem
    found = None
    for d in db.scalars(select(ApprovalTicketItem.after_data).where(
            ApprovalTicketItem.item_type == 'finance_bank_statement_line', ApprovalTicketItem.status == 'approved')
            .order_by(ApprovalTicketItem.id)):
        if not isinstance(d, dict) or d.get('bank_id') != bank_id or type(d.get('closing_balance_paise')) is not int:
            continue
        day = d.get('booking_date') or ''
        if (not as_of or day <= as_of) and (found is None or day >= found[0]):
            found = (day, d['closing_balance_paise'])
    return found


def statement_proof(db: Session, user, document_id, intake_id) -> dict:
    """Which file proves this statement: one already kept in Documents, or the file sent with the import. A sent file is
    kept in Documents when the import is approved, so a person who may import never needs a way into Documents first."""
    if document_id:
        return {'evidence_document_id': document_id}
    source = proof_source(db, intake_id, user)
    kept = db.scalar(select(Document).where(Document.relative_path == 'intake/' + source.sha256))
    return {'evidence_document_id': kept.id} if kept else {'evidence_intake_id': source.id}


def proof_source(db: Session, intake_id, actor=None):
    from .db import IntakeItem
    from .intake_documents import verified_source
    from .intake_wiring import visible
    source = db.get(IntakeItem, intake_id) if type(intake_id) is int else None
    if not source or (actor is not None and not visible(db, actor, source)):
        raise ValueError('Choose the statement file again.')
    if not source.filename.lower().endswith(('.csv', '.pdf', '.xlsx')):
        raise ValueError('The proof must be the bank statement as a PDF, CSV or Excel file.')
    verified_source(source)
    return source


def keep_proof(db: Session, item, actor) -> tuple[int, str]:
    """(document id, sha256) for a line whose proof came with the import. The first line keeps the file, the rest reuse it."""
    from .intake_wiring import keep_verified_file
    source = proof_source(db, item.after_data['evidence_intake_id'])
    kept = db.scalar(select(Document).where(Document.relative_path == 'intake/' + source.sha256))
    if kept is None:
        kept = keep_verified_file(db, item, source, None, source.filename, actor)
        kept.doc_type = source.filename.lower().rsplit('.', 1)[-1]
        db.flush()
    return kept.id, source.sha256


def bank_reconciliation_statement(db: Session, bank_id: int, as_of: str | None = None) -> dict:
    """Formal Bank Reconciliation Statement (BRS) comparing Book Balance vs Statement Balance."""
    bank = db.get(RegisteredBank, bank_id)
    if not bank:
        raise ValueError('Bank account not found.')
    # Active reconciliations (excluding unreconciled ones)
    # A match counts on a date only once both sides of it exist by then: a payment booked on the 1st and seen in the
    # bank on the 3rd is still an uncleared payment on the 2nd, and the same holds the other way round.
    unrec_ids = set(db.scalars(select(FinanceBankUnreconcile.reconciliation_id)).all())
    reconciled_stmt_ids = set()
    reconciled_journal_ids = set()
    matches = db.execute(
        select(FinanceBankReconciliation.id, FinanceBankReconciliation.statement_line_id,
               FinanceBankReconciliation.journal_id, FinanceBankStatementLine.booking_date,
               GLJournal.entry_date, GLJournal.posted_at)
        .join(FinanceBankStatementLine, FinanceBankStatementLine.id == FinanceBankReconciliation.statement_line_id)
        .join(GLJournal, GLJournal.id == FinanceBankReconciliation.journal_id)
        .where(FinanceBankStatementLine.bank_id == bank.id)
    ).all()
    for rec_id, line_id, journal_id, line_day, entry_day, posted_at in matches:
        if rec_id in unrec_ids:
            continue
        journal_day = entry_day or (posted_at.date().isoformat() if posted_at else '')
        if as_of and (line_day > as_of or (journal_day and journal_day > as_of)):
            continue
        reconciled_stmt_ids.add(line_id)
        reconciled_journal_ids.add(journal_id)
    from .bank_matching import active_matches
    for m in active_matches(db, bank.id):
        if as_of and m['last_day'] and m['last_day'] > as_of:
            continue
        reconciled_stmt_ids.update(m['line_ids'])
        reconciled_journal_ids.update(m['journal_ids'])

    # Book GL lines on this bank's GL account
    rev_ids = set(db.scalars(select(FinanceReversal.original_journal_id)).all())
    gl_rows = db.execute(
        select(GLJournal.id, GLJournal.source_event, GLJournal.entry_date, GLJournal.posted_at,
               GLLine.side, GLLine.amount_paise)
        .join(GLLine, GLLine.journal_id == GLJournal.id)
        .where(GLJournal.entity_id == bank.entity_id, GLJournal.status == 'posted',
               GLLine.account_id == bank.gl_account_id)
        .order_by(GLJournal.id)
    ).all()
    book_balance = 0
    uncleared_deposits = []
    uncleared_payments = []
    for jid, ev, edate, pat, side, amt in gl_rows:
        dstr = edate or (pat.date().isoformat() if pat else '')
        if as_of and dstr and dstr > as_of:
            continue
        signed = amt if side == 'debit' else -amt
        book_balance += signed
        if jid not in reconciled_journal_ids and jid not in rev_ids and ev != 'JOURNAL_REVERSAL':
            item = {'journal_id': jid, 'date': dstr, 'source_event': ev, 'what': entry_kind_label(ev), 'amount_paise': amt}
            if signed > 0:
                uncleared_deposits.append(item)
            else:
                uncleared_payments.append(item)

    waiting = uncleared_deposits + uncleared_payments
    details = entry_details(db, [x['journal_id'] for x in waiting])
    for x in waiting:
        x['details'] = details.get(x['journal_id'], '')

    from .bank_matching import excluded_line_ids
    _excluded = excluded_line_ids(db)
    stmt_rows = [s for s in db.scalars(
        select(FinanceBankStatementLine).where(FinanceBankStatementLine.bank_id == bank.id)
        .order_by(FinanceBankStatementLine.booking_date, FinanceBankStatementLine.id)
    ).all() if s.id not in _excluded]
    # Lines added up say nothing about money already in the account, so the bank's own closing balance wins when known.
    closing = bank_closing_balance(db, bank.id, as_of)
    stmt_balance = closing[1] if closing else 0
    unrecorded_credits = []
    unrecorded_debits = []
    for st in stmt_rows:
        if as_of and st.booking_date > as_of:
            continue
        if closing is None or st.booking_date > closing[0]:
            stmt_balance += st.signed_amount_paise
        if st.id not in reconciled_stmt_ids:
            item = {'statement_line_id': st.id, 'date': st.booking_date,
                    'reference': st.statement_reference, 'amount_paise': abs(st.signed_amount_paise)}
            if st.signed_amount_paise > 0:
                unrecorded_credits.append(item)
            else:
                unrecorded_debits.append(item)

    uc_dep_tot = sum(x['amount_paise'] for x in uncleared_deposits)
    uc_pay_tot = sum(x['amount_paise'] for x in uncleared_payments)
    ur_cr_tot = sum(x['amount_paise'] for x in unrecorded_credits)
    ur_dr_tot = sum(x['amount_paise'] for x in unrecorded_debits)
    adjusted_book = book_balance + ur_cr_tot - ur_dr_tot
    adjusted_bank = stmt_balance + uc_dep_tot - uc_pay_tot
    left = len(unrecorded_credits) + len(unrecorded_debits)
    status = 'no_statement' if not stmt_rows else 'difference' if adjusted_book != adjusted_bank else \
        'lines_left' if left else 'reconciled'
    return {
        'bank_id': bank.id,
        'bank_name': bank.display_name,
        'as_of': as_of,
        'status': status,
        'lines_left': left,
        'bank_closing': {'date': closing[0], 'balance_paise': closing[1]} if closing else None,
        'book_balance_paise': book_balance,
        'statement_balance_paise': stmt_balance,
        'uncleared_deposits_paise': uc_dep_tot,
        'uncleared_payments_paise': uc_pay_tot,
        'unrecorded_bank_credits_paise': ur_cr_tot,
        'unrecorded_bank_debits_paise': ur_dr_tot,
        'adjusted_book_balance_paise': adjusted_book,
        'adjusted_bank_balance_paise': adjusted_bank,
        'difference_paise': adjusted_book - adjusted_bank,
        # The two sides always agree when no statement has come in, and unmatched lines sit on both; neither is a match.
        'reconciled': status == 'reconciled',
        'uncleared_deposits': uncleared_deposits,
        'uncleared_payments': uncleared_payments,
        'unrecorded_bank_credits': unrecorded_credits,
        'unrecorded_bank_debits': unrecorded_debits,
    }


def validate(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ in BANK_MATCH_TYPES:
        from . import bank_matching
        return bank_matching.validate(db, typ, d, actor)
    if typ == 'finance_bank_rule':
        ent_id = int(d.get('entity_id') or 0)
        if not db.get(AccountingEntity, ent_id):
            raise ValueError('Choose a valid company.')
        bank_id = d.get('bank_id')
        if bank_id is not None:
            bank = db.get(RegisteredBank, int(bank_id))
            if not bank or bank.entity_id != ent_id:
                raise ValueError('Bank account does not belong to the chosen company.')
            bank_id = bank.id
        criteria = clean_criteria(d.get('criteria'))
        match_text = str(d.get('match_text') or '').strip()
        if criteria and len(match_text) < 2:
            match_text = next((c['value'] for c in criteria if c['field'] != 'amount' and len(str(c['value'])) >= 2), 'rule')
        if len(match_text) < 2:
            raise ValueError('Match text must be at least 2 characters.')
        match_all = d.get('match_all', True)
        if type(match_all) is not bool:
            raise ValueError('Choose whether all or any of the conditions must match.')
        record_as = d.get('record_as')
        if record_as is not None and record_as not in RECORD_AS:
            raise ValueError('Choose how to record this: ' + ', '.join(RECORD_AS) + '.')
        direction = str(d.get('direction') or 'any').strip().lower()
        if direction not in DIRECTIONS:
            raise ValueError('Direction must be outflow, inflow, or any.')
        acc_id = int(d.get('suggested_account_id') or 0)
        acc = db.get(GLAccount, acc_id)
        if not acc or acc.entity_id != ent_id or not account_is_postable(db, acc):
            raise ValueError('Choose an active posting account in this company.')
        party_id = d.get('suggested_party_id')
        if party_id is not None:
            party = db.get(Party, int(party_id))
            if not party or party.deleted_at:
                raise ValueError('Choose an active contact.')
            party_id = party.id
        same = db.scalars(select(FinanceBankRule).where(
            FinanceBankRule.entity_id == ent_id, FinanceBankRule.active.is_(True), ~bank_rule_stopped())).all()
        for rule in same:
            if (not criteria and not rule.criteria and rule.bank_id == bank_id and rule.direction == direction
                    and rule.match_text.casefold() == match_text[:120].casefold()):
                raise ValueError(f'A rule for "{rule.match_text}" already exists for this bank. It is listed under '
                                 'Matching rules on the bank feed.')
        project_id = d.get('suggested_project_id')
        if project_id is not None:
            project = db.get(Project, int(project_id))
            if not project or project.deleted_at:
                raise ValueError('Choose an active project.')
            if project.company_id != ent_id:
                raise ValueError('That project belongs to a different company.')
            project_id = project.id
        return {
            'entity_id': ent_id,
            'bank_id': bank_id,
            'match_text': match_text[:120],
            'direction': direction,
            'suggested_account_id': acc.id,
            'suggested_party_id': party_id,
            'suggested_project_id': project_id,
            'note': str(d.get('note') or '').strip()[:300],
            'criteria': criteria or None, 'match_all': match_all, 'record_as': record_as,
        }

    if typ == 'finance_unreconcile_bank':
        rec_id = int(d.get('reconciliation_id') or 0)
        rec = db.get(FinanceBankReconciliation, rec_id)
        if not rec:
            raise ValueError('Bank match record not found.')
        existing = db.scalar(select(FinanceBankUnreconcile.id).where(
            FinanceBankUnreconcile.reconciliation_id == rec.id))
        if existing:
            raise ValueError('This bank match has already been un-matched.')
        reason = str(d.get('reason') or '').strip()
        if len(reason) < 5:
            raise ValueError('Give a short reason (at least 5 characters) for un-matching.')
        return {'reconciliation_id': rec.id, 'reason': reason[:300]}

    raise ValueError(f'Unknown bank feed item type: {typ}')


def preview(db: Session, typ: str, d: dict, actor=None) -> dict:
    if typ in BANK_MATCH_TYPES:
        from . import bank_matching
        return bank_matching.preview(db, typ, d, actor)
    clean = validate(db, typ, d, actor)
    if typ == 'finance_bank_rule':
        project = db.get(Project, clean['suggested_project_id']) if clean['suggested_project_id'] else None
        on_project = f" on project {project.name}" if project else ''
        return {'summary': f"Suggest account #{clean['suggested_account_id']}{on_project} when bank line contains '{clean['match_text']}' (never auto-posts)",
                'lines': []}
    return {'summary': f"Un-match bank reconciliation #{clean['reconciliation_id']} ({clean['reason']})", 'lines': []}


def apply(db: Session, item, actor) -> dict:
    typ = item.item_type
    if typ in BANK_MATCH_TYPES:
        from . import bank_matching
        return bank_matching.apply(db, item, actor)
    clean = validate(db, typ, item.after_data, actor)
    if typ == 'finance_bank_rule':
        row = FinanceBankRule(
            entity_id=clean['entity_id'],
            bank_id=clean['bank_id'],
            match_text=clean['match_text'],
            direction=clean['direction'],
            suggested_account_id=clean['suggested_account_id'],
            suggested_party_id=clean['suggested_party_id'],
            suggested_project_id=clean['suggested_project_id'],
            note=clean['note'],
            criteria=clean['criteria'], match_all=clean['match_all'], record_as=clean['record_as'],
            active=True,
            ticket_id=item.ticket_id,
        )
        db.add(row)
        db.flush()
        return {'record_type': 'finance_bank_rule', 'id': row.id}

    if typ == 'finance_unreconcile_bank':
        row = FinanceBankUnreconcile(
            reconciliation_id=clean['reconciliation_id'],
            reason=clean['reason'],
            ticket_id=item.ticket_id,
        )
        db.add(row)
        db.flush()
        return {'record_type': 'finance_unreconcile_bank', 'id': row.id}

    raise ValueError(f'Unknown bank feed item type: {typ}')


def _rule_project(db: Session, rule) -> dict:
    """The project a rule suggests, or none once that project is deleted. A finished project is still named, with its stage,
    so the person sees it before using it."""
    project = db.get(Project, rule.suggested_project_id) if rule.suggested_project_id else None
    if not project or project.deleted_at:
        return {'suggested_project_id': None, 'suggested_project_name': ''}
    return {'suggested_project_id': project.id, 'suggested_project_name': project.name,
            'suggested_project_stage': project.stage or ''}


# What a book entry is, in words a person reads. The ledger keeps the event codes; screens show these.
ENTRY_KIND_LABELS = {
    'SUPPLIER_PAYMENT_POSTED': 'Supplier payment', 'SUPPLIER_CASH_PAYMENT_POSTED': 'Supplier payment (cash)',
    'DIRECT_BILL_PAYMENT_POSTED': 'Supplier bill payment', 'SUPPLIER_ADVANCE_PAID': 'Supplier advance',
    'SUPPLIER_REFUND_POSTED': 'Refund from supplier', 'SALES_RECEIPT_POSTED': 'Client payment received',
    'SALES_ADVANCE_POSTED': 'Client retainer received', 'SALES_CLIENT_REFUND_POSTED': 'Refund to client',
    'INTERNAL_TRANSFER_POSTED': 'Money moved between accounts', 'MANUAL_JOURNAL_POSTED': 'Manual journal',
    'DIRECT_EXPENSE_POSTED': 'Expense', 'STAFF_REIMBURSEMENT_POSTED': 'Staff reimbursement',
    'TEXT_ENTRY_POSTED': 'Entry typed in Books', 'OPENING_BALANCES': 'Opening balances',
    'JOURNAL_REVERSAL': 'Reversal',
}


def entry_kind_label(source_event: str | None) -> str:
    """A book entry's kind in plain words; an unknown code reads as words, never as SHOUTING_CODE."""
    code = str(source_event or '')
    if code in ENTRY_KIND_LABELS:
        return ENTRY_KIND_LABELS[code]
    words = code.replace('_POSTED', '').replace('_', ' ').strip().lower()
    return words.capitalize() if words else 'Book entry'


# Where each kind of entry keeps its payment number, and what it pays: (record, reference field, parent id field, parent record).
ENTRY_RECORDS = {
    'DIRECT_BILL_PAYMENT_POSTED': ('FinanceDirectBillPayment', 'payment_reference', 'bill_id', 'FinanceDirectBill'),
    'SUPPLIER_PAYMENT_POSTED': ('FinanceSupplierPayment', 'payment_reference', 'bill_id', 'FinanceSupplierBill'),
    'SALES_RECEIPT_POSTED': ('SalesReceipt', 'reference', 'invoice_id', 'SalesInvoice'),
    'SALES_ADVANCE_POSTED': ('SalesAdvance', 'reference', None, None),
    'SUPPLIER_ADVANCE_PAID': ('FinanceSupplierAdvance', 'payment_reference', None, None),
    'INTERNAL_TRANSFER_POSTED': ('FinanceTransfer', 'reference', None, None),
    'MANUAL_JOURNAL_POSTED': ('FinanceManualJournal', 'reference', None, None),
    'DIRECT_EXPENSE_POSTED': ('FinanceExpense', 'reference_number', None, None),
}


def entry_details(db: Session, journal_ids, lines=None) -> dict[int, str]:
    """What tells two entries of one kind apart: who it was with, the bill or invoice, and the payment number.

    ``lines``: the entries' own lines when the caller has read them already, as (entry, event, source, contact, contact's name)."""
    from . import db as M
    wanted, out = sorted({j for j in journal_ids if type(j) is int}), {}
    for at in range(0, len(wanted), 500):
        ids = wanted[at:at + 500]
        journals, party_of, names, said = {}, {}, {}, {}
        here = set(ids)
        read = [x for x in lines if x[0] in here] if lines is not None else db.execute(
            select(GLJournal.id, GLJournal.source_event, GLJournal.source_id, Party.id, Party.name)
            .join(GLLine, GLLine.journal_id == GLJournal.id)
            .outerjoin(Party, Party.id == func.coalesce(GLLine.party_id, GLLine.supplier_id))
            .where(GLJournal.id.in_(ids)).order_by(GLLine.id))
        for jid, event, source, party, name in read:
            journals[jid] = (event, source)
            if party:
                party_of.setdefault(jid, party)
                names[party] = name
        for event, (model, ref, parent, parent_model) in ENTRY_RECORDS.items():
            sources = {source: jid for jid, (ev, source) in journals.items() if ev == event}
            if not sources:
                continue
            record = getattr(M, model)
            who_at = next((c for c in (getattr(record, n, None) for n in ('client_id', 'supplier_id', 'vendor_id')) if c is not None), None)
            named = select(record, Party.id, Party.name).outerjoin(Party, Party.id == who_at) if who_at is not None else select(record)
            rows = []
            for row, *owner in db.execute(named.where(record.id.in_(sources))):
                rows.append(row)
                if owner and owner[0]:
                    names[owner[0]] = owner[1]
            bills = {}
            if parent:
                owner = getattr(M, parent_model)
                bills = {b.id: b for b in db.scalars(select(owner).where(owner.id.in_({getattr(row, parent) for row in rows})))}
            for row in rows:
                jid = sources[row.id]
                bill = bills.get(getattr(row, parent)) if parent else None
                who = getattr(row, 'client_id', None) or getattr(row, 'supplier_id', None) or getattr(row, 'vendor_id', None)
                who = who or getattr(bill, 'client_id', None) or getattr(bill, 'supplier_id', None)
                if who:
                    party_of[jid] = who
                said[jid] = [getattr(row, 'no_vendor_name', None), getattr(bill, 'invoice_number', None), getattr(row, ref, None) or getattr(row, 'note', None)]
        if missing := set(party_of.values()) - set(names):
            names.update(db.execute(select(Party.id, Party.name).where(Party.id.in_(missing))).all())
        for jid in ids:
            words = [names.get(party_of.get(jid)), *said.get(jid, [])]
            text = ' · '.join(dict.fromkeys(str(w).strip()[:60] for w in words if str(w or '').strip()))
            if text:
                out[jid] = text
    return out


TOGETHER_DAYS = 7          # a transfer that paid several entries is looked for this many days either side
TOGETHER_ENTRIES = 14      # entries nearest the line's date that are tried in twos and threes


def together_matches(line_paise: int, line_date: date, candidates: list[dict], parties: dict[int, set]) -> list[dict]:
    """Entries that add up to one bank line: two bills paid in one transfer, or cheques banked together. First what was sent in
    one request, or is with one supplier or client on one day; then any two or three near the date. Suggestions only."""
    from itertools import combinations
    from .validators import day_or_none
    near = []
    for c in candidates:
        gap = abs(((day_or_none(c['posted_date']) or line_date) - line_date).days)
        same_way = (c['signed_amount_paise'] > 0) == (line_paise > 0)
        if gap <= TOGETHER_DAYS and same_way and abs(c['signed_amount_paise']) < abs(line_paise):
            near.append((gap, c))
    near.sort(key=lambda pair: (pair[0], -pair[1]['journal_id']))
    sets: dict[tuple, dict] = {}

    def keep(group, why):
        ids = tuple(sorted(c['journal_id'] for _, c in group))
        if len(ids) > 1 and ids not in sets and sum(c['signed_amount_paise'] for _, c in group) == line_paise:
            sets[ids] = {'journal_ids': list(ids), 'confidence': 'together', 'why': why, 'diff_paise': 0,
                         'day_gap': max(gap for gap, _ in group), 'signed_amount_paise': line_paise,
                         'parts': [{k: c[k] for k in ('journal_id', 'posted_date', 'memo', 'details', 'signed_amount_paise')}
                                   for _, c in sorted(group, key=lambda pair: pair[1]['journal_id'])]}

    requests, days = {}, {}
    for gap, c in near:
        requests.setdefault(c['ticket_id'], []).append((gap, c))
        for party in parties.get(c['journal_id'], ()):
            days.setdefault((party, c['posted_date']), []).append((gap, c))
    for group in requests.values():
        keep(group[:50], 'request')
    for group in days.values():
        keep(group[:50], 'party')
    if not sets:
        for size in (2, 3):
            for group in combinations(near[:TOGETHER_ENTRIES], size):
                keep(group, 'sum')
    return list(sets.values())[:3]


def bank_feed_for_bank(db: Session, bank_id: int) -> dict:
    """Return uncategorised bank statement lines, match suggestions, and active rules."""
    bank = db.get(RegisteredBank, bank_id)
    if not bank:
        raise ValueError('Bank account not found.')

    unrec_ids = set(db.scalars(select(FinanceBankUnreconcile.reconciliation_id)).all())
    all_recs = db.scalars(select(FinanceBankReconciliation).order_by(FinanceBankReconciliation.id.desc())).all()
    active_stmt_ids = {r.statement_line_id for r in all_recs if r.id not in unrec_ids}
    active_journal_ids = {r.journal_id for r in all_recs if r.id not in unrec_ids}
    from .bank_matching import active_matches, excluded_line_ids
    active_stmt_ids |= excluded_line_ids(db)
    for m in active_matches(db, bank.id):
        active_stmt_ids.update(m['line_ids'])
        active_journal_ids.update(m['journal_ids'])
    reversed_journals = set(db.scalars(select(FinanceReversal.original_journal_id)).all())

    # Candidate posted journals on this bank's GL account that are not actively matched or reversed.
    cand_rows = db.execute(
        select(GLJournal.id, GLJournal.entry_date, GLJournal.posted_at, GLJournal.source_event, GLLine.side, GLLine.amount_paise, GLJournal.ticket_id)
        .join(GLLine, GLLine.journal_id == GLJournal.id)
        .where(GLJournal.entity_id == bank.entity_id, GLJournal.status == 'posted',
               GLLine.account_id == bank.gl_account_id)
        .order_by(GLJournal.id.desc())
    ).all()
    from .financial_statements import _effective_date
    candidates = []
    for jid, entry_date, posted_at, memo, side, amt, ticket_id in cand_rows:
        if jid in active_journal_ids or jid in reversed_journals:
            continue
        signed = amt if side == 'debit' else -amt
        candidates.append({
            'journal_id': jid,
            # The day the money moved (the entry's own date), not the day it was approved.
            'posted_date': _effective_date(entry_date, posted_at) or None,
            'memo': entry_kind_label(memo),
            'signed_amount_paise': signed, 'ticket_id': ticket_id,
        })
    parties: dict[int, set] = {}
    wanted = [c['journal_id'] for c in candidates]
    for start in range(0, len(wanted), 500):
        for jid, party in db.execute(select(GLLine.journal_id, func.coalesce(GLLine.party_id, GLLine.supplier_id)).where(
                GLLine.journal_id.in_(wanted[start:start + 500]))):
            if party:
                parties.setdefault(jid, set()).add(party)

    details = entry_details(db, [c['journal_id'] for c in candidates])
    for c in candidates:
        c['details'] = details.get(c['journal_id'], '')

    rules = db.scalars(select(FinanceBankRule).where(
        FinanceBankRule.entity_id == bank.entity_id,
        FinanceBankRule.active.is_(True),
        ~bank_rule_stopped(),   # a rule the team switched off stays on record but no longer suggests anything
    ).order_by(FinanceBankRule.id)).all()
    rules = [r for r in rules if r.bank_id is None or r.bank_id == bank.id]

    stmt_lines = db.scalars(select(FinanceBankStatementLine).where(
        FinanceBankStatementLine.bank_id == bank.id
    ).order_by(FinanceBankStatementLine.booking_date.desc(), FinanceBankStatementLine.id.desc())).all()

    uncategorised = []
    for line in stmt_lines:
        if line.id in active_stmt_ids:
            continue
        line_date = date.fromisoformat(line.booking_date)
        matches = []
        for c in candidates:
            diff = abs(c['signed_amount_paise'] - line.signed_amount_paise)
            c_date = date.fromisoformat(c['posted_date']) if c['posted_date'] else line_date
            day_gap = abs((c_date - line_date).days)
            if diff == 0:
                matches.append({**c, 'confidence': 'exact', 'diff_paise': 0, 'day_gap': day_gap})
            elif diff <= 500 and day_gap <= 3:
                matches.append({**c, 'confidence': 'near', 'diff_paise': diff, 'day_gap': day_gap})

        together = [] if any(m['confidence'] == 'exact' for m in matches) else together_matches(line.signed_amount_paise, line_date, candidates, parties)

        rule_hit = None
        direction = 'inflow' if line.signed_amount_paise > 0 else 'outflow'
        for r in rules:
            if r.direction in ('any', direction) and rule_hits(r, line):
                rule_hit = {
                    'rule_id': r.id,
                    'match_text': r.match_text,
                    'suggested_account_id': r.suggested_account_id,
                    'suggested_party_id': r.suggested_party_id,
                    **_rule_project(db, r),
                    'note': r.note, 'record_as': r.record_as,
                }
                break

        uncategorised.append({
            'id': line.id,
            'booking_date': line.booking_date,
            'statement_reference': line.statement_reference,
            'description': line.description or '',
            'signed_amount_paise': line.signed_amount_paise,
            # Closest amount first, then closest date, so the likely entry is never pushed out of the five shown.
            'match_suggestions': sorted(matches, key=lambda m: (m['diff_paise'], m['day_gap']))[:5],
            'together': together,
            'rule_suggestion': rule_hit,
        })

    stmt_ids_for_bank = {s.id for s in stmt_lines}
    bank_recs = [
        {
            'id': r.id,
            'statement_line_id': r.statement_line_id,
            'journal_id': r.journal_id,
            'unreconciled': r.id in unrec_ids,
        }
        for r in all_recs if r.statement_line_id in stmt_ids_for_bank
    ]

    return {
        'bank': {'id': bank.id, 'entity_id': bank.entity_id, 'display_name': bank.display_name,
                 'masked_identifier': bank_mask(db, bank)},
        'uncategorised': uncategorised,
        'accounts': [{'id': a.id, 'code': a.code, 'name': a.name, 'kind': a.kind} for a in db.scalars(
            select(GLAccount).where(GLAccount.entity_id == bank.entity_id, postable_clause()).order_by(GLAccount.name, GLAccount.id))],
        'rules': [
            {'id': r.id, 'match_text': r.match_text, 'direction': r.direction, 'bank_id': r.bank_id,
             'suggested_account_id': r.suggested_account_id, 'suggested_party_id': r.suggested_party_id,
             **_rule_project(db, r), 'note': r.note, 'criteria': r.criteria, 'match_all': r.match_all, 'record_as': r.record_as}
            for r in rules
        ],
        'reconciliations': bank_recs[:50],
    }
