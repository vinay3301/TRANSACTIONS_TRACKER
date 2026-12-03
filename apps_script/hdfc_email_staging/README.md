# HDFC email staging and Web App deployment

This folder contains the base Google Apps Script implementation for reading HDFC Gmail alerts and staging normalized transactions in the existing transaction workbook. The authenticated Web App additions are in [../../apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs](../../apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs).

The transaction updater calls this staging endpoint at the start of each run. It is not a Gmail-arrival trigger: the existing Termux-dispatched GitHub Actions workflow starts the updater, which then asks Apps Script to stage new supported emails.

## What it does

- Reads `alerts@hdfcbank.bank.in` using the Gmail Advanced Service.
- Uses Gmail message IDs to skip messages already staged.
- Supports known UPI/card/ATM templates plus a conservative field-based fallback for unfamiliar HDFC transaction alerts, including ACH/NACH/mandate/EMI debits.
- The fallback requires an amount, explicit completed-transaction wording, a transaction date, and a meaningful description. Reminder/due-date messages are rejected; uncertain formats are not staged.
- UMRN and other labelled references are retained only in the private staging metadata column.
- Enforces the transaction-date cutoff of **1 December 2026 inclusive**.
- Uses Gmail `internalDate` converted to `Asia/Kolkata` as the UPI time fallback; explicit card/ATM times take precedence.
- Writes normalized records to `HDFC_EMAIL_STAGING`.
- Stores reference IDs only in the staging metadata column; does not store VPA or raw email bodies.
- Sets new rows to `PENDING`; the updater does not change the status.

## Files

- `Code.gs`: Gmail query, MIME extraction, HTML-to-text conversion, known-template and generic field-based parser, staging-tab creation, message-ID idempotency, and parser smoke test.
- `appsscript.json`: V8 runtime, Asia/Kolkata timezone, Gmail Advanced Service, and Gmail read-only plus spreadsheet scopes.
- `../../apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs`: locked staging function and authenticated `doPost()` endpoint.

The base `Code.gs` can still run `stageHdfcEmails()` manually for controlled testing. Automated updater integration requires applying the Web App patch.

## Setup and deployment

1. Open the Apps Script project used for HDFC Gmail ingestion.
2. Enable Gmail Advanced Service (Gmail API v1).
3. Use this folder's `Code.gs` and `appsscript.json` as the base, or retain equivalent parser/MIME helpers.
4. Apply the Web App patch: replace `stageHdfcEmails()` with the locked version and add `doPost(e)`, `jsonResponse_()`, and `constantTimeEquals_()`. Keep `HDFC_CONFIG` and existing parser/staging helpers.
5. In **Project Settings → Script Properties**, set `HDFC_STAGING_SPREADSHEET_ID` to the existing workbook ID and `HDFC_STAGING_WEB_APP_TOKEN` to a long random secret.
6. Run `testHdfcEmailParser()`. It checks the four templates, cutoff, unsupported-message handling, and VPA exclusion; it does not access Gmail or Sheets.
7. Deploy as a Web App executing as the script owner. Configure access so GitHub Actions can reach it; `doPost()` validates the shared token.
8. Add the deployed URL and same token as GitHub Actions secrets `HDFC_STAGING_WEB_APP_URL` and `HDFC_STAGING_WEB_APP_TOKEN`.
9. Test the endpoint and confirm `ok: true` with aggregate counts. Never paste the token into source control, issues, or logs.

The patch uses `LockService.getScriptLock()` to prevent overlapping staging executions. The endpoint returns aggregate counts only; it does not return message bodies, descriptions, amounts, Gmail IDs, or references.

## Staging columns

| Column | Purpose |
|---|---|
| `gmail_message_id` | Idempotency key |
| `bank`, `transaction_type`, `direction`, `amount` | Normalized transaction attributes |
| `transaction_date`, `transaction_time` | Transaction date and time |
| `description` | Sender/merchant/ATM description |
| `account_last4`, `card_last4`, `location` | Available non-VPA details |
| `received_at_ist` | Gmail received timestamp in India time |
| `_reference_id` | Staging-only reference metadata |
| `stage_status` | Starts as `PENDING`; not changed by updater |
| `staged_at_ist` | Staging timestamp |

The updater requires the staging tab and validates its header, unique IDs, dates, amounts, directions, and transaction times before monthly writes. Missing, empty, malformed, or ineligible staging data fails closed. The updater does not delete staging rows or mark them processed.

## Gmail privacy and safety

- Gmail is read-only: no read/unread changes, labels, archive, delete, or send.
- VPA and raw email bodies are not written to staging.
- Gmail message IDs and reference IDs remain in staging/internal metadata, not normal monthly rows or reports.
- The staging tab is in the existing workbook; anyone with workbook access may see it. Hiding it is not a security boundary.
- No time-driven Apps Script trigger, Gmail push/Pub/Sub trigger, or independent hourly digest is created. The existing transaction workflow is dispatched by Termux or manually from GitHub Actions.
- Unsupported HDFC transaction formats are ignored until real samples and tests are added.
