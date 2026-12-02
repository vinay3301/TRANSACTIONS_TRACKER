# HDFC email-only transaction ingestion

## Source rules

- HDFC transaction rows dated **1 December 2026 onwards** come exclusively from staged Gmail email records.
- The updater does not classify, parse, merge, or append HDFC SMS/XML records.
- Existing HDFC rows dated before 1 December 2026 remain untouched as historical records.
- BOB continues to be ingested from SMS/XML exactly as before.
- Each monthly run removes all existing post-cutoff HDFC rows and rebuilds them from the validated `HDFC_EMAIL_STAGING` records for that month. This removes legacy HDFC SMS duplicates and makes repeated runs idempotent.
- Existing HDFC category/tag values are retained only when exactly one prior row matches by date, signed amount, and transaction time within 30 seconds. Ambiguous legacy rows are removed without arbitrarily transferring a tag.

## Staging and safety

- Staging tab: `HDFC_EMAIL_STAGING` in the existing transaction workbook.
- The updater requires the staging tab to exist and be non-empty, then validates its header, message IDs, transaction dates, amounts, directions, and transaction times before monthly worksheet writes. Missing or invalid times fail closed.
- Gmail message IDs, reference IDs, VPA values, and raw email content are never copied into monthly transaction columns or reports.
- The staging tab remains read-only from the updater's perspective; stage statuses are not modified.
- The Apps Script Web App stages Gmail messages before the updater proceeds. Missing secrets, HTTP errors, invalid JSON, or an unsuccessful response stop the updater before monthly transaction-sheet writes.
- No additional Apps Script timer, Gmail push/Pub/Sub, Termux schedule, or GitHub schedule is introduced.

## Tests

Tests cover email-only rebuilding, removal of duplicate legacy HDFC SMS rows, preservation of pre-cutoff HDFC history, BOB SMS isolation, idempotent repeat runs, optional missing email times, invalid staging schemas, and duplicate Gmail message IDs.
