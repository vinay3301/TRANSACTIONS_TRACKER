/**
 * HDFC EMAIL STAGING WEB APP PATCH
 *
 * Apply this patch to the existing Gmail-ingestion Apps Script project:
 * 1. Replace the existing stageHdfcEmails() function with the version below.
 * 2. Add doPost(), jsonResponse_(), and constantTimeEquals_() below it.
 * 3. Leave all existing parsing/MIME/helper functions unchanged.
 *
 * Required Script Property:
 * HDFC_STAGING_WEB_APP_TOKEN = a long, randomly generated secret.
 */

function stageHdfcEmails() {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);

  try {
    const spreadsheetId = PropertiesService
      .getScriptProperties()
      .getProperty(HDFC_CONFIG.spreadsheetProperty);

    if (!spreadsheetId) {
      throw new Error("Missing staging spreadsheet configuration.");
    }

    const spreadsheet = SpreadsheetApp.openById(spreadsheetId);
    const sheet = getOrCreateStagingSheet_(spreadsheet);
    const existingIds = getExistingMessageIds_(sheet);
    const rows = [];

    let pageToken;
    let scanned = 0;
    let parsed = 0;
    let ignored = 0;
    let alreadyStaged = 0;

    do {
      const options = {
        q: HDFC_CONFIG.query,
        maxResults: 100
      };

      if (pageToken) options.pageToken = pageToken;

      const page = Gmail.Users.Messages.list("me", options);
      const messages = page.messages || [];

      for (const item of messages) {
        scanned++;

        if (existingIds.has(item.id)) {
          alreadyStaged++;
          continue;
        }

        const message = Gmail.Users.Messages.get(
          "me",
          item.id,
          { format: "full" }
        );

        const receivedAtMs = Number(message.internalDate || 0);
        const receivedAt = receivedAtMs ? new Date(receivedAtMs) : null;
        const body = extractMessageText_(message.payload);

        if (!body) {
          ignored++;
          continue;
        }

        const record = parseHdfcAlert_(item.id, body, receivedAt);

        if (!record) {
          ignored++;
          continue;
        }

        rows.push([
          record.gmail_message_id,
          "HDFC",
          record.transaction_type,
          record.direction,
          record.amount,
          record.date,
          record.time || "",
          record.description,
          record.account_last4 || "",
          record.card_last4 || "",
          record.location || "",
          receivedAt
            ? Utilities.formatDate(
                receivedAt,
                HDFC_CONFIG.timezone,
                "yyyy-MM-dd HH:mm:ss"
              )
            : "",
          record.reference_id || "",
          "PENDING",
          Utilities.formatDate(
            new Date(),
            HDFC_CONFIG.timezone,
            "yyyy-MM-dd HH:mm:ss"
          )
        ]);

        // Prevent duplicate rows if a Gmail result repeats within this scan.
        existingIds.add(item.id);
        parsed++;
      }

      pageToken = page.nextPageToken;
    } while (pageToken);

    if (rows.length > 0) {
      const startRow = sheet.getLastRow() + 1;

      sheet.getRange(
        startRow,
        1,
        rows.length,
        HDFC_CONFIG.headers.length
      ).setValues(rows);

      sheet.getRange(startRow, 5, rows.length, 1)
        .setNumberFormat("0.00");
    }

    const summary = {
      scanned: scanned,
      newly_staged: parsed,
      unsupported_or_pre_cutoff: ignored,
      already_staged_skipped: alreadyStaged
    };

    // Aggregate counts only. Never log email or transaction contents.
    console.log(JSON.stringify(summary));
    return summary;

  } finally {
    lock.releaseLock();
  }
}


/**
 * Authenticated GitHub Actions entry point.
 * Deploy as a Web App executing as the script owner.
 */
function doPost(e) {
  try {
    const configuredToken = PropertiesService
      .getScriptProperties()
      .getProperty("HDFC_STAGING_WEB_APP_TOKEN");

    if (!configuredToken) {
      return jsonResponse_({ ok: false, error: "endpoint_not_configured" });
    }

    let requestBody;
    try {
      requestBody = JSON.parse(
        e && e.postData && e.postData.contents
          ? e.postData.contents
          : "{}"
      );
    } catch (_) {
      return jsonResponse_({ ok: false, error: "invalid_request" });
    }

    if (
      !requestBody ||
      requestBody.action !== "stage_hdfc_emails" ||
      !constantTimeEquals_(String(requestBody.token || ""), configuredToken)
    ) {
      return jsonResponse_({ ok: false, error: "unauthorized" });
    }

    const counts = stageHdfcEmails();
    return jsonResponse_({
      ok: true,
      scanned: counts.scanned,
      newly_staged: counts.newly_staged,
      unsupported_or_pre_cutoff: counts.unsupported_or_pre_cutoff,
      already_staged_skipped: counts.already_staged_skipped
    });

  } catch (error) {
    // Do not return or log exception details; they may contain private data.
    console.error("HDFC staging endpoint failed.");
    return jsonResponse_({ ok: false, error: "staging_failed" });
  }
}


function jsonResponse_(value) {
  return ContentService
    .createTextOutput(JSON.stringify(value))
    .setMimeType(ContentService.MimeType.JSON);
}


/** Compare secrets without an early character mismatch return. */
function constantTimeEquals_(provided, expected) {
  if (provided.length !== expected.length) return false;

  let difference = 0;
  for (let i = 0; i < provided.length; i++) {
    difference |= provided.charCodeAt(i) ^ expected.charCodeAt(i);
  }
  return difference === 0;
}
