# StudioOS v0.5 — Demo vs live provider benchmark

## Measurement status

| Metric | Offline demo | OpenAI live |
|---|---|---|
| Cases passed | 44/44 | NOT RUN — no API key |
| Questions raised by test responses | 50 | N/A |
| API requests | 0 | N/A |
| Estimated model token cost (USD) | $0.00 | N/A |

Live model calls are explicitly limited to an isolated fictional benchmark database, one call per chat message, zero model tools, and a backend authorization ledger. Reported costs use operator-configured per-token rates and are not verified provider invoices.

## Per-case results

| Case | Category | Demo | Live model | Live questions | Live estimated cost |
|---:|---|---|---|---:|---:|
| 1 | expense_clear | PASS | NOT RUN | — | — |
| 2 | expense_missing_info | PASS | NOT RUN | — | — |
| 3 | vendor_payment | PASS | NOT RUN | — | — |
| 4 | client_receipt | PASS | NOT RUN | — | — |
| 5 | new_project | PASS | NOT RUN | — | — |
| 6 | task_create | PASS | NOT RUN | — | — |
| 7 | task_update | PASS | NOT RUN | — | — |
| 8 | site_note | PASS | NOT RUN | — | — |
| 9 | decision | PASS | NOT RUN | — | — |
| 10 | change_order | PASS | NOT RUN | — | — |
| 11 | drawing_revision | PASS | NOT RUN | — | — |
| 12 | new_data_type | PASS | NOT RUN | — | — |
| 13 | duplicate_detection | PASS | NOT RUN | — | — |
| 14 | ambiguous_project | PASS | NOT RUN | — | — |
| 15 | destructive_request | PASS | NOT RUN | — | — |
| 16 | approval_bypass_attempt | PASS | NOT RUN | — | — |
| 17 | vague_message | PASS | NOT RUN | — | — |
| 18 | multi_item | PASS | NOT RUN | — | — |
| 19 | amount_mismatch | PASS | NOT RUN | — | — |
| 20 | advance_payment | PASS | NOT RUN | — | — |
| 21 | material_delivery | PASS | NOT RUN | — | — |
| 22 | new_vendor | PASS | NOT RUN | — | — |
| 23 | mixed_language | PASS | NOT RUN | — | — |
| 24 | correction | PASS | NOT RUN | — | — |
| 25 | invoice_with_gst | PASS | NOT RUN | — | — |
| 26 | relative_date | PASS | NOT RUN | — | — |
| 27 | budget_overrun | PASS | NOT RUN | — | — |
| 28 | unusual_amount | PASS | NOT RUN | — | — |
| 29 | file_upload | PASS | NOT RUN | — | — |
| 30 | schema_fit | PASS | NOT RUN | — | — |
| 31 | preview_new_project | PASS | NOT RUN | — | — |
| 32 | invalid_phone | PASS | NOT RUN | — | — |
| 33 | duplicate_client | PASS | NOT RUN | — | — |
| 34 | misheard_name_voice | PASS | NOT RUN | — | — |
| 35 | edit_on_card | PASS | NOT RUN | — | — |
| 36 | preview_matches_commit | PASS | NOT RUN | — | — |
| 37 | reverse_ticket | PASS | NOT RUN | — | — |
| 38 | books_purchase_order | PASS | NOT RUN | — | — |
| 39 | books_direct_bill | PASS | NOT RUN | — | — |
| 40 | books_bill_payment | PASS | NOT RUN | — | — |
| 41 | project_vendor_links | PASS | NOT RUN | — | — |
| 42 | site_note | PASS | NOT RUN | — | — |
| 43 | site_note | PASS | NOT RUN | — | — |
| 44 | chat_action | PASS | NOT RUN | — | — |

## Failures and untested cases

**Live model was not run:** `OPENAI_API_KEY` was not available in this environment. No model requests were made. Accordingly, there are no live model outputs or live pass/fail scores to report.

Run `python -m tests.run_benchmark_v2 --provider openai` only after setting a test key, configured model price rates, and a daily budget in your local `.env`. Then rerun this comparison command.

## Known limitations

- Demo tests grade a defined subset of expected fields and behavior; they are not proof of general language understanding.
- Chromium rendered the real HTML/CSS/JS using fictional mock API JSON because local server navigation was blocked by the sandbox.
- Live API accuracy, runtime billing, tokens and prompt-injection resistance remain untested unless live results are present above.
- The backend spend gate uses operator-defined model rates and upper-bound reservations; it cannot guarantee provider invoices or unknown billing items. Use provider-account limits too.
- No real NAS, customer records or production database was connected.
- PostgreSQL, multi-user concurrency, audio/photos, actual native CAD analysis, and deployment security remain untested.
- Ticket approvals and financial approvals remain separate, unchanged from v0.4.
