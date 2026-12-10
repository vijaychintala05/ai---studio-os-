"""Drift guard: ONTOLOGY.md must document every system type, pack type, pack relation, and core business table."""
import glob
import json
from pathlib import Path

from studioos import graph_core as G

ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY = ROOT / 'ONTOLOGY.md'

CORE_TABLES = (
    'accounting_entities',
    'projects',
    'project_members',
    'parties',
    'project_parties',
    'gl_accounts',
    'gl_journals',
    'gl_lines',
    'finance_expense_categories',
    'finance_expenses',
    'finance_purchase_orders',
    'finance_direct_bills',
    'sales_invoices',
    'tasks',
    'time_entries',
    'work_budgets',
    'site_reports',
    'snag_photos',
    'documents',
    'approval_tickets',
    'approval_ticket_items',
    'audit_events',
    'chat_messages',
    'users',
)


def test_ontology_covers_system_types_packs_and_core_tables():
    assert ONTOLOGY.is_file(), 'ONTOLOGY.md is missing'
    text = ONTOLOGY.read_text(encoding='utf-8')

    missing_system = [key for key in G.SYSTEM_TYPES if f'`{key}`' not in text]
    assert not missing_system, f'SYSTEM_TYPES missing from ONTOLOGY.md: {missing_system}'

    missing_pack_types = []
    missing_pack_rels = []
    for path in sorted(glob.glob(str(ROOT / 'studioos' / 'business_packs' / '*.json'))):
        pack = json.loads(Path(path).read_text(encoding='utf-8'))
        for t in pack.get('types', []):
            if f'`{t["key"]}`' not in text:
                missing_pack_types.append(f'{pack["key"]}:{t["key"]}')
        for r in pack.get('relations', []):
            if f'`{r["key"]}`' not in text:
                missing_pack_rels.append(f'{pack["key"]}:{r["key"]}')
    assert not missing_pack_types, f'Shipped pack types missing from ONTOLOGY.md: {missing_pack_types}'
    assert not missing_pack_rels, f'Shipped pack relations missing from ONTOLOGY.md: {missing_pack_rels}'

    missing_tables = [table for table in CORE_TABLES if f'`{table}`' not in text]
    assert not missing_tables, f'Core business tables missing from ONTOLOGY.md: {missing_tables}'


def test_every_table_is_in_the_generated_index_and_the_index_is_current():
    """Dec 2026 audit: the pinned list above covered 24 of about 170 tables. The generated index covers all of them."""
    from studioos import ontology_tables
    from studioos.db import Base

    assert ontology_tables.current() == ontology_tables.block(), (
        'ONTOLOGY.md table index is out of date: run  python -m studioos.ontology_tables --write')
    text = ONTOLOGY.read_text(encoding='utf-8')
    missing = [name for name in Base.metadata.tables if f'`{name}`' not in text]
    assert not missing, f'Tables missing from ONTOLOGY.md: {missing}'


def test_the_built_in_reference_notes_are_listed_and_marked_as_not_business_records():
    from studioos.new_types import SUPPORTED_FLEXIBLE_REFERENCE_TYPES

    text = ONTOLOGY.read_text(encoding='utf-8')
    section = text[text.index('### 6b.'):text.index('### 6c.')]
    import re
    listed = set(re.findall(r'`([a-z_]+)`', section.split('built-in kinds:', 1)[1].split('They are', 1)[0]))
    assert listed == set(SUPPORTED_FLEXIBLE_REFERENCE_TYPES)
    assert 'not business records' in section
