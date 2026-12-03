# HDFC email-only transaction ingestion

## Source rules

- HDFC transaction rows dated **1 December 2026 onwards** come exclusively from staged Gmail email records.
- The updater does not classify, parse, merge, or append HDFC SMS/XML records.
- Existing HDFC rows dated before 1 December 2026 remain untouched as historical records.
- BOB continues to be ingested from SMS/XML exactly as before.
- Each eligible monthly run removes all existing post-cutoff HDFC rows and rebuilds that month's HDFC rows from validated staging records. The transaction area is cleared even when removing legacy HDFC rows leaves no rows to write.
- Existing HDFC category/tag values are retained only when a prior row has the same date and signed amount and a uniquely closest transaction time within 30 seconds. Equally close candidates do not transfer a tag.

## Staging and safety

- Staging tab: `HDFC_EMAIL_STAGING` in the existing transaction workbook.
- The updater requires the tab to exist and contain eligible post-cutoff HDFC email records. It validates the expected 15-column header, unique Gmail message IDs, transaction dates, amounts, directions, and valid transaction times before monthly worksheet writes.
- A missing tab, empty/header-only staging tab, no eligible post-cutoff records, duplicate message IDs, or invalid/missing transaction times causes a fail-closed error before monthly transaction writes.
- Gmail message IDs and reference IDs remain in staging/internal metadata; VPA values and raw email bodies are not copied into monthly transaction columns or reports.
- The staging tab is read-only from the updater's perspective; stage statuses are not modified.
- The Apps Script Web App stages Gmail messages before the updater proceeds. Missing secrets, HTTP errors, invalid JSON, or an unsuccessful response stop the updater before monthly writes.
- The Apps Script staging function uses a script lock and returns aggregate counts only.
- No additional Apps Script timer, Gmail push/Pub/Sub, Termux schedule, or GitHub schedule is introduced.

## Parsing policy

The Apps Script and Python parsers handle known templates first, then apply a conservative field-based fallback to unfamiliar messages from the configured HDFC sender. The fallback requires an explicit amount, completed debit/credit wording, transaction date, and meaningful description. It recognizes ACH/NACH/mandate/EMI terms as ACH and retains a labelled UMRN only in private staging metadata. Due-date/reminder/scheduled-debit messages and ambiguous or incomplete messages are not staged. Sender identity alone is not sufficient to create a transaction.

## Tests

Tests cover email-only rebuilding, duplicate legacy HDFC SMS removal, clearing when a rebuild has no remaining rows, pre-cutoff HDFC preservation, BOB SMS isolation, idempotent repeat runs, staging schema validation, missing/empty/ineligible staging, invalid transaction times, and duplicate Gmail message IDs.
