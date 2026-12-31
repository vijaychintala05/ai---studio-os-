"""What Sensy can read, one line for every table. ``tests/test_agent_coverage.py`` fails when a table is added and
not sorted here, so a new feature is decided on purpose and not forgotten. This file grants nothing: access is decided by
``data_workspace`` and by each screen's own role checks."""
from __future__ import annotations

# In the private copy Sensy can query.
COPY = """
    projects tasks task_comments time_entries work_leave leave_requests site_reports project_milestones
    drawing_revisions project_rfis boq_items users sales_invoices sales_receipts finance_supplier_bills
    finance_direct_bills finance_supplier_payments finance_direct_bill_payments accounting_entities gl_accounts
    finance_expense_categories parties sales_quotes finance_purchase_orders sales_credit_notes sales_advances
    sales_invoice_write_offs finance_expenses project_chat_messages client_chat_messages client_decisions
    people_checkins work_holidays record_types flexible_records
""".split()

# Read through one of the app's screens (``agent_screens.SCREENS``). A screen may show a part of a table.
SCREEN = {
    'people': 'people_profiles people_jobs people_teams people_team_members user_profiles',
    'work_calendar': 'people_leave_policies',
    'announcements': 'announcements announcement_acks',
    'approvals': 'approval_tickets approval_ticket_items',
    'notifications': 'notification_events notification_reads',
    'project_updates': 'project_updates',
    'stages': 'project_stages task_structure',
    'project_team': 'project_members',
    'documents': 'documents',
    'site': 'site_snags site_checks site_check_answers site_report_details site_report_workers site_report_lines site_photos',
    'schedule': 'project_baselines task_links project_schedule_settings',
    'items': 'finance_items',
    'journals_and_transfers': 'finance_transfers finance_manual_journals',
    'fixed_assets': 'finance_fixed_assets finance_asset_depreciations',
    'stock': 'finance_goods_receipts finance_material_issues',
    'banks': 'registered_banks',
    'bank_lines': 'finance_bank_statement_lines',
    'ledger_journals': 'gl_journals gl_lines',
    'petty_cash': 'finance_petty_cash_accounts',
    'staff_claims': 'finance_staff_reimbursements finance_staff_accounts',
    'supplier_advances': 'finance_supplier_advances finance_supplier_cash_advances',
    'report_tags': 'finance_reporting_tags',
    'journal_templates': 'finance_journal_templates',
    'recurring_entries': 'finance_recurring_entries finance_recurring_entry_stops',
    'saved_reports': 'finance_saved_reports',
    'chart_of_accounts': 'finance_default_accounts finance_standard_installs finance_chart_settings gl_account_profiles',
    'account_watchlist': 'finance_account_watches',
    'reversals': 'finance_reversals',
    'closed_periods': 'closed_accounting_periods',
    'period_locks': 'period_area_locks',
    'legal_holds': 'legal_holds',
    'tax_profile': 'party_tax_profiles',
    'undeposited': 'finance_deposit_parts',
    'bank_summary': 'finance_bank_period_recs finance_bank_period_rec_undos finance_bank_line_exclusions finance_bank_line_restores',
    'bank_rules': 'finance_bank_rules finance_bank_rule_stops finance_bank_matches',
    'bank_matches': 'finance_bank_reconciliations finance_bank_match_parts finance_bank_unmatches finance_bank_unreconciliations',
    'expenses': 'finance_expense_billings',
    'expense': 'finance_expense_lines finance_attachments',
    'contact': 'finance_supplier_refunds finance_advance_allocations finance_vendor_credits',
    'client_statement': 'sales_client_refunds',
    'sales_invoices': 'sales_invoice_lines',
    'invoice_payments': 'sales_advance_allocations sales_credit_note_allocations',
    'quotes': 'sales_quote_lines sales_quote_acceptances',
    'project_budgets': 'work_budgets budget_breaches',
    'person_leave': 'people_leave_adjustments people_attendance_corrections',
    'deleted_tasks': 'work_deletions',
    'snag': 'site_snag_events snag_photos',
    'running_timer': 'time_timers',
    'quiet_hours': 'notification_preferences',
    'email_notices': 'notification_email_choices',
    'my_summaries': 'summary_deliveries',
    'improvement_ideas': 'improve_suggestions',
    'saved_dashboards': 'view_specs view_spec_versions',
    'documents_due': 'universal_document_templates',
    'issued_documents': 'universal_document_issues',
    'workflow_notices': 'universal_workflow_notices',
}

# Never read by Sensy.
NEVER = {
    'Sign-in data, keys and links to other services': """
        login_attempts login_sessions passkeys passkey_challenges enrolment_links password_resets invitations
        client_login_codes client_sessions connector_tokens google_connections todoist_connections
        push_subscriptions calendar_feeds settings
    """.split(),
    'Pay and cost rates': """
        staff_salaries cost_rates
    """.split(),
    'Private chats and AI working data': """
        chat_sessions chat_messages chat_card_tokens chat_feedback chat_revisions chat_figure_snapshots
        chat_block_snapshots context_summaries ai_turns ai_turn_events ai_drafts ai_draft_versions
        chat_message_sources ai_call_log ai_corrections asked_questions name_aliases mcp_calls
        client_conversation_proofs
    """.split(),
    "The app's own logs and internal bookkeeping": """
        audit_events write_journal schema_migrations job_runs work_transition_log
    """.split(),
}

# Not wired yet. Sensy may still learn parts of these from another table or screen; move a line up when it can read it.
NOT_YET = """
    accounting_policies chat_alert_preferences client_contacts costs custom_field_values data_dictionary_entries
    drawing_lineups drawing_pin_reviews drawing_pins drawing_site_use drawing_use_log field_rules
    finance_account_budget_clears finance_account_budgets finance_advance_policies finance_allocation_undos
    finance_auto_reversals finance_bank_access finance_bank_import_mappings finance_cash_advance_allocations
    finance_deposits finance_direct_bill_allocations finance_direct_bill_lines finance_entry_moves
    finance_inventory_policies finance_journal_tags finance_po_lines finance_project_companies
    finance_report_schedules finance_supplier_cash_payments finance_tax_settings finance_text_entries
    financial_adjustments gl_posting_recipes intake_imports intake_items new_type_inbox notification_emails
    notification_pushes payment_reversals payments people_checkin_decisions people_checkin_evidence
    photo_markups portal_activity portal_activity_reads project_areas project_budget_revisions
    project_classifications project_delivery_versions project_parties project_pins project_portals
    project_widget_order record_attachments schema_designs schema_suggestions site_check_templates site_settings
    task_estimates task_templates tax_rules ticket_record_events ticket_record_links time_entry_log
    universal_calculations universal_document_definition_revisions universal_edges universal_metadata_versions
    universal_pack_installs universal_record_revisions universal_relationship_types universal_reports
    universal_saved_views universal_type_changes universal_view_definitions universal_workflows work_templates
    work_workflows
""".split()
