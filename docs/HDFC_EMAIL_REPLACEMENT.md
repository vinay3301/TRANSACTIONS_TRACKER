# HDFC email replacement integration

## Effective date and source rules

- HDFC email staging is the transaction source from **1 December 2026 inclusive**.
- HDFC SMS transactions dated before 1 December 2026 remain historical records.
- BOB continues to be ingested from SMS without changes.
- For a staged HDFC email that uniquely matches an existing HDFC SMS row in the same monthly worksheet, the updater replaces that row's transaction details with the email-derived details.
- Existing category/tag values (column F) are retained on replacement.
- A staged email with no safe SMS match is added as an HDFC transaction only when it has a usable time, so the monthly row can be safely matched on later runs. If it has no time, the updater fails closed for that worksheet and retains the SMS fallback.
- A December-or-later HDFC SMS XML item is suppressed only when exactly one staged email safely represents it. If its email has not yet been staged, the SMS is retained as a temporary fallback so an incomplete staging run cannot silently lose a transaction.

## Safety and matching

- Staging tab: `HDFC_EMAIL_STAGING` in the existing transaction workbook.
- The updater reads the staging tab once and validates its header and each eligible HDFC row before writing monthly sheets.
- Matching requires bank, transaction date, direction/sign, amount, compatible account/card suffixes, compatible descriptions (or a known generic HDFC credit description), and a unique time match within 30 seconds. An equal private reference ID is stronger evidence.
- Category-mapped purpose text is normalized before matching, so e.g. a purpose with a trailing `FOR CAB` or `FOR FOOD/DRINKS` can match its email counterparty.
- Ambiguous candidates fail closed for that monthly worksheet rather than choosing one arbitrarily.
- Repeated runs are idempotent: already-replaced rows match the same staged email record and are replaced in place rather than appended again.
- Tags are preserved. Gmail message IDs, reference IDs, VPA, and raw email content are never copied into monthly transaction columns or reports.
- The staging tab is read-only from the updater's perspective; stage statuses are not modified.
- No new Gmail trigger, Apps Script webhook, GitHub scheduler, or live SMS cutoff is configured by this integration change.

## Current implementation boundary

The integration reads the existing workbook using the updater's current service-account credentials. The Apps Script project remains a separate manual Gmail-to-staging step. It must continue to stage new email alerts into `HDFC_EMAIL_STAGING` before the updater runs.

Only the existing updater's normal monthly worksheet write path is used. The existing report-notification Apps Script, workflow notification step, Termux schedule, BOB parsing, and historical pre-cutoff HDFC rows are not changed.

## Tests

- Synthetic fixtures mirror all 13 December 1–2 reconciliation cases supplied during development, including the 15-second maximum observed time difference.
- Tests cover replacement (not append), retained tags, repeat-run idempotency, unmatched email insertion, cutoff handling, BOB isolation, invalid staging headers, and ambiguous-match fail-closed behavior.
- The staging fixtures are synthetic and do not include real Gmail message IDs, reference numbers, VPAs, or transaction descriptions from the user's account.

## Operational caution

This PR does not enable an automatic Gmail ingestion trigger or perform a live cutover. Keep the existing workflow unchanged until the PR's checks and review are complete and the user explicitly authorizes deployment. The staging tab is in the same workbook; hiding it is not a security boundary.


## Automatic Gmail staging from the existing updater

The existing Termux schedule continues to dispatch the normal GitHub Actions workflow. At the start of `TranscationsUpdater.py`, before it opens or changes transaction worksheets, the updater calls the dedicated HDFC Gmail-staging Apps Script Web App.

- GitHub Actions supplies `HDFC_STAGING_WEB_APP_URL` and `HDFC_STAGING_WEB_APP_TOKEN` from repository Actions secrets.
- The Apps Script endpoint authenticates the request, acquires a script lock, runs the existing read-only Gmail staging routine, and returns aggregate counts only.
- The updater proceeds to read `HDFC_EMAIL_STAGING` only after it receives a valid successful JSON response.
- Missing secrets, HTTP errors, invalid JSON, or an `ok: false` response stop the updater before monthly transaction-sheet writes. The existing always-run workflow notification step still reports the failure.
- The Gmail staging routine remains idempotent by Gmail message ID. The updater's existing replacement and repeat-run logic is unchanged.
- No Apps Script timer, Gmail push/Pub/Sub, additional Termux job, or separate GitHub schedule is introduced.

### Deployment requirements

Configure both repository Actions secrets before running the updated workflow. In the separate Gmail-ingestion Apps Script project, configure Script Property `HDFC_STAGING_WEB_APP_TOKEN` with the same random secret, deploy the Web App to execute as the account that has Gmail and spreadsheet access, and allow Web App requests to reach the endpoint. Do not put the token in source code, workflow YAML, logs, or the staging sheet.

The Apps Script endpoint code is supplied separately for manual installation and deployment. Until both the Web App and GitHub secrets are configured, do not merge or run this integration against the live workbook.


### Apps Script patch

The companion patch is in `apps-script/HDFC_EMAIL_STAGING_WEB_APP_PATCH.gs`. Apply it to the existing Gmail-ingestion Apps Script project by replacing only `stageHdfcEmails()` and adding the endpoint/helper functions. All existing MIME extraction, parsing, date cutoff, and staging schema helpers remain unchanged.

The staging function uses a script lock to serialize manual and Web App executions, returns aggregate counts, and releases the lock in a `finally` block. The Web App validates the JSON action and shared token, and returns only aggregate counts or a fixed error code. It does not expose exception details.

Before deployment, add Script Property `HDFC_STAGING_WEB_APP_TOKEN`. Deploy as a Web App executing as the script owner. The GitHub Actions URL and token secrets must match the deployment and Script Property. The Web App deployment and first live workflow test are manual steps; this PR does not perform them.
