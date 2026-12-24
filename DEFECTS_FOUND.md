# Defects found in StudioOS v0.35.0

Checked with made-up data only. "Fixed" means fixed on this branch with a test; it reaches StudioOS only after Vijay approves it and a release is made.

## A. Wrong or risky behaviour
| No. | What is wrong | Status |
|---|---|---|
| A1 | **Chat misreads amounts in words.** "Received 1 lakh from Fictional Client 02" is read as ₹2, "Paid 1 lakh for cement" as ₹1, "Received 50k from..." as ₹2. Approval still stands between this and the books, but the card is wrong. | Fixed |
| A2 | Chat takes a cheque number as the amount ("... by cheque 445566" becomes ₹4,45,566). | Fixed |
| A3 | Chat ignores a date written in words ("on 5 December") and dates the entry today; the date ends up in the item name. | Fixed |
| A4 | "Load stage tasks" makes a request that can never be approved: the built-in templates need a reviewer, but none is filled in. | Fixed |
| A5 | "Which bills are due this week?" in chat answers with tasks, and counts tasks a year overdue as "due in the next 7 days". | Fixed |
| A6 | A site report, a leave request or a milestone can be dated in the year 0001. | Fixed |
| A7 | A project can be saved with a stage that does not exist. | Fixed |
| A8 | A task template can be saved with a priority, stage or task type that does not exist; deleting a template that does not exist makes a request that can never be approved. | Fixed |
| A9 | A client or supplier can be saved with an email that is not an email and a state code that does not exist. | Fixed |
| A10 | BOQ accepts impossible quantities and rates. | Fixed |

## B. "Internal server error" instead of a plain message
| No. | What is wrong | Status |
|---|---|---|
| B1 | Hidden (NUL) characters in pasted text crash many forms and the chat on PostgreSQL, the live kind of database. | Fixed |
| B2 | Record numbers that are too large crash about 95 save addresses. | Fixed |
| B3 | Two saves at the same moment crash approval limits, AI settings, quiet hours, the calendar link and the dashboard builder switch. | Fixed |
| B4 | Bank dashboard crashes for a bank that does not exist. | Fixed |
| B5 | Bulk expenses crashes when a row's project is not a number. | Fixed |
| B6 | Importing a table crashes when no kind of record is chosen. | Fixed |

## C. Built, but not usable from the screens
| No. | What is wrong | Status |
|---|---|---|
| C1 | The "Set up company" button in chat does nothing. | Fixed |
| C2 | Phone alerts cannot be switched on: the server file never passes the key to the app. | Fixed |
| C3 | The new chat (V2) and its options cannot be switched on, for the same reason. | Fixed: can now be switched on in the server file. Still off until Vijay decides. Approving from chat is left out on purpose. |
| C4 | Tags can be made but not put on entries. | Fixed |
| C5 | No place to write the note a budget overrun asks for. | Fixed |
| C6 | No form to set a stage or task budget, or to retire a budget. | Fixed |
| C7 | Linked tasks cannot be unlinked. | Fixed |
| C8 | No screen to add or delete stage task templates. | Fixed |
| C9 | No screen to change many accounts at once. | Fixed |
| C10 | No upload for opening balances from a CSV file. | Fixed |
| C11 | One bank line cannot be matched to several entries, or several to one. | Fixed |
| C12 | No screen for the report of TDS that clients deducted. | Fixed |
| C13 | A scheduled summary cannot be created. | Fixed |
| C14 | Formulas, document templates, views and workflows for custom records ask for raw code (JSON). So did making a new record type, and linking two records asked for a number. | Fixed |

## D. Small
| No. | What is wrong | Status |
|---|---|---|
| D1 | The text box on Automatic checks has no label for screen readers. | Fixed |
| D2 | Backup-keeping and time-zone settings are shown as server settings, but the server file does not pass them on. | Fixed |
| D3 | Unused leftover code in the screens. | Partly: six unused pieces removed. Those that existing tests still check were left alone. |
| D4 | Two rarely used Admin editors still show raw code: editing a proposed data design, and editing a change request too complex for the ordinary form. Rejecting it and making a new request with the ordinary form avoids both. | Open |
