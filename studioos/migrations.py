import os
from contextlib import nullcontext
"""Versioned safe schema upgrades for the MVP. Before applying to real data: test and back up."""
from sqlalchemy import inspect, text
from .hooks import before_schema_migration
from .db import Base, SchemaMigration, SessionLocal, REVIEW_INDEXES, WORK_HISTORY_TABLES, now

# Highest schema version this release installs. Bump it with every new migration
# so the verified pre-migration snapshot hook always runs first.
LATEST_VERSION = 127

PROGRESSIVE_PROJECT_COLUMNS = {
    'service_type': 'VARCHAR(60)',
    'cost_centre': 'VARCHAR(40)',
    'contract_value_paise': 'BIGINT',
    'contract_status': "VARCHAR(30) DEFAULT 'not_decided'",
    'budget_status': "VARCHAR(30) DEFAULT 'not_decided'",
    'approved_budget_paise': 'BIGINT',
    'budget_source_invoice_id': 'INTEGER',
}


def _task_panel_columns(dialect: str) -> dict[str, str]:
    json_t = 'JSONB' if dialect == 'postgresql' else 'JSON'
    ts_t = 'TIMESTAMP WITH TIME ZONE' if dialect == 'postgresql' else 'DATETIME'
    return {
        'workflow_id': 'INTEGER REFERENCES work_workflows(id)',
        'workflow_step': 'VARCHAR(100)',
        'room': 'VARCHAR(80)',
        'trade': 'VARCHAR(80)',
        'task_type': "VARCHAR(40) NOT NULL DEFAULT 'general'",
        'visibility': "VARCHAR(20) NOT NULL DEFAULT 'project'",
        'created_by_id': 'INTEGER REFERENCES users(id)',
        'collaborators': json_t,
        'estimated_minutes': 'INTEGER',
        'checklist': json_t,
        'review_requirement': "VARCHAR(30) NOT NULL DEFAULT 'none'",
        'reviewer': "VARCHAR(150) NOT NULL DEFAULT ''",
        'client_reviewer': "VARCHAR(150) NOT NULL DEFAULT ''",
        'review_stage': "VARCHAR(30) NOT NULL DEFAULT ''",
        'review_history': json_t,
        'attachments': json_t,
        'links': json_t,
        'tags': json_t,
        'recurrence': json_t,
        'reminders': json_t,
        'type_fields': json_t,
        'branch': "VARCHAR(100) NOT NULL DEFAULT ''",
        'revision_no': 'INTEGER NOT NULL DEFAULT 1',
        'updated_at': ts_t,
        'completed_at': ts_t,
    }

EXPENSE_BILLABLE_AND_GST_COLUMNS = {
    'finance_expenses': {
        'customer_id': 'INTEGER REFERENCES parties(id)',
        'billable': 'BOOLEAN',
        'markup_bps': 'INTEGER',
        'reference_number': 'VARCHAR(80)',
        'tax_mode': 'VARCHAR(10)',
        'tax_paise': 'BIGINT',
        'place_of_supply': 'VARCHAR(2)',
    },
}

LEGACY_TRACKER_TABLES = ('costs', 'payments', 'financial_adjustments', 'payment_reversals')
ZOHO_BOOKKEEPING_COLUMNS = {
    'gl_journals': {'entry_date': 'VARCHAR(10)'},
    'gl_lines': {'party_id': 'INTEGER REFERENCES parties(id)'},
    'gl_account_profiles': {
        'account_type': "VARCHAR(32) NOT NULL DEFAULT ''",
        'description': "VARCHAR(300) NOT NULL DEFAULT ''",
        'is_active': 'BOOLEAN NOT NULL DEFAULT TRUE',
        'name': 'VARCHAR(180)',
        'display_code': 'VARCHAR(30)',
        'system_key': "VARCHAR(60) NOT NULL DEFAULT ''",
        'gl_kind': 'VARCHAR(24)',
    },
    'finance_direct_bills': {
        'taxable_paise': 'BIGINT',
        'cgst_paise': 'BIGINT NOT NULL DEFAULT 0',
        'sgst_paise': 'BIGINT NOT NULL DEFAULT 0',
        'igst_paise': 'BIGINT NOT NULL DEFAULT 0',
        'tds_section': "VARCHAR(16) NOT NULL DEFAULT ''",
        'tds_paise': 'BIGINT NOT NULL DEFAULT 0',
        'supply_type': "VARCHAR(10) NOT NULL DEFAULT 'intra'",
        'rcm_kind': "VARCHAR(30) NOT NULL DEFAULT ''",
        'rcm_paise': 'BIGINT NOT NULL DEFAULT 0',
        'po_id': 'INTEGER REFERENCES finance_purchase_orders(id)',
    },
    'finance_direct_bill_lines': {
        'tax_rate_bps': 'INTEGER NOT NULL DEFAULT 0',
        'tax_paise': 'BIGINT NOT NULL DEFAULT 0',
        'quantity': 'INTEGER',
        'unit_rate_paise': 'BIGINT',
    },
    'finance_account_budgets': {'project_id': 'INTEGER REFERENCES projects(id)'},
    'finance_vendor_credits': {'bill_id': 'INTEGER REFERENCES finance_direct_bills(id)'},
    'parties': {
        'email': "VARCHAR(120) NOT NULL DEFAULT ''",
        'pan': "VARCHAR(10) NOT NULL DEFAULT ''",
        'gst_treatment': "VARCHAR(30) NOT NULL DEFAULT 'unregistered'",
        'state_code': "VARCHAR(2) NOT NULL DEFAULT ''",
        'billing_address': "VARCHAR(300) NOT NULL DEFAULT ''",
        'shipping_address': "VARCHAR(300) NOT NULL DEFAULT ''",
        'payment_terms_days': 'INTEGER NOT NULL DEFAULT 30',
        'default_tds_section': "VARCHAR(16) NOT NULL DEFAULT ''",
        'bank_account_name': "VARCHAR(120) NOT NULL DEFAULT ''",
        'bank_ifsc': "VARCHAR(11) NOT NULL DEFAULT ''",
        'bank_masked_number': "VARCHAR(40) NOT NULL DEFAULT ''",
    },
}

PROJECT_LINK_COLUMNS = {
    'company_id': 'INTEGER REFERENCES accounting_entities(id)',
    'client_id': 'INTEGER REFERENCES parties(id)',
}

BILL_AND_PAYMENT_COLUMNS = {
    'finance_supplier_bills': {'bill_date': 'VARCHAR(10)', 'due_date': 'VARCHAR(10)', 'payment_terms_days': 'INTEGER'},
    'finance_supplier_payments': {'payment_date': 'VARCHAR(10)'},
    'finance_supplier_advances': {'payment_date': 'VARCHAR(10)'},
    'finance_text_entries': {'party_id': 'INTEGER REFERENCES parties(id)'},
    'finance_expenses': {'no_vendor_name': 'VARCHAR(120)', 'category_id': 'INTEGER REFERENCES finance_expense_categories(id)'},
}

# v101: a supplier bill line can name an item from the item and material list, and keep a quantity with decimals.
BILL_LINE_ITEM_COLUMNS = {
    'item_id': 'INTEGER REFERENCES finance_items(id)',
    'quantity_milli': 'BIGINT CONSTRAINT ck_bill_line_qty_milli CHECK (quantity_milli > 0)',
}

# v102: a quote line keeps its discount and the rate before it (the saved rate stays the rate after the discount).
QUOTE_LINE_DISCOUNT_COLUMNS = {
    'discount_bps': 'INTEGER CONSTRAINT ck_quote_line_disc CHECK (discount_bps > 0 AND discount_bps < 10000)',
    'list_rate_paise': 'BIGINT CONSTRAINT ck_quote_line_list_rate CHECK (list_rate_paise > 0)',
}
# v102: an account's profile row can carry a changed masked bank number and whether it takes postings once it is no
# longer a group (gl_accounts and registered_banks are never edited, so the newest profile row says what changed).
# v127: orders in parts of a unit, with the unit; the question of an RFI and who answers it; a corrected project update.
V127_COLUMNS = {
    'finance_po_lines': {'quantity_milli': 'BIGINT CONSTRAINT ck_po_line_qty_milli CHECK (quantity_milli > 0)', 'unit': 'VARCHAR(20)'},
    'finance_goods_receipts': {'quantity_milli': 'BIGINT CONSTRAINT ck_grn_qty_milli CHECK (quantity_milli > 0)'},
    'finance_material_issues': {'quantity_milli': 'BIGINT CONSTRAINT ck_issue_qty_milli CHECK (quantity_milli > 0)'},
    'project_rfis': {'question': 'TEXT', 'answer_by_id': 'INTEGER REFERENCES users(id)'},
    'project_updates': {'replaces_id': 'INTEGER REFERENCES project_updates(id)', 'removed': 'BOOLEAN'},
}
ACCOUNT_PROFILE_COLUMNS = {
    'masked_identifier': 'VARCHAR(40)',
    'posting_allowed': 'BOOLEAN',
}

FORM_FIELD_COLUMNS = {
    'projects': {
        'project_code': 'VARCHAR(40)', 'project_type': 'VARCHAR(60)', 'manager': 'VARCHAR(150)',
        'end_date': 'VARCHAR(30)', 'description': 'TEXT',
    },
    'tasks': {'priority': 'VARCHAR(20)', 'start_date': 'VARCHAR(30)', 'description': 'TEXT'},
    'users': {
        'email': 'VARCHAR(200)', 'phone': 'VARCHAR(20)', 'designation': 'VARCHAR(100)',
        'department': 'VARCHAR(100)', 'joining_date': 'VARCHAR(30)',
    },
}

# Existing v0.1 databases did not have a migration table. Legacy rows are
# classified as already-approved rather than silently switching to pending.


def _run_plpgsql(conn, statement: str) -> None:
    """v0.15.3: run one PostgreSQL function/trigger statement exactly as written.

    The ledger guard's RAISE messages use PL/pgSQL's own % placeholders. Through
    Connection.exec_driver_sql() psycopg 3 parses them as driver placeholders and refuses the
    statement ("only '%s', '%b', '%t' are allowed"). A DBAPI cursor called with no parameters
    sends the text unchanged, on the same connection and inside the same transaction."""
    cursor = conn.connection.cursor()
    try:
        cursor.execute(statement)
    finally:
        cursor.close()

def apply_migrations(engine):
    if engine.dialect.name == 'postgresql':
        with engine.begin() as connection:
            # Serialize inspection and all DDL across processes, not only threads.
            connection.execute(text('SELECT pg_advisory_xact_lock(734028461927)'))
            _apply_migrations(engine, connection)
    else:
        _apply_migrations(engine)


def _apply_migrations(engine, connection=None):
    # Detect whether DDL is actually needed before modifying ANY table.
    inspector=inspect(connection if connection is not None else engine)
    existing=set(inspector.get_table_names())
    expected=set(Base.metadata.tables)
    missing_tables=expected-existing
    needed_columns={
        'costs':{'status'},'payments':{'status','idempotency_key'},
        'chat_sessions':{'user_id', 'memory_scope_hash', 'memory_forgotten', 'title', 'pinned_at'}, 'settings':{'value_text'},
        'chat_messages': {'memory_words'},
        'approval_ticket_items':{'decided_at','last_edited_by'},
        'ai_corrections':{'project_id'},
        'users':{'totp_pending_session_hash'},
        'projects': set(PROJECT_LINK_COLUMNS),
        'client_contacts': {'party_id'},
        **{table: set(columns) for table, columns in BILL_AND_PAYMENT_COLUMNS.items()},
        **{table: set(columns) for table, columns in ZOHO_BOOKKEEPING_COLUMNS.items()},
    }
    for table, columns in FORM_FIELD_COLUMNS.items():
        needed_columns.setdefault(table, set()).update(columns)
    for table, columns in EXPENSE_BILLABLE_AND_GST_COLUMNS.items():
        needed_columns.setdefault(table, set()).update(columns)
    needed_columns.setdefault('tasks', set()).update(_task_panel_columns(engine.dialect.name))
    needed_columns.setdefault('projects', set()).update(PROGRESSIVE_PROJECT_COLUMNS)
    needed_columns.setdefault('finance_po_lines', set()).add('boq_item_id')
    needed_columns.setdefault('finance_direct_bill_lines', set()).update(BILL_LINE_ITEM_COLUMNS)
    needed_columns.setdefault('sales_quote_lines', set()).update(QUOTE_LINE_DISCOUNT_COLUMNS)
    needed_columns.setdefault('gl_account_profiles', set()).update(ACCOUNT_PROFILE_COLUMNS)
    needed_columns.setdefault('finance_bank_rules', set()).add('suggested_project_id')
    needed_columns.setdefault('finance_bank_statement_lines', set()).add('description')
    needed_columns.setdefault('task_links', set()).add('lag_days')
    needed_columns.setdefault('project_milestones', set()).add('stage_id')
    needed_columns.setdefault('sales_receipts', set()).add('note')
    needed_columns.setdefault('tasks', set()).add('assignee_id')
    for table, columns in V127_COLUMNS.items():
        needed_columns.setdefault(table, set()).update(columns)
    missing_columns={t:cols-{x['name'] for x in inspector.get_columns(t)}
                     for t,cols in needed_columns.items() if t in existing}
    # Version marker advances independently from any direct CREATE TABLE.
    version=0
    if 'schema_migrations' in existing:
        with (nullcontext(connection) if connection is not None else engine.connect()) as conn:
            version=int(conn.execute(text('SELECT COALESCE(MAX(version),0) FROM schema_migrations')).scalar() or 0)
    requires_ddl=bool(missing_tables or any(missing_columns.values()) or version<LATEST_VERSION)
    if not requires_ddl:
        return
    if version < 65:
        with (nullcontext(connection) if connection is not None else engine.connect()) as conn:
            present_tracker = [table for table in LEGACY_TRACKER_TABLES if table in existing]
            if conn.dialect.name == 'postgresql' and present_tracker:
                conn.execute(text(f'LOCK TABLE {", ".join(present_tracker)} IN SHARE ROW EXCLUSIVE MODE'))
            if any(table in existing and conn.scalar(text(f'SELECT EXISTS (SELECT 1 FROM {table})'))
                   for table in LEGACY_TRACKER_TABLES):
                raise RuntimeError('Old tracker entries were found. Stop and tell the developer.')
            if version < 63:
                _check_project_links_upgrade(conn, existing, missing_columns.get('projects', set()))
    existing_business=bool(existing.intersection({'projects','tasks','costs','payments','audit_events','chat_sessions'}))
    if existing_business:
        before_schema_migration(engine, f'StudioOS schema v{version} to v{LATEST_VERSION}')
    Base.metadata.create_all(connection if connection is not None else engine)
    with (nullcontext(connection) if connection is not None else engine.begin()) as conn:
        inspector=inspect(conn)
        def add_column(table, column, specification):
            cols={x['name'] for x in inspect(conn).get_columns(table)}
            if column not in cols:
                conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {column} {specification}'))
        add_column('costs','status',"VARCHAR(20) NOT NULL DEFAULT 'approved'")
        add_column('payments','status',"VARCHAR(20) NOT NULL DEFAULT 'approved'")
        add_column('payments','idempotency_key','VARCHAR(100)')
        add_column('chat_sessions','user_id','INTEGER')
        add_column('chat_sessions', 'memory_scope_hash', 'VARCHAR(64)')
        add_column('chat_sessions', 'memory_forgotten', 'BOOLEAN NOT NULL DEFAULT false')
        add_column('chat_messages', 'memory_words', 'TEXT')
        if engine.dialect.name=='sqlite':
            conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ux_payment_idempotency ON payments(idempotency_key)'))
        elif engine.dialect.name=='postgresql':
            conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ux_payment_idempotency ON payments(idempotency_key)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 1, 'Stage 1 security and finance tables', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=1)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 2, 'Stage 1.1 agents, provenance, and context history', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=2)"))

        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 3, 'Universal AI approval tickets and linked records', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=3)"))
        for table,fields in {'projects':{'deleted_at':'TIMESTAMP','client_phone':"VARCHAR(10) NOT NULL DEFAULT ''",'location':"VARCHAR(200) NOT NULL DEFAULT ''",'start_date':"VARCHAR(30) NOT NULL DEFAULT ''"},
                             'tasks':{'deleted_at':'TIMESTAMP','progress':'INTEGER NOT NULL DEFAULT 0'},
                             'costs':{'deleted_at':'TIMESTAMP','vendor_phone':"VARCHAR(10) NOT NULL DEFAULT ''",'payment_mode':"VARCHAR(25) NOT NULL DEFAULT ''",'expense_date':"VARCHAR(30) NOT NULL DEFAULT ''",'gst_included':'BOOLEAN','category':"VARCHAR(120) NOT NULL DEFAULT ''"},
                             'payments':{'deleted_at':'TIMESTAMP'},
                             'site_reports':{'deleted_at':'TIMESTAMP'},
                             'approval_tickets':{'reversed_at':'TIMESTAMP'},
                             'approval_ticket_items':{'field_evidence':"JSON NOT NULL DEFAULT '{}'"}}.items():
            for name,spec in fields.items():add_column(table,name,spec)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 4, 'Ticket preview provenance, reversals and edits', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=4)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 5, 'Client/vendor records and flexible reference notes', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=5)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 6, 'Expense payment metadata', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=6)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 7, 'Expense category metadata', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=7)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 8, 'Stage A holding inbox, design registry and dictionary infrastructure (NO dynamic business DDL)', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=8)"))
        # v9 (v0.6.2): idle-timeout tracking for login sessions. Additive only.
        add_column('login_sessions','last_seen_at','TIMESTAMP')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 9, 'Login session idle timeout tracking', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=9)"))
        # v10 (v0.6.3): two-factor login fields; project_members and login_attempts
        # tables are created by create_all above. Additive only.
        for name,spec in {'totp_enabled':'BOOLEAN NOT NULL DEFAULT FALSE','totp_secret':'VARCHAR(64)',
                          'totp_pending_secret':'VARCHAR(64)','totp_last_step':'BIGINT',
                          'recovery_code_hashes':'JSON'}.items():
            add_column('users',name,spec)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 10, 'Per-project access, persistent login throttling, two-factor login', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=10)"))
        # v11 (v0.9.0): record types (table via create_all), conversation freeze point,
        # tamper-evident chain. Additive only.
        add_column('approval_tickets','committed_through_message_id','INTEGER')
        add_column('chat_messages','chain_hash','VARCHAR(64)')
        add_column('audit_events','chain_hash','VARCHAR(64)')
        if version < 11:
            _backfill_chain(conn)
        elif os.getenv('STUDIOOS_ENV','').strip().lower()=='test':
            # v0.9.5 (review F07): a masked test copy has its history fingerprints cleared;
            # rebuild them as a TEST-ONLY baseline. Never done for live data, where a
            # missing fingerprint must stay visible to the integrity check.
            _backfill_chain(conn)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 11, 'Record types, waiting area, conversation freeze, tamper-evident history', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=11)"))
        # v12 (v0.9.3): AI connector keys and call log (tables via create_all). Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 12, 'AI connector keys and MCP call log', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=12)"))
        # v13 (v0.9.4): who entered/approved money records; payment method and date; site report date. Additive only.
        for table,name,spec in (('costs','created_by_id','INTEGER'),('costs','approved_by_id','INTEGER'),
                                ('payments','created_by_id','INTEGER'),('payments','approved_by_id','INTEGER'),
                                ('payments','payment_mode',"VARCHAR(25) NOT NULL DEFAULT ''"),('payments','paid_date',"VARCHAR(30) NOT NULL DEFAULT ''"),
                                ('site_reports','report_date',"VARCHAR(30) NOT NULL DEFAULT ''")):
            add_column(table,name,spec)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 13, 'Money record creator and approver; payment method and date; site report date', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=13)"))
        # v14: generic relationship engine and protected INR ledger tables; NO per-business-type DDL.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 14, 'Universal typed edges and protected INR accounting kernel', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=14)"))
        # v15: generic saved views, notification-only workflows, immutable journal corrections.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 15, 'Approved saved views, bounded notifications and journal reversals', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=15)"))
        # v16: separately approved supplier-advance policy, payments and allocations.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 16, 'Protected supplier advances and bill allocations', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=16)"))
        # v17: protected inventory/GRNI, consumption and independent statement reconciliation.
        # These are *engine* infrastructure tables, not one table per business concept.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 17, 'Approved GRNI inventory and evidence-backed bank reconciliation', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=17)"))
        # v18: once-only declarative calculation and document-template engine metadata.
        # New business formulae and document designs are only approved rows, never DDL.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 18, 'Approved deterministic calculations and document templates', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=18)"))
        # v19: the universal document engine's append-only definition and issuance history.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 19, 'Versioned document metadata and append-only issued/withdrawn snapshots', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=19)"))
        # v20 (v0.9.14): chart of accounts in groups, approved posting recipes, text entries
        # (engine tables via create_all), and on PostgreSQL the database itself refuses an
        # unbalanced journal or a line added to an earlier journal (studioos/ledger_guard.py).
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 20, 'Chart of accounts groups, posting recipes, text entries; database-enforced balanced journals', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=20)"))
        from .ledger_guard import POSTGRES_STATEMENTS, APPEND_ONLY_TABLES, POSTED_ONCE_TABLES
        # App code never edits posted journals; protect against direct DML as well.
        if engine.dialect.name=='sqlite':
            for tbl in ('gl_journals','gl_lines','universal_metadata_versions','universal_record_revisions','finance_reversals','universal_workflow_notices','finance_advance_policies','finance_inventory_policies','finance_bank_statement_lines','finance_bank_reconciliations',
                          'universal_calculations','universal_document_templates','universal_document_definition_revisions','universal_document_issues','finance_purchase_orders','gl_accounts','registered_banks','accounting_policies',
                          'accounting_entities','closed_accounting_periods')+APPEND_ONLY_TABLES+WORK_HISTORY_TABLES:
                for op in ('UPDATE','DELETE'):
                    name=f'guard_{tbl}_{op.lower()}'
                    conn.execute(text(f"CREATE TRIGGER IF NOT EXISTS {name} BEFORE {op} ON {tbl} BEGIN SELECT RAISE(ABORT, 'Protected journal and metadata history is immutable'); END"))
            for tbl in ('finance_supplier_advances','finance_advance_allocations','finance_goods_receipts','finance_material_issues','finance_supplier_bills','finance_supplier_payments')+POSTED_ONCE_TABLES:
                conn.execute(text(f"CREATE TRIGGER IF NOT EXISTS guard_{tbl}_delete BEFORE DELETE ON {tbl} BEGIN SELECT RAISE(ABORT, 'Posted advance history cannot be deleted'); END"))
                conn.execute(text(f"CREATE TRIGGER IF NOT EXISTS guard_{tbl}_posted_update BEFORE UPDATE ON {tbl} WHEN OLD.journal_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'Posted advance history cannot be modified'); END"))
        elif engine.dialect.name=='postgresql':
            conn.execute(text("""CREATE OR REPLACE FUNCTION studioos_forbid_immutable_mutation()
                              RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'Protected journal and metadata history is immutable'; END $$ LANGUAGE plpgsql"""))
            for tbl in ('gl_journals','gl_lines','universal_metadata_versions','universal_record_revisions','finance_reversals','universal_workflow_notices','finance_advance_policies','finance_inventory_policies','finance_bank_statement_lines','finance_bank_reconciliations',
                          'universal_calculations','universal_document_templates','universal_document_definition_revisions','universal_document_issues','finance_purchase_orders','gl_accounts','registered_banks','accounting_policies',
                          'accounting_entities','closed_accounting_periods')+APPEND_ONLY_TABLES+WORK_HISTORY_TABLES:
                name=f'guard_{tbl}_mutation'
                found=conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar()
                if not found:
                    conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                      'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
            for tbl in ('finance_supplier_advances','finance_advance_allocations','finance_goods_receipts','finance_material_issues','finance_supplier_bills','finance_supplier_payments')+POSTED_ONCE_TABLES:
                for suffix,op,condition in (('delete','DELETE',''),('posted_update','UPDATE','WHEN (OLD.journal_id IS NOT NULL)')):
                    name=f'guard_{tbl}_{suffix}'
                    found=conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar()
                    if not found:
                        conn.execute(text(f'CREATE TRIGGER {name} BEFORE {op} ON {tbl} '
                            f'FOR EACH ROW {condition} EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
            for statement in POSTGRES_STATEMENTS:
                _run_plpgsql(conn, statement)
        _v21_one_graph(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 21, 'Links to staff, tasks and files; link removal; addressed notices; reports; business packs', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=21)"))
        # v22 (v0.11.0): links that start at a task or staff member; AI call log, corrections, aliases.
        _v22_ai_reader(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 22, 'Links from tasks and staff; AI call log, corrections and approved aliases', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=22)"))
        # v23 (v0.12.0): approved dashboards and per-type layouts (append-only).
        _v23_views(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 23, 'Dashboards and per-type layouts', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=23)"))
        # v24 (v0.13.0): the append-only history of type changes and their undos.
        _v24_type_changes(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 24, 'Type change history', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=24)"))
        # v25 (v0.14.0): the intake inbox and the record of imported rows.
        _v25_intake(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 25, 'Intake inbox and imports', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=25)"))
        # v26 (v0.15.0): suggestions, asked questions, scheduled job runs, summaries.
        _v26_improve(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 26, 'Suggestions, scheduler and summaries', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=26)"))

        # Additive storage: retain the legacy setting value without truncation.
        add_column('settings','value_text','TEXT')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 27, 'Extended settings with legacy fallback', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=27)"))
        # v28 (v0.17.0): stages, links, workflows, templates, baselines, recycle list. New tables only (created above).
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 28, 'Work rules: stages, links, workflows, templates', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=28)"))
        # v29 (v0.18.0): time entries, leave, holidays, rates, estimates, timers. New tables only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 29, 'Time, calendar, rates and workload', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=29)"))
        # v30 (v0.20.0): area locks, legal holds, party registration type. New tables only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 30, 'Period area locks, legal holds, party tax profile', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=30)"))
        # v31 (v0.21.0): budgets and breaches. New tables only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 31, 'Work budgets and breach log', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=31)"))
        # v32 (v0.22.0): dated tax rule storage, empty. New table only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 32, 'Dated tax rule data (empty)', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=32)"))
        # v33: purchase order line detail for the owner-approval rule. New table only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 33, 'Purchase order lines', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=33)"))
        # v34 (UI-1): stored views and their immutable versions. New tables only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 34, 'Stored views and versions', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=34)"))
        # v35 (v0.23.1): encrypted two-factor secrets. Two new nullable columns only.
        add_2fa_secret_columns(conn)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 35, 'Encrypted two-factor secret columns', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=35)"))
        # v36: project chat messages. New table only (versions 33 to 35 are other branches' changes; each row is applied on its own).
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 36, 'Project chat', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=36)"))
        # v37: snag photo records (the files live in the intake store). New table only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 37, 'Snag photos', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=37)"))

        # v38: record approval time and who last changed proposal values.
        timestamp = 'DATETIME' if engine.dialect.name == 'sqlite' else 'TIMESTAMP WITH TIME ZONE'
        add_column('approval_ticket_items', 'decided_at', timestamp)
        add_column('approval_ticket_items', 'last_edited_by', 'INTEGER REFERENCES users(id)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 38, 'Approval timing and edit history', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=38)"))

        # v39: capture the project when a correction is recorded. Older rows have no verified scope.
        add_column('ai_corrections', 'project_id', 'INTEGER REFERENCES projects(id)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 39, 'AI correction project scope', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=39)"))

        for index in REVIEW_INDEXES:
            index.create(conn, checkfirst=True)
        add_column('users', 'totp_pending_session_hash', 'VARCHAR(64)')
        if engine.dialect.name == 'sqlite':
            conn.execute(text("INSERT OR IGNORE INTO settings (key, value, value_text) VALUES ('ai_reader_spend_lock', '', '')"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 40, 'Ledger and ticket indexes, append-only work history', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=40)"))

        for table, columns in BILL_AND_PAYMENT_COLUMNS.items():
            for column, sql_type in columns.items():
                add_column(table, column, sql_type)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 41, 'Supplier bill dates and terms, supplier payment dates', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=41)"))
        # The petty cash account table is created by metadata and protected above.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 42, 'Petty cash account assignments', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=42)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 43, 'Approved direct expenses', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=43)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 44, 'Staff liabilities and approved reimbursements', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=44)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 45, 'Approved supplier cash payments', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=45)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 46, 'Approved site expense company defaults', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=46)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 47, 'Supplier cash advances and allocations', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=47)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 48, 'Verified party links on typed money entries', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=48)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 49, 'Expense payee names for unregistered vendors', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=49)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 50, 'Approved expense category mappings', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=50)"))
        # v51: client portal (project_portals, client_contacts, client_login_codes, client_sessions are new tables made by create_all).
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 51, 'Client portal: per-project address, client contacts, one-time codes, client sessions', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=51)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 52, 'Approved direct multi-line supplier bills', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=52)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 53, 'Approved payments against direct supplier bills', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=53)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 54, 'Approved bank/cash transfers and manual journal entries', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=54)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 55, 'Approved bank feed rules and append-only unreconciliations', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=55)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 56, 'Approved document attachments across money entries', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=56)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 57, 'Versioned client quotes and acceptance locks', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=57)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 58, 'Approved client sales invoices with GST and section 170 rounding', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=58)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 59, 'Approved client receipts, advances, and advance allocations', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=59)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 60, 'Approved supplier credits and sales credit notes', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=60)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 61, 'Approved company GST and TDS tax settings', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=61)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) SELECT 62, 'Approved recurring templates and account-level monthly budgets', CURRENT_TIMESTAMP WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=62)"))

        for column, specification in PROJECT_LINK_COLUMNS.items():
            add_column('projects', column, specification)
            conn.execute(text(f'CREATE INDEX IF NOT EXISTS ix_projects_{column} ON projects({column})'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 63, 'Projects link to their company and client', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=63)"))
        for table, columns in ZOHO_BOOKKEEPING_COLUMNS.items():
            for column, sql_type in columns.items():
                add_column(table, column, sql_type)
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_gl_journals_entry_date ON gl_journals(entry_date)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_gl_lines_party_id ON gl_lines(party_id)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_finance_direct_bills_po_id ON finance_direct_bills(po_id)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_finance_vendor_credits_bill_id ON finance_vendor_credits(bill_id)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 64, 'Zoho-style Chart of Accounts, journal entry dates, party GL links, bill GST/TDS and partial PO billing', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=64)"))
        if version < 65:
            _retire_tracker_tables(conn, engine.dialect.name)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 65, 'Require an empty legacy money tracker before cut-over', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=65)"))
        add_column('client_contacts', 'party_id', 'INTEGER REFERENCES parties(id)')
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_client_contacts_party_id ON client_contacts(party_id)'))
        if engine.dialect.name == 'sqlite':
            conn.execute(text("CREATE TRIGGER IF NOT EXISTS guard_project_parties_delete BEFORE DELETE ON project_parties "
                              "BEGIN SELECT RAISE(ABORT, 'Project contact history cannot be deleted'); END"))
            conn.execute(text("CREATE TRIGGER IF NOT EXISTS guard_project_parties_update BEFORE UPDATE ON project_parties "
                              "WHEN OLD.removed_at IS NOT NULL OR NEW.removed_at IS NULL "
                              "OR OLD.id IS NOT NEW.id OR OLD.project_id IS NOT NEW.project_id OR OLD.party_id IS NOT NEW.party_id "
                              "OR OLD.role IS NOT NEW.role OR OLD.ticket_id IS NOT NEW.ticket_id OR OLD.created_at IS NOT NEW.created_at "
                              "BEGIN SELECT RAISE(ABORT, 'Project contact history can only be marked as removed'); END"))
        elif engine.dialect.name == 'postgresql' and not conn.scalar(text(
            "SELECT 1 FROM pg_trigger WHERE tgname = 'guard_project_parties_delete' "
            "AND tgrelid = 'project_parties'::regclass"
        )):
            conn.execute(text("CREATE TRIGGER guard_project_parties_delete BEFORE DELETE OR TRUNCATE ON project_parties "
                              "FOR EACH STATEMENT EXECUTE FUNCTION studioos_forbid_immutable_mutation()"))
            _run_plpgsql(conn, """CREATE OR REPLACE FUNCTION studioos_mark_project_party_removed() RETURNS trigger AS $$
                BEGIN
                    IF OLD.removed_at IS NOT NULL OR NEW.removed_at IS NULL OR
                       (OLD.id, OLD.project_id, OLD.party_id, OLD.role, OLD.ticket_id, OLD.created_at) IS DISTINCT FROM
                       (NEW.id, NEW.project_id, NEW.party_id, NEW.role, NEW.ticket_id, NEW.created_at) THEN
                        RAISE EXCEPTION 'Project contact history can only be marked as removed' USING ERRCODE = '23514';
                    END IF;
                    RETURN NEW;
                END $$ LANGUAGE plpgsql""")
            conn.execute(text("CREATE TRIGGER guard_project_parties_update BEFORE UPDATE ON project_parties "
                              "FOR EACH ROW EXECUTE FUNCTION studioos_mark_project_party_removed()"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 66, 'Approved project contact links and their history', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=66)"))
        add_column('finance_expense_categories', 'retired', 'BOOLEAN NOT NULL DEFAULT FALSE')
        add_column('documents', 'category', 'VARCHAR(60)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 67, 'Retirable Books expense categories and business file categories', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=67)"))
        # v68: nullable form fields plus two new tables created by metadata above.
        for table, columns in FORM_FIELD_COLUMNS.items():
            for name, specification in columns.items():
                add_column(table, name, specification)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 68, 'Approved form rules and optional record fields', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=68)"))
        # v69: metadata creates receipt links without changing any existing Books row.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 69, 'Approved receipt links on Books records', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=69)"))
        # v70 & v71: billable expenses + itemised GST expenses on Books.
        for table, columns in EXPENSE_BILLABLE_AND_GST_COLUMNS.items():
            for column, sql_type in columns.items():
                add_column(table, column, sql_type)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 70, 'Billable Books expenses: client, mark-up, reference and invoice link', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=70)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 71, 'Itemised Books expenses with GST', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=71)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 72, 'Work management: milestones, drawing revisions, RFIs, BOQ progress, leave requests', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=72)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 73, 'Passkeys (WebAuthn): passkeys, challenges, enrolment links', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=73)"))
        # Base.metadata.create_all adds both chat control tables on fresh installs and upgrades.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 74, 'Chat reply ratings and revision links', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=74)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 75, 'Server-verified figures for chat replies', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=75)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 76, 'Permission-scoped chat memory and forget control', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=76)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 77, 'Per-person chat alert preferences', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=77)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 78, 'Redacted user words for chat memory', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=78)"))
        # Base.metadata.create_all adds the hashed, one-time chat card token table.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 79, 'One-time chat card action tokens and task comments', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=79)"))
        # v80: personal tasks (nullable project_id), task types, planning, review & system fields.
        _apply_v72_tasks(conn, engine.dialect.name, add_column)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 80, 'Personal tasks, task types, start dates, reviews, subtasks and planning fields', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=80)"))
        # v81: progressive project setup, invoice-derived budgets, and append-only budget revisions.
        for column, sql_type in PROGRESSIVE_PROJECT_COLUMNS.items():
            add_column('projects', column, sql_type)
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_projects_budget_source_invoice_id ON projects(budget_source_invoice_id)'))
        if 'budget_paise' in {c['name'] for c in inspect(conn).get_columns('projects')}:
            conn.execute(text(
                "UPDATE projects SET approved_budget_paise = budget_paise, budget_status = 'approved' "
                "WHERE approved_budget_paise IS NULL AND (budget_status IS NULL OR budget_status = 'not_decided') AND budget_paise > 0"
            ))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 81, 'Progressive project setup, invoice-derived budgets, and budget revision history', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=81)"))
        # v82: extend task_comments with author_name/body/mentions/chain_hash and add task_templates.
        _json_t = 'JSONB' if engine.dialect.name == 'postgresql' else 'JSON'
        add_column('task_comments', 'author_name', "VARCHAR(150) DEFAULT ''")
        add_column('task_comments', 'body', 'TEXT')
        add_column('task_comments', 'mentions', _json_t)
        add_column('task_comments', 'chain_hash', 'VARCHAR(64)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 82, 'Per-task discussion comments metadata and reusable stage task templates', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=82)"))
        # v83: notification core (R1): notification_events, notification_reads, notification_preferences are new tables made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 83, 'Notification core: in-app events, read receipts and quiet hours', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=83)"))
        # v84: phone alerts: push_subscriptions and notification_pushes are new tables made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 84, 'Phone alerts: push subscriptions and push delivery record', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=84)"))
        # v85: a purchase order line may name the BOQ item it buys for. Additive: one nullable column, no data touched.
        add_column('finance_po_lines', 'boq_item_id', 'INTEGER REFERENCES boq_items(id)')
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_finance_po_lines_boq_item_id ON finance_po_lines(boq_item_id)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 85, 'Purchase order lines can name the BOQ item they buy for', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=85)"))
        # v86: email notices and calendar links: notification_email_choices, notification_emails and calendar_feeds are new
        # tables made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 86, 'Email notices and private calendar links', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=86)"))
        # v87: Books extras: switching off bank rules and recurring templates, client and supplier refunds, applying a
        # client credit note to an invoice later, and undoing a supplier credit applied to a bill. Six new tables made
        # by create_all (finance_bank_rule_stops, finance_recurring_entry_stops, sales_client_refunds,
        # finance_supplier_refunds, sales_credit_note_allocations, finance_allocation_undos). Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 87, 'Books: stop rules and templates, refunds, apply credit notes, undo applied supplier credits', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=87)"))
        # v88: decimal quantities on quotes and invoices (quantity_milli, thousandths), CGST/SGST split on credit notes
        # (sgst_account_id), and two new tables made by create_all: sales_invoice_write_offs (bad debts) and
        # finance_account_budget_clears (removing a monthly budget). Additive only: nullable columns, no data touched.
        add_column('sales_quote_lines', 'quantity_milli', 'BIGINT CONSTRAINT ck_quote_line_qty_milli CHECK (quantity_milli > 0)')
        add_column('sales_invoice_lines', 'quantity_milli', 'BIGINT CONSTRAINT ck_inv_line_qty_milli CHECK (quantity_milli > 0)')
        add_column('sales_credit_notes', 'sgst_account_id', 'INTEGER REFERENCES gl_accounts(id)')
        add_column('finance_vendor_credits', 'sgst_account_id', 'INTEGER REFERENCES gl_accounts(id)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 88, 'Books: decimal quantities, CGST and SGST on credit notes, bad debt write-offs, removing a budget', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=88)"))
        # v89: People tab phase 1. people_profiles, people_jobs and people_leave_policies are new tables made by create_all.
        # A holiday may be for one state or a half day, and a pay change may say why. Additive: nullable columns, no data
        # touched.
        add_column('work_holidays', 'state', 'VARCHAR(2)')
        add_column('work_holidays', 'half_day', 'BOOLEAN DEFAULT false')
        add_column('staff_salaries', 'reason', 'TEXT')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 89, 'People tab: person details, dated jobs, state holidays, half days and leave policy', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=89)"))
        # v90: a bank rule may suggest the project a matching bank line belongs to. Additive: one nullable column, no data touched.
        add_column('finance_bank_rules', 'suggested_project_id', 'INTEGER REFERENCES projects(id)')
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_finance_bank_rules_suggested_project_id ON finance_bank_rules(suggested_project_id)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 90, 'Bank rules can suggest a project', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=90)"))
        # v91: People tab phase 2, leave. people_leave_adjustments is a new table made by create_all. A leave request names
        # the policy's leave type, and a leave policy may set the most paid leave days in a month. Additive: nullable
        # columns, no data touched.
        add_column('leave_requests', 'leave_type', 'VARCHAR(40)')
        add_column('people_leave_policies', 'monthly_limit', 'INTEGER')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 91, 'People tab: leave types on requests, monthly leave limit, leave balance adjustments', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=91)"))
        # v92: People tab phase 3. people_attendance_corrections is a new table made by create_all. A one-day leave may
        # be for half the day, and the leave policy may say after how many days comp-off lapses. Additive: nullable
        # columns, no data touched.
        add_column('leave_requests', 'half_day', 'VARCHAR(10)')
        add_column('people_leave_policies', 'comp_off_expiry_days', 'INTEGER')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 92, 'People tab: half-day leave, comp-off expiry, attendance corrections', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=92)"))
        # v93: chart of accounts. Four nullable or defaulted profile columns; the three new tables (code settings, default
        # accounts, moved entries) come from create_all above. Additive only: no row is changed or removed.
        for column, spec in ZOHO_BOOKKEEPING_COLUMNS['gl_account_profiles'].items():
            add_column('gl_account_profiles', column, spec)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 93, 'Chart of accounts: names and codes, system accounts, default accounts, moved entries', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=93)"))
        # v94: bank matching version 2. Three new tables (matches, parts, undos) come from create_all above; additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 94, 'Bank matching v2: several lines to several entries, with adjustments', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=94)"))
        # v95: excluded bank lines (two new append-only tables from create_all above) and bank rules version 2 (three
        # nullable or defaulted columns); additive only.
        add_column('registered_banks', 'kind', "VARCHAR(10) DEFAULT 'bank'")
        add_column('finance_bank_rules', 'criteria', 'JSON')
        add_column('finance_bank_rules', 'match_all', 'BOOLEAN DEFAULT TRUE')
        add_column('finance_bank_rules', 'record_as', 'VARCHAR(20)')
        # report speed (plan 15.1): indexes only, no data change
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_gl_lines_account_id ON gl_lines(account_id)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_gl_lines_project_id ON gl_lines(project_id)'))
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_gl_journals_entity_entry_date ON gl_journals(entity_id, entry_date)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 95, 'Bank lines can be excluded and restored; bank rules version 2', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=95)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 104, 'Task workflow versions, rooms and trades', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=104)"))
        # Directory and delivery tables and their constraints are installed by metadata.create_all above.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 105, 'Project directory, source links and delivery snapshots', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=105)"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 106, 'Personal project widget order', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=106)"))
        # v107: a bank statement line keeps the bank's description beside its reference. One nullable column; no row is changed.
        add_column('finance_bank_statement_lines', 'description', 'VARCHAR(300)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 107, 'Bank statement line description', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=107)"))
        # v108: site work. Eight new tables from create_all; no existing table or row is changed, and every project starts switched off.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 108, 'Site work: project switch, snag steps, checklists, report fields and photos', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=108)"))
        # v109: drawings on site. Five new tables from create_all; drawing_revisions is not changed.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 109, 'Drawings on site: the revision in use, pins and their review, line-up of two revisions', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=109)"))
        # v110: drawing over photos. One new append-only table from create_all; no photo row or file is changed.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 110, 'Marks drawn over site and snag photos', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=110)"))
        # v111: messages to everyone. Two new tables from create_all; no existing table or row is changed.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 111, 'Messages the Admin sends to everyone, and who tapped Got it', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=111)"))
        # v113: create_all adds people_teams and people_team_members.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 113, 'People teams and memberships', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=113)"))
        # v114: project schedules. One new table from create_all (the client schedule switch), wait days on a task link (0 on
        # every link there is) and the stage a milestone follows (empty: a milestone stays as people typed it).
        add_column('task_links', 'lag_days', 'INTEGER NOT NULL DEFAULT 0')
        add_column('project_milestones', 'stage_id', 'INTEGER REFERENCES project_stages(id)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 114, 'Project schedules: wait days on links, milestones that follow a stage, client schedule switch', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=114)"))
        # v115: the daily site report in lines. Two new tables from create_all and three nullable columns; no saved report is changed.
        for name, spec in (('plan_date', 'VARCHAR(10)'), ('no_work_reason', 'TEXT'), ('replaces_id', 'INTEGER')):
            add_column('site_report_details', name, spec)
        conn.execute(text('CREATE UNIQUE INDEX IF NOT EXISTS ux_site_report_replaces ON site_report_details(replaces_id)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 115, 'Daily site report: workers by trade, work lines, plan for the next day, corrections', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=115)"))
        # v116: a note on a client payment. One nullable column; no saved payment is changed.
        add_column('sales_receipts', 'note', 'VARCHAR(500)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 116, 'Note on a client payment', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=116)"))
        # v117: a person may name and pin their own conversations. Two nullable columns; no message or conversation is changed.
        add_column('chat_sessions', 'title', 'VARCHAR(80)')
        add_column('chat_sessions', 'pinned_at', 'TIMESTAMP WITH TIME ZONE' if engine.dialect.name == 'postgresql' else 'DATETIME')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 117, 'Conversations can be named and pinned', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=117)"))
        # v118: connected Google accounts: google_connections, user_profiles and invitations are new tables made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 118, 'Connected Google accounts, own profiles and email invitations', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=118)"))
        # v119: password reset links sent by email. password_resets is a new table made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 119, 'Password reset links by email', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=119)"))
        # v120: written project updates and pinned projects. Two new tables made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 120, 'Project updates and pinned projects', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=120)"))
        # v121: connected Todoist accounts. todoist_connections is a new table made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 121, 'Connected Todoist accounts', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=121)"))
        # v122: a task points at the account of the person it is assigned to. One nullable column, filled only where the
        # assignee text names exactly one account. The text itself is not changed.
        add_column('tasks', 'assignee_id', 'INTEGER REFERENCES users(id)')
        conn.execute(text('CREATE INDEX IF NOT EXISTS ix_tasks_assignee_id ON tasks(assignee_id)'))
        same = ('(lower(trim(u.username)) = lower(trim(tasks.assignee)) '
                'OR lower(trim(u.display_name)) = lower(trim(tasks.assignee)))')
        conn.execute(text(f'UPDATE tasks SET assignee_id = (SELECT MIN(u.id) FROM users u WHERE {same}) '
                          f"WHERE assignee_id IS NULL AND trim(assignee) <> '' AND (SELECT COUNT(*) FROM users u WHERE {same}) = 1"))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 122, 'Tasks point at the account of their assignee', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=122)"))
        # v123: comments on custom records. record_comments is a new table made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 123, 'Comments on records', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=123)"))
        # v124: following a record. record_follows is a new table made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 124, 'Following records', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=124)"))
        # v125: locking records. record_locks is a new table made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 125, 'Locked records', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=125)"))
        # v126: private notes on records. private_record_notes is a new table made by create_all. Additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 126, 'Private notes on records', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=126)"))
        # v127: nullable columns on five tables, and finance_po_closures, a new table made by create_all. Additive only.
        for table, columns in V127_COLUMNS.items():
            for name, spec in columns.items():
                add_column(table, name, spec)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 127, 'Order units, part quantities and closing an order; RFI question; corrected project updates', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=127)"))
        # v112: checking in from a phone. Three new tables from create_all, and one nullable column: a person's own working days.
        add_column('people_jobs', 'work_week', 'VARCHAR(300)')
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 112, 'Phone check-in with approval; working days of part-time staff', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=112)"))
        # v103: AI chat V2 working state (five new tables from create_all: ai_turns, ai_turn_events, ai_drafts, ai_draft_versions,
        # chat_message_sources). Additive only; no existing table or row is changed, and none of them holds business state.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 103, 'AI chat V2: stored turns and events, versioned drafts, reply sources', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=103)"))
        # v102: a quote line keeps its discount and the rate before it. Two nullable columns; no row is changed.
        for column, spec in QUOTE_LINE_DISCOUNT_COLUMNS.items():
            add_column('sales_quote_lines', column, spec)
        # Also two nullable columns on account profile rows: a changed masked bank number, and posting allowed again.
        for column, spec in ACCOUNT_PROFILE_COLUMNS.items():
            add_column('gl_account_profiles', column, spec)
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 102, 'Quote line discounts; account profiles keep a changed bank number and group setting', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=102)"))
        # v101: the item and material list (one new append-only table from create_all) and two nullable columns on supplier
        # bill lines: the item, and the quantity in thousandths. Additive only; no row is changed.
        for column, spec in BILL_LINE_ITEM_COLUMNS.items():
            add_column('finance_direct_bill_lines', column, spec)
        if engine.dialect.name in ('sqlite', 'postgresql'):
            conn.execute(text('CREATE INDEX IF NOT EXISTS ix_finance_direct_bill_lines_item_id ON finance_direct_bill_lines(item_id)'))
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 101, 'Item and material list; item and decimal quantity on supplier bill lines', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=101)"))
        # v100: reverse charge on supplier bills (two defaulted columns, added by the column list above) and a saved import mapping
        # for each bank (one new table from create_all); additive only.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 100, 'Reverse charge on bills; saved bank import mapping; budgets by project', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=100)"))
        # v99: journal templates and automatic reversing journals (two new tables from create_all above); nothing to alter.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 99, 'Journal templates and reversing journals on a date', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=99)"))
        # v98: fixed assets and monthly depreciation (two new append-only tables from create_all above); nothing to alter.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 98, 'Fixed assets and depreciation', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=98)"))
        # v97: reporting tags (two new append-only tables from create_all above); nothing to alter.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 97, 'Reporting tags', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=97)"))
        # v96: saved and scheduled reports (two new tables from create_all above); nothing to alter.
        conn.execute(text("INSERT INTO schema_migrations(version, description, applied_at) "
                          "SELECT 96, 'Saved and scheduled reports', CURRENT_TIMESTAMP "
                          "WHERE NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=96)"))
    if engine.dialect.name == 'sqlite':
        _sqlite_make_tasks_project_nullable(engine)


def _apply_v72_tasks(conn, dialect: str, add_column) -> None:
    if dialect == 'postgresql':
        conn.execute(text('ALTER TABLE tasks ALTER COLUMN project_id DROP NOT NULL'))
    for column, sql_type in _task_panel_columns(dialect).items():
        add_column('tasks', column, sql_type)
    conn.execute(text('CREATE INDEX IF NOT EXISTS ix_tasks_created_by_id ON tasks(created_by_id)'))


def _sqlite_make_tasks_project_nullable(engine) -> None:
    """Rebuild SQLite tasks table when project_id is still NOT NULL, preserving every row."""
    with engine.connect() as probe:
        info = probe.execute(text('PRAGMA table_info(tasks)')).fetchall()
    proj_col = next((row for row in info if row[1] == 'project_id'), None)
    if not proj_col or proj_col[3] == 0:
        return
    cols = [row[1] for row in info]
    col_list = ', '.join(f'"{c}"' for c in cols)
    from sqlalchemy.schema import CreateTable
    from .db import Task
    create_sql = str(CreateTable(Task.__table__).compile(dialect=engine.dialect))
    temp_create_sql = create_sql.replace('CREATE TABLE tasks', 'CREATE TABLE tasks_v72_new', 1)
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute('PRAGMA foreign_keys=OFF')
        raw.commit()
        cur.execute('BEGIN')
        cur.execute('DROP TABLE IF EXISTS tasks_v72_new')
        cur.execute(temp_create_sql)
        cur.execute(f'INSERT INTO tasks_v72_new ({col_list}) SELECT {col_list} FROM tasks')
        cur.execute('DROP TABLE tasks')
        cur.execute('ALTER TABLE tasks_v72_new RENAME TO tasks')
        cur.execute('CREATE INDEX IF NOT EXISTS ix_tasks_project_id ON tasks (project_id)')
        cur.execute('CREATE INDEX IF NOT EXISTS ix_tasks_created_by_id ON tasks (created_by_id)')
        cur.execute('CREATE INDEX IF NOT EXISTS ix_tasks_assignee_id ON tasks (assignee_id)')
        raw.commit()
        cur.execute('PRAGMA foreign_keys=ON')
        cur.close()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


def _retire_tracker_tables(conn, dialect):
    message = 'The old money tracker is read-only. Use Books.'
    if dialect == 'postgresql':
        conn.execute(text(f"""CREATE OR REPLACE FUNCTION studioos_refuse_tracker_write()
            RETURNS trigger AS $$ BEGIN RAISE EXCEPTION '{message}' USING ERRCODE = '23514'; END $$ LANGUAGE plpgsql"""))
        for table in LEGACY_TRACKER_TABLES:
            name = f'guard_{table}_read_only'
            if conn.scalar(text('SELECT 1 FROM pg_trigger WHERE tgname = :name AND tgrelid = to_regclass(:table)'),
                           {'name': name, 'table': table}):
                continue
            conn.execute(text(f'CREATE TRIGGER {name} BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {table} '
                              'FOR EACH STATEMENT EXECUTE FUNCTION studioos_refuse_tracker_write()'))
    elif dialect == 'sqlite':
        for table in LEGACY_TRACKER_TABLES:
            for operation in ('INSERT', 'UPDATE', 'DELETE'):
                conn.execute(text(f'CREATE TRIGGER IF NOT EXISTS guard_{table}_{operation.lower()}_read_only '
                                  f"BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT, '{message}'); END"))


def _check_project_links_upgrade(conn, existing, missing_project_columns):
    if 'finance_project_companies' in existing and conn.scalar(
        text('SELECT EXISTS (SELECT 1 FROM finance_project_companies)')
    ):
        raise RuntimeError('This upgrade expected no project data yet. Stop and tell the developer.')

    if {'projects', 'accounting_entities'} <= existing:
        unassigned = '' if 'company_id' in missing_project_columns else ' WHERE company_id IS NULL'
        if conn.scalar(text('SELECT EXISTS (SELECT 1 FROM accounting_entities)')) and conn.scalar(
            text(f'SELECT EXISTS (SELECT 1 FROM projects{unassigned})')
        ):
            raise RuntimeError('This upgrade expected no project data yet. Stop and tell the developer.')


def add_2fa_secret_columns(conn):
    """v35: encrypted two-factor secret columns. Additive and nullable; the old plain columns stay as they are."""
    cols={x['name'] for x in inspect(conn).get_columns('users')}
    for name in ('totp_secret_enc','totp_pending_secret_enc'):
        if name not in cols:
            conn.execute(text(f'ALTER TABLE users ADD COLUMN {name} VARCHAR(300)'))


def _v21_one_graph(conn, dialect):
    """v0.10.0 (studioos/graph_migration.py). Existing links keep their ids; nothing is deleted."""
    from . import graph_migration as gm
    from .db import UniversalEdge
    if dialect=='postgresql':
        for statement in gm.postgres_edge_statements():
            conn.exec_driver_sql(statement)
        for tbl in gm.postgres_guard_tables():
            name=f'guard_{tbl}_mutation'
            if not conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar():
                conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                  'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
        return
    if dialect!='sqlite':
        return
    columns={x['name'] for x in inspect(conn).get_columns('universal_edges')}
    if gm.sqlite_needs_edge_rebuild(columns):
        for statement in gm.sqlite_edge_rebuild_before():
            conn.exec_driver_sql(statement)
        UniversalEdge.__table__.create(conn)
        for statement in gm.sqlite_edge_rebuild_after():
            conn.exec_driver_sql(statement)
    if 'for_user_id' not in {x['name'] for x in inspect(conn).get_columns('universal_workflow_notices')}:
        conn.exec_driver_sql(gm.sqlite_notice_column())
    for statement in gm.sqlite_guard_statements():
        conn.exec_driver_sql(statement)



def _v22_ai_reader(conn, dialect):
    """v0.11.0 (studioos/graph_migration.py). Existing links and link types keep their ids; nothing is deleted."""
    from . import graph_migration as gm
    from .db import UniversalEdge, UniversalRelationshipType
    if dialect=='postgresql':
        for statement in gm.postgres_v22_statements():
            conn.exec_driver_sql(statement)
        for tbl in gm.postgres_v22_guard_tables():
            name=f'guard_{tbl}_mutation'
            if not conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar():
                conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                  'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
        return
    if dialect!='sqlite':
        return
    fks=[(x.get('referred_table'),c) for x in inspect(conn).get_foreign_keys('universal_relationship_types') for c in x.get('constrained_columns',[])]
    rel_rebuilt=gm.sqlite_rel_needs_rebuild(fks)
    if rel_rebuilt:
        for statement in gm.sqlite_rel_rebuild_before():
            conn.exec_driver_sql(statement)
        UniversalRelationshipType.__table__.create(conn)
        for statement in gm.sqlite_rel_rebuild_after():
            conn.exec_driver_sql(statement)
    columns={x['name'] for x in inspect(conn).get_columns('universal_edges')}
    if gm.sqlite_v22_edge_needs_rebuild(columns,rel_rebuilt):
        for statement in gm.sqlite_v22_edge_rebuild_before():
            conn.exec_driver_sql(statement)
        UniversalEdge.__table__.create(conn)
        for statement in gm.sqlite_v22_edge_rebuild_after(columns):
            conn.exec_driver_sql(statement)
    if rel_rebuilt:
        for statement in gm.sqlite_rel_drop_old():
            conn.exec_driver_sql(statement)
    for statement in gm.sqlite_v22_guard_statements():
        conn.exec_driver_sql(statement)


def _v23_views(conn, dialect):
    """v0.12.0: the table comes from the model (create_all); this adds the append-only guards."""
    from . import graph_migration as gm
    if dialect=='postgresql':
        for tbl in gm.postgres_v23_guard_tables():
            name=f'guard_{tbl}_mutation'
            if not conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar():
                conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                  'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
    elif dialect=='sqlite':
        for statement in gm.sqlite_v23_guard_statements():
            conn.exec_driver_sql(statement)


def _v24_type_changes(conn, dialect):
    from . import graph_migration as gm
    if dialect=='postgresql':
        for tbl in gm.postgres_v24_guard_tables():
            name=f'guard_{tbl}_mutation'
            if not conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar():
                conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                  'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
    elif dialect=='sqlite':
        for statement in gm.sqlite_v24_guard_statements():
            conn.exec_driver_sql(statement)


def _v25_intake(conn, dialect):
    from . import graph_migration as gm
    if dialect=='postgresql':
        for tbl in gm.postgres_v25_guard_tables():
            name=f'guard_{tbl}_mutation'
            if not conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar():
                conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                  'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
    elif dialect=='sqlite':
        for statement in gm.sqlite_v25_guard_statements():
            conn.exec_driver_sql(statement)


def _v26_improve(conn, dialect):
    from . import graph_migration as gm
    if dialect=='postgresql':
        for statement in gm.postgres_v26_statements():
            conn.exec_driver_sql(statement)
        for tbl in gm.postgres_v26_guard_tables():
            name=f'guard_{tbl}_mutation'
            if not conn.execute(text('SELECT 1 FROM pg_trigger WHERE tgname=:name AND NOT tgisinternal'),{'name':name}).scalar():
                conn.execute(text(f'CREATE TRIGGER {name} BEFORE UPDATE OR DELETE ON {tbl} '
                                  'FOR EACH ROW EXECUTE FUNCTION studioos_forbid_immutable_mutation()'))
    elif dialect=='sqlite':
        for statement in gm.sqlite_v26_guard_statements():
            conn.exec_driver_sql(statement)


def _backfill_chain(conn):
    """Fingerprint every existing chat message and audit entry, oldest first."""
    from .chain import CHAINED, row_hash
    for table, fields in CHAINED.items():
        rows = conn.execute(text(f"SELECT {', '.join(fields)}, chain_hash FROM {table} ORDER BY id")).mappings().all()
        previous = None
        for row in rows:
            if row['chain_hash']:
                previous = row['chain_hash']
                continue
            value = row_hash(table, previous, dict(row))
            conn.execute(text(f'UPDATE {table} SET chain_hash = :h WHERE id = :i'), {'h': value, 'i': row['id']})
            previous = value
