# Rules for chat's financial record lookups

These rules apply before a financial type is added to the chat lookup catalog.
The reader is read-only. It uses server-owned queries and returns bounded data;
the model does not write SQL or decide who can see a row or field.

The finance types below are available only to the roles in `MONEY_READ_ROLES`.
Those roles currently have access to all projects; if that changes, project
visibility must still be applied before rows are counted, sorted, grouped, or
sent to a model. A company filter must be applied before those operations too.
No access rule currently limits a finance role to particular companies. If one
is added, the reader must enforce it before exposing these types.

| Type | Rows and allowed fields |
| --- | --- |
| Account | Accounts for allowed companies: company, code, name and kind. The account page read adds the breadcrumb, purposes, what the account is used for, sub-account count and last change; balances only for roles in `AMOUNT_ROLES`. |
| Watched accounts | The asking person's own watchlist: code, name, active flag and (for amount roles) balance. |
| Journal | Journals for allowed companies: company, status and source event. |
| Supplier bill | Posted, unreversed bills visible through the Books reader: company, supplier, bill identifiers and dates, and outstanding amount. Bills involving hidden projects must be excluded. |
| Supplier payment | Posted, unreversed payments for visible bills: company, masked reference, date and amount. |
| Sales invoice | Posted, unreversed invoices for visible projects: company, invoice number, dates and total. |
| Bank statement line | Lines for allowed companies: company, bank name, masked bank identifier, date and amount. Statement references and full account identifiers are not exposed. |
| Client and supplier | Only contacts visible under `party_access.py`; expose name and trade, never tax identifiers. |

Free-form payment references are treated as identifiers: only the last four
letters or digits are returned. Bank identifiers expose at most their last four
digits. Financial amounts originate as integer paise and are formatted only for
the answer. The existing field-permission and payroll-field checks still apply.
The query refuses a lookup exceeding the base-row limit; list answers have their
own smaller display limit. A missing or inaccessible record must have the same
answer. Chat history must recheck the reader's present access before rendering
previous results.

Any new type needs tests with fictional data for permitted rows, forbidden rows,
counts and sums, field restrictions, empty results, masking where applicable,
and access changes when a conversation is reopened.
