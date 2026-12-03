# TRANSACTIONS_TRACKER

A personal transaction-tracking pipeline that combines **HDFC transaction emails** with **Bank of Baroda (BOB) SMS alerts**, updates monthly Google Sheets, and sends a compact transaction summary by email. Android Termux dispatches the GitHub Actions workflow.

> **Current source policy (effective 1 December 2026): HDFC = email only; BOB = SMS only.** The updater no longer imports HDFC SMS from the XML backup. HDFC history before the cutoff is retained.

## Contents
- [Architecture](#architecture)
- [Bank sources and cutoff](#bank-sources-and-cutoff)
- [HDFC email ingestion](#hdfc-email-ingestion)
- [Monthly sheet processing](#monthly-sheet-processing)
- [BOB SMS, counterparty mapping, and purposes](#bob-sms-counterparty-mapping-and-purposes)
- [Notifications and reports](#notifications-and-reports)
- [Setup and configuration](#setup-and-configuration)
- [Termux scheduling and manual runs](#termux-scheduling-and-manual-runs)
- [Tests and workflows](#tests-and-workflows)
- [Repository file guide](#repository-file-guide)
- [Merged pull-request history](#merged-pull-request-history)
- [Safety, privacy, and limitations](#safety-privacy-and-limitations)
- [Troubleshooting](#troubleshooting)

## Architecture

1. **Termux dispatch:** Android runs the local `transaction-dispatch.sh` script. It dispatches the GitHub Actions workflow using `workflow_dispatch`.
2. **Workflow preparation:** GitHub Actions checks out the repository, installs Python dependencies, and runs the unit tests.
3. **SMS backup download:** The workflow uses the Google service account to download the latest XML backup from the configured Google Drive folder (Drive read-only scope).
4. **HDFC Gmail staging:** At the beginning of `TranscationsUpdater.py`, the updater calls the authenticated HDFC Apps Script Web App. Apps Script reads eligible HDFC alerts and appends normalized records to `HDFC_EMAIL_STAGING`.
5. **Validation:** The updater validates the staging tab and eligible records before monthly transaction writes. Missing, empty, malformed, or unusable staging data stops the updater.
6. **Bank-specific processing:** HDFC rows dated from 1 December 2026 are rebuilt from staged email records. The XML parser imports BOB SMS only. Historical HDFC rows before the cutoff are retained.
7. **Monthly sheets:** The updater merges, deduplicates, sorts, and rewrites eligible monthly tabs while preserving the workbook's header/balance area and source-bank column.
8. **Email report:** In GitHub Actions, the updater writes `transaction_email_report.json`. The workflow posts run status and report data to the separate transaction-notifier Apps Script.
9. **Android notification:** When run directly in Termux, the updater can also display a compact Android notification.

The email notification step runs even if the updater fails, allowing the notifier to report failure. It is `continue-on-error`; notification delivery failure does not roll back a successful sheet update.

## Bank sources and cutoff

| Bank / period | Source | Behaviour |
|---|---|---|
| HDFC before 1 Dec 2026 | Existing monthly-sheet history | Preserved; not re-imported from XML |
| HDFC from 1 Dec 2026 | Gmail → `HDFC_EMAIL_STAGING` | Email-only; no HDFC SMS parsing or fallback |
| BOB | SMS Backup & Restore XML | Existing BOB SMS parser and merge behaviour |
| Cash/manual rows | Existing workbook rows | Retained through the normal monthly merge |

The HDFC cutoff uses the **transaction date in the alert**, not simply its received date. The updater processes existing monthly tabs from **JULY2026 onward** and does not create missing month tabs.

## HDFC email ingestion

### Supported templates

The Apps Script and Python parsers handle known formats first, then use a conservative field-based fallback for unfamiliar alerts from the configured HDFC sender.

Known formats:
1. UPI debit
2. UPI credit
3. Debit-card purchase (debit)
4. ATM cash withdrawal

The fallback identifies explicit debit/credit wording, amount, transaction date, and a meaningful counterparty/merchant description. ACH/NACH/mandate/EMI wording is classified as ACH. Reminder, due-date, scheduled-debit, ambiguous-direction, missing-date, and missing-description messages are rejected rather than treated as completed transactions. UMRN/reference values remain private staging metadata. Sender identity alone never causes a message to be staged. New real-world formats should still receive regression tests before being considered fully supported.

### Parsing and time rules

- Gmail is read using the Gmail Advanced Service.
- Plain-text MIME is preferred; HTML MIME is converted to readable text when plain text is unavailable.
- The transaction date is parsed from the alert and must be on or after **1 December 2026 inclusive**.
- Explicit debit-card and ATM times are retained.
- UPI alerts without a body time use Gmail `internalDate`, converted to `Asia/Kolkata`, as the time fallback.
- The updater rejects missing/invalid transaction times to avoid writing rows that cannot be safely deduplicated on later runs.
- Sender/merchant descriptions and available account/card suffixes are retained. VPA and raw email bodies are not staged.

### Staging tab

The existing transaction workbook has a tab named `HDFC_EMAIL_STAGING`. Apps Script creates the tab/header if needed and appends newly parsed messages.

| Column | Meaning |
|---|---|
| `gmail_message_id` | Gmail message ID; staging idempotency key |
| `bank`, `transaction_type`, `direction`, `amount` | Normalized transaction attributes |
| `transaction_date`, `transaction_time` | Transaction date/time (IST) |
| `description` | Sender, merchant, or ATM description |
| `account_last4`, `card_last4`, `location` | Available non-VPA details |
| `received_at_ist` | Gmail received timestamp in India time |
| `_reference_id` | Reference metadata kept in staging only |
| `stage_status` | Starts as `PENDING`; updater does not change it |
| `staged_at_ist` | Staging timestamp |

Gmail message IDs and reference IDs stay in staging/internal metadata. They are not written to normal monthly transaction columns or the email report. The updater reads staging but does not mark rows processed or delete them. Gmail message IDs prevent repeated staging of the same email.

### Authenticated Web App handoff

[`apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs`](apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs) contains the endpoint additions for the Gmail staging Apps Script project:

- `doPost(e)` accepts the `stage_hdfc_emails` action only when the shared token is valid.
- `stageHdfcEmails()` uses a script lock to prevent overlapping staging executions.
- The endpoint returns aggregate counts only (scanned, newly staged, unsupported/pre-cutoff, already staged).
- Fixed error codes are returned; email content and transaction details are not returned.

The updater calls this endpoint before connecting to monthly worksheets. Missing configuration, rejected requests, timeouts, invalid JSON, or endpoint failure stop monthly sheet writes.

## Monthly sheet processing

The updater processes existing monthly tabs named `MONTHYYYY`, beginning with `JULY2026`.

- JULY2026 transaction rows begin at row 4.
- AUGUST2026 and later transaction rows begin at row 7.
- The header/balance area above transaction rows is outside the rewrite.
- Transaction values are written to columns A:F; bank/source is written separately to column I.
- Blank separator rows are inserted between dates.
- Existing cash and non-HDFC rows are carried through the merge.
- All existing HDFC rows dated on/after 1 December 2026 are removed from the in-memory list and rebuilt from that month's validated email records. The transaction area is cleared even if the rebuild leaves no rows.
- A previous HDFC tag is retained only when the old row has the same date and signed amount and a uniquely closest time within 30 seconds. Equally close candidates do not donate a tag.
- BOB SMS rows use the existing date/sign/reference/amount/time matching rules.
- A final same-day/same-sign deduplication pass runs before sorting and writing.

Re-running with the same staging records is deterministic and does not append duplicate HDFC email rows.

## BOB SMS, counterparty mapping, and purposes

The XML importer classifies BOB/Bank of Baroda senders only. HDFC sender addresses are excluded. It extracts amount, debit/credit direction, SMS date/time, and purpose. Reminder/due-date messages and other known non-transaction alerts are ignored.

Counterparty extraction supports multiline and flattened `To`, `To|Info`, and `Info` fields. VPA and `UPI User` are fallbacks when explicit beneficiary fields are absent. BOB UPI credit and other supported bank-message purpose labels are retained.

`CONTACT_MAP` in `TranscationsUpdater.py` maps known aliases to canonical names. Lookup normalizes text, tries exact aliases, stable UPI-handle prefixes, longest alias substrings, and partial UPI-prefix matches. Unknown counterparties remain visible. Add new aliases under an existing canonical name rather than creating duplicate categories.

**Note:** Some HDFC SMS helper logic and regression fixtures remain for historical parser/contact-mapping coverage. They are not used to import HDFC SMS into the workbook; the live XML bank filter accepts BOB only.

## Notifications and reports

### Email report

For GitHub Actions, the updater creates `transaction_email_report.json` containing:
- current-month balances (HDFC, BOB, CASH, TOTAL);
- today's expense total;
- up to 10 most recent transactions across eligible monthly sheets.

The workflow sends the report and workflow status to the separate transaction-notifier Apps Script. The email is sent per workflow run; this repository has no hourly digest job. The notifier's source is maintained separately.

### Termux notification

A direct Termux run can display HDFC/BOB/cash/total balances, today's expenses, up to five latest transactions for today, and a short list of newly added transactions.

## Setup and configuration

### Required services

- Android with Termux and internet access for the existing dispatch schedule.
- SMS Backup & Restore (or compatible exporter) producing an XML backup.
- Google Drive folder containing the latest XML backup.
- Google Sheets and Drive APIs enabled for the service account.
- A service account that can read the Drive folder and edit the transaction workbook.
- An Apps Script project with Gmail Advanced Service enabled and access to the workbook.
- Deployed HDFC staging and transaction-notifier Web Apps.

### GitHub Actions secrets

Configure under **Repository → Settings → Secrets and variables → Actions**:

| Secret | Purpose |
|---|---|
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Service-account JSON for Drive download and Sheets access |
| `HDFC_STAGING_WEB_APP_URL` | HDFC Gmail staging Web App URL |
| `HDFC_STAGING_WEB_APP_TOKEN` | Shared token for the HDFC staging endpoint |
| `TRANSACTION_EMAIL_WEBHOOK_URL` | Transaction-notifier Apps Script URL |
| `TRANSACTION_EMAIL_WEBHOOK_SECRET` | Authenticates the notification request |

Never commit credentials, tokens, webhook URLs/secrets, personal financial data, or email contents.

### HDFC Apps Script properties and deployment

In the Gmail staging Apps Script project:

1. Enable Gmail Advanced Service (Gmail API v1).
2. Use [`apps_script/hdfc_email_staging/Code.gs`](apps_script/hdfc_email_staging/Code.gs) and its [manifest](apps_script/hdfc_email_staging/appsscript.json) as the base, or retain equivalent existing parser/MIME helpers.
3. Apply [`apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs`](apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs): replace `stageHdfcEmails()` with the locked version and add `doPost()`, `jsonResponse_()`, and `constantTimeEquals_()`. Keep the existing `HDFC_CONFIG`, parser, MIME, and staging helpers.
4. In **Project Settings → Script Properties**, set `HDFC_STAGING_SPREADSHEET_ID` to the existing workbook ID and `HDFC_STAGING_WEB_APP_TOKEN` to a long random secret.
5. Run `testHdfcEmailParser()`. This parser-only smoke test does not access Gmail or Sheets.
6. Deploy as a Web App executing as the script owner. Configure access so GitHub Actions can reach it; `doPost()` validates the shared token.
7. Add the deployed URL and same token as `HDFC_STAGING_WEB_APP_URL` and `HDFC_STAGING_WEB_APP_TOKEN` GitHub secrets.
8. Test the deployed endpoint and confirm `ok: true` plus aggregate counts. Never paste the token into source control, issues, or logs.

The Apps Script reads Gmail but does not mark messages read/unread, label, archive, delete, or send email.

### Transaction notifier properties

The separate `TRANSACTIONS TRACKER EMAIL NOTIFIER` Apps Script uses:

| Property | Purpose |
|---|---|
| `ALERT_EMAIL` | Destination email address |
| `WEBHOOK_SECRET` | Must match `TRANSACTION_EMAIL_WEBHOOK_SECRET` |
| `LAST_NOTIFIED_RUN_ID` | Duplicate-notification guard |

Set its timezone to `Asia/Kolkata` and deploy its Web App. Its source is not part of this repository.

### Python dependencies

GitHub Actions uses Python 3.11. Install dependencies locally:

```sh
python -m pip install -r requirements.txt
```

## Termux scheduling and manual runs

The existing Termux cron entry runs at minute 3 of every hour:

```cron
3 * * * * /data/data/com.termux/files/home/scripts/transaction-dispatch.sh >> /data/data/com.termux/files/home/logs/transaction-dispatch-cron.log 2>&1
```

The dispatch script and GitHub token are local to Termux and are not stored in this repository. Inspect the schedule and recent logs with:

```sh
crontab -l
tail -n 50 ~/logs/transaction-dispatch-cron.log
```

A run can also be started from **GitHub → Actions → Transaction Tracker Update → Run workflow**.

There is **no Gmail push/Pub/Sub trigger** and no GitHub cron schedule. The staging endpoint runs only when the existing updater runs. New email arrival does not independently start GitHub Actions. The Termux cron/device must be running and online; missed-run/offline retry is not implemented.

## Tests and workflows

Run the complete suite locally:

```sh
python -m unittest discover -s tests -v
```

Coverage includes contact mapping and SMS counterparty extraction; known HDFC email templates and generic ACH/EMI fallback; cutoff and IST time conversion; VPA/reference privacy; staging schema, IDs, amounts, directions and times; email-only monthly rebuilding and idempotency; preservation of old HDFC/BOB rows; and fail-closed staging-client behaviour.

| Workflow | Trigger | Purpose |
|---|---|---|
| **Transaction Tracker Update** | `workflow_dispatch` only | Downloads XML, stages HDFC email, updates Sheets, sends run notification |
| **Contact Mapping Tests** | Pull requests and manual dispatch | Runs Python unittest discovery |
| **HDFC Email Replacement Tests** | Pull requests and pushes to its configured feature branch | Runs Python unittest discovery |

The transaction workflow runs tests before downloading the SMS backup or running the updater. A concurrency group prevents overlapping transaction update runs.

## Repository file guide

| Path | Responsibility |
|---|---|
| `TranscationsUpdater.py` | Main updater: contact mapping, BOB SMS parsing, monthly merge/dedup, HDFC integration, balances/reports, Termux notification |
| `hdfc_email_integration.py` | Validates staging and rebuilds post-cutoff HDFC rows from email only |
| `hdfc_email_parser.py` | Standalone Python parser for known HDFC templates plus generic field-based transaction fallback; covered by tests |
| `hdfc_email_dedup.py` | Extracts labelled reference IDs into private parser metadata; no SMS matching remains |
| `hdfc_staging_client.py` | Calls the authenticated Apps Script Web App and validates aggregate results |
| `apps_script/hdfc_email_staging/Code.gs` | Base Gmail MIME extraction, parser, staging-tab creation and message-ID idempotency |
| `apps_script/hdfc_email_staging/appsscript.json` | Apps Script runtime, Gmail service, timezone and OAuth scopes |
| `apps_script/hdfc_email_staging/README.md` | Apps Script setup and deployment |
| `apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs` | Authenticated endpoint and locked staging-function patch |
| `docs/HDFC_EMAIL_REPLACEMENT.md` | HDFC email-only policy and safety behaviour |
| `tests/test_contact_mapping.py` | Counterparty extraction and contact-map regression tests |
| `tests/test_hdfc_email_parser.py` | HDFC email parser tests |
| `tests/test_hdfc_email_integration.py` | Staging validation and email-only rebuild tests |
| `tests/test_hdfc_staging_client.py` | Web App client tests |
| `.github/workflows/transaction_update.yml` | Transaction update workflow |
| `.github/workflows/contact_mapping_tests.yml` | Contact mapping/full unit-test workflow |
| `.github/workflows/hdfc-email-replacement-tests.yml` | HDFC email regression workflow |
| `requirements.txt` | Python dependencies |

## Merged pull-request history

PRs #1–#9 are merged into `main`.

| PR | Change | What it delivered |
|---|---|---|
| [#1](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/1) | Fix SMS counterparty extraction and contact mapping | Multiline/flattened `To`, `To|Info`, and `Info` parsing; VPA/UPI User fallbacks; merchant aliases; regression tests and CI. |
| [#2](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/2) | Fix HDFC incoming UPI credit sender extraction | Extracted sender handle without confusing destination account or UPI reference for the counterparty. |
| [#3](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/3) | Add initial HDFC email parser | Added isolated parsing for UPI debit/credit, debit-card debit, and ATM withdrawal; no live ingestion connection. |
| [#4](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/4) | Add private HDFC email metadata and conservative cross-source dedup | Added Gmail received-time fallback and private reference extraction/matching groundwork. Cross-source SMS matching was later superseded by PR #9. |
| [#5](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/5) | Add manual HDFC email staging tab ingestion | Added standalone Apps Script, Gmail read-only parsing, staging tab, message-ID idempotency, and setup guide. |
| [#6](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/6) | Replace HDFC SMS transactions with staged email records from Dec 2026 | Connected staged email to monthly sheets with cutoff, tag preservation, validation and tests; initially used conservative matching. |
| [#7](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/7) | Fail safely on HDFC email rows without transaction time | Prevented unusable email records from being appended when a reliable time was unavailable. |
| [#8](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/8) | Add automatic HDFC Gmail staging to updater | Connected updater to authenticated Apps Script Web App; added secrets, fail-closed HTTP handling, script locking and aggregate-only responses. Preserved Termux dispatch and notifier. |
| [#9](https://github.com/vinay3301/TRANSACTIONS_TRACKER/pull/9) | Make HDFC transaction ingestion email-only | Removed HDFC SMS import and cross-source matching. Rebuilt post-cutoff HDFC rows from staged email only, retained pre-cutoff HDFC/BOB data, and added safety/idempotency tests. |

## Safety, privacy, and limitations

- Keep service-account JSON, GitHub tokens, Apps Script tokens, webhook URLs/secrets, Gmail content, and transaction data out of source control.
- Gmail access is read-only. Messages are not marked read/unread, labelled, archived, deleted, or sent.
- Gmail message IDs, VPA values, raw email bodies, and reference IDs are not written to normal monthly transaction rows or the email report.
- The staging tab is in the existing workbook and visible to people with workbook access. Hiding it is not a security boundary.
- The updater does not change `stage_status`; records remain `PENDING` unless changed separately.
- HDFC email parsing handles known templates plus a conservative field-based fallback. Unrecognized or incomplete messages are not staged; review aggregate unsupported counts and add tests for new real-world formats.
- The staging endpoint must be available and correctly configured for every updater run. Failure stops monthly sheet writes.
- Existing monthly tabs from July 2026 onward are processed; missing month tabs are not created.
- The workflow is not event-driven by Gmail. It runs when Termux dispatches it or a user manually starts it.
- This repository is public. Avoid adding private identifiers or personal data; consider moving configuration identifiers into secrets if the sharing scope changes.

## Troubleshooting

| Symptom | Check |
|---|---|
| Staging configuration error | Confirm `HDFC_STAGING_WEB_APP_URL` and `HDFC_STAGING_WEB_APP_TOKEN` GitHub secrets and the matching Apps Script property |
| Endpoint authorization error | Confirm the deployed Web App uses the current token property and that the GitHub secret matches; never print the token |
| Missing/invalid staging data | Confirm the tab exists, has the expected 15-column header, contains eligible post-cutoff HDFC records, and has valid transaction times |
| HDFC email not imported | Check supported template, transaction date cutoff, and successful Gmail staging counts |
| Legacy HDFC SMS duplicates remain | Confirm PR #9 is on `main`, then complete a successful updater run so the month is rebuilt from staging |
| BOB row missing | Check the latest XML, sender classification as BOB/Bank of Baroda, and an existing target month tab from July 2026 onward |
| No automatic workflow run | Check Termux cron daemon, internet, local dispatch script, and GitHub token; no GitHub schedule exists |
| Sheet updated but email absent | Check notifier deployment, `ALERT_EMAIL`, `WEBHOOK_SECRET`, and the workflow notification step |

For a failed run, inspect **GitHub → Actions → Transaction Tracker Update → failed run → logs** before changing code or rerunning against the live workbook.
