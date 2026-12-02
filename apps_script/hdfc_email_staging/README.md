# HDFC email staging (Stage 2)

This folder contains the **manual, staging-only** Apps Script for the HDFC email migration.

## What it does

- Reads messages from `alerts@hdfcbank.bank.in` using the Gmail Advanced Service.
- Considers email alerts received after 30 November 2026; the parser independently enforces the **transaction-date cutoff of 1 December 2026 inclusive**.
- Supports only the four approved formats: UPI debit, UPI credit, debit-card debit, and ATM withdrawal.
- Writes normalized records to the existing workbook tab `HDFC_EMAIL_STAGING`.
- Uses Gmail message ID to skip a message already staged on a previous run.
- Uses Gmail `internalDate` converted to Asia/Kolkata as the time fallback for UPI messages with no body time. Explicit card/ATM body time takes precedence.
- Keeps the transaction reference in the staging-only `_reference_id` column for later cross-source matching. VPA and raw email body are never written.
- Marks new rows `PENDING`; it does not send them to the updater.

## Explicit non-actions

This code does **not**:
- modify Gmail messages (no read/unread, labels, archive, delete, or send);
- write to monthly transaction tabs;
- call GitHub or any webhook;
- change `TranscationsUpdater.py`, BOB SMS parsing, the existing notification Apps Script, or the live SMS workflow;
- create a time-driven trigger.

Run it manually only. No automatic ingestion or production cutover is enabled by this PR.

## Setup in the standalone Apps Script project

1. Open the separate Apps Script project **TRANSACTIONS TRACKER - HDFC EMAIL INGESTION**.
2. Confirm the Gmail Advanced Service (Gmail API v1) is enabled.
3. Replace the project's `Code.gs` with `Code.gs` from this folder.
4. In **Project Settings → Show "appsscript.json" manifest file**, replace the manifest with `appsscript.json` from this folder. The scopes are Gmail read-only plus spreadsheet access; no Gmail modify/send scope is requested.
5. Under **Project Settings → Script Properties**, add:
   - Property: `HDFC_STAGING_SPREADSHEET_ID`
   - Value: `1Gm3vbcktFlKPmHlNRePIVkvREQUJeXLaznjuX4c7iz8`
6. Save. First run `testHdfcEmailParser` manually. This parser-only smoke test does not access Gmail or Sheets; it checks all four templates, the cutoff, unsupported messages, and VPA exclusion.
7. Then run `stageHdfcEmails` manually. Approve the requested Gmail read-only and spreadsheet permissions.
8. Inspect `HDFC_EMAIL_STAGING` in the existing workbook. The first run creates the tab and header row. Later runs append only new Gmail message IDs.

## Staging columns

| Column | Purpose |
|---|---|
| `gmail_message_id` | Idempotency key; internal only |
| `bank`, `transaction_type`, `direction`, `amount` | Normalized transaction attributes |
| `transaction_date`, `transaction_time` | Body date and explicit/fallback time |
| `description` | Sender/merchant/ATM description |
| `account_last4`, `card_last4`, `location` | Available non-VPA details |
| `received_at_ist` | Gmail received time in India time |
| `_reference_id` | Private matching metadata; never copy to normal transaction/report columns |
| `stage_status` | Starts as `PENDING`; no downstream consumer is connected yet |
| `staged_at_ist` | Staging timestamp |

The tab is in the existing workbook, so workbook editors may be able to see it. Hiding the tab would not be a security boundary. Do not share the workbook more widely than intended.

## Safety checks before any later integration

- Confirm the four sample formats parse correctly and unsupported templates are ignored.
- Confirm dates before 2026-12-01 are ignored even if received after that date.
- Confirm 2026-12-01 is included.
- Confirm repeated manual runs do not append duplicate Gmail message IDs.
- Confirm UPI reference IDs remain only in the staging metadata column and VPA is absent.
- Compare staged December records against existing HDFC SMS rows using the separate conservative dedup helper before any monthly-sheet write.
- Do not enable a trigger or connect the staging tab to the production updater until a separate reviewed change is approved.
