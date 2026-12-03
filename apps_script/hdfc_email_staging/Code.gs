/**
 * HDFC EMAIL -> STAGING TAB
 *
 * Manual, read-only Gmail ingestion. This script:
 * - reads HDFC alerts from Gmail (never modifies Gmail messages);
 * - parses only the four approved transaction formats;
 * - stages normalized records in HDFC_EMAIL_STAGING;
 * - deduplicates repeat runs by Gmail message ID.
 *
 * It does NOT update monthly transaction tabs or call GitHub.
 */

const HDFC_CONFIG = Object.freeze({
  sender: "alerts@hdfcbank.bank.in",
  query: "from:alerts@hdfcbank.bank.in after:2026/11/29",
  spreadsheetProperty: "HDFC_STAGING_SPREADSHEET_ID",
  sheetName: "HDFC_EMAIL_STAGING",
  timezone: "Asia/Kolkata",
  cutoff: "2026-12-01",
  headers: [
    "gmail_message_id",
    "bank",
    "transaction_type",
    "direction",
    "amount",
    "transaction_date",
    "transaction_time",
    "description",
    "account_last4",
    "card_last4",
    "location",
    "received_at_ist",
    "_reference_id",
    "stage_status",
    "staged_at_ist"
  ]
});

/**
 * Run manually from the Apps Script editor.
 * Safe to run repeatedly: already-staged Gmail message IDs are skipped.
 */
function stageHdfcEmails() {
  const spreadsheetId = PropertiesService.getScriptProperties()
    .getProperty(HDFC_CONFIG.spreadsheetProperty);
  if (!spreadsheetId) {
    throw new Error("Set Script Property HDFC_STAGING_SPREADSHEET_ID first.");
  }

  const spreadsheet = SpreadsheetApp.openById(spreadsheetId);
  const sheet = getOrCreateStagingSheet_(spreadsheet);
  const existingIds = getExistingMessageIds_(sheet);
  const rows = [];
  let pageToken;
  let scanned = 0;
  let parsed = 0;
  let ignored = 0;

  do {
    const options = { q: HDFC_CONFIG.query, maxResults: 100 };
    if (pageToken) options.pageToken = pageToken;
    const page = Gmail.Users.Messages.list("me", options);
    const messages = page.messages || [];

    for (const item of messages) {
      scanned++;
      if (existingIds.has(item.id)) continue;

      const message = Gmail.Users.Messages.get("me", item.id, { format: "full" });
      const receivedAtMs = Number(message.internalDate || 0);
      const receivedAt = receivedAtMs
        ? new Date(receivedAtMs)
        : null;
      const body = extractMessageText_(message.payload);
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
        receivedAt ? Utilities.formatDate(receivedAt, HDFC_CONFIG.timezone, "yyyy-MM-dd HH:mm:ss") : "",
        record.reference_id || "",
        "PENDING",
        Utilities.formatDate(new Date(), HDFC_CONFIG.timezone, "yyyy-MM-dd HH:mm:ss")
      ]);
      existingIds.add(item.id);
      parsed++;
    }

    pageToken = page.nextPageToken;
  } while (pageToken);

  if (rows.length) {
    const startRow = sheet.getLastRow() + 1;
    sheet.getRange(startRow, 1, rows.length, HDFC_CONFIG.headers.length).setValues(rows);
    sheet.getRange(startRow, 5, rows.length, 1).setNumberFormat("0.00");
  }

  // Counts only; never log transaction descriptions, amounts, IDs or email bodies.
  console.log(JSON.stringify({
    scanned: scanned,
    newly_staged: parsed,
    unsupported_or_pre_cutoff: ignored,
    already_staged_skipped: scanned - parsed - ignored
  }));
}

function getOrCreateStagingSheet_(spreadsheet) {
  let sheet = spreadsheet.getSheetByName(HDFC_CONFIG.sheetName);
  if (!sheet) {
    sheet = spreadsheet.insertSheet(HDFC_CONFIG.sheetName);
    sheet.getRange(1, 1, 1, HDFC_CONFIG.headers.length)
      .setValues([HDFC_CONFIG.headers]);
    sheet.setFrozenRows(1);
    sheet.getRange(1, 1, 1, HDFC_CONFIG.headers.length).setFontWeight("bold");
    return sheet;
  }

  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, HDFC_CONFIG.headers.length)
      .setValues([HDFC_CONFIG.headers]);
    sheet.setFrozenRows(1);
    sheet.getRange(1, 1, 1, HDFC_CONFIG.headers.length).setFontWeight("bold");
    return sheet;
  }

  const current = sheet.getRange(1, 1, 1, HDFC_CONFIG.headers.length)
    .getDisplayValues()[0];
  if (current.join("|") !== HDFC_CONFIG.headers.join("|")) {
    throw new Error(
      "HDFC_EMAIL_STAGING exists but its header row does not match the expected schema. " +
      "No rows were written; inspect the tab before changing it."
    );
  }
  return sheet;
}

function getExistingMessageIds_(sheet) {
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return new Set();
  const values = sheet.getRange(2, 1, lastRow - 1, 1).getDisplayValues();
  return new Set(values.map(row => row[0]).filter(Boolean));
}

function extractMessageText_(payload) {
  const parts = [];
  collectMimeParts_(payload, parts);
  const plain = parts.find(part => part.mimeType === "text/plain" && part.data);
  const html = parts.find(part => part.mimeType === "text/html" && part.data);
  if (plain) return decodeBody_(plain.data);
  if (html) return htmlToReadableText_(decodeBody_(html.data));
  return "";
}

function collectMimeParts_(part, output) {
  if (!part) return;
  if (part.body && part.body.data) {
    output.push({ mimeType: String(part.mimeType || "").toLowerCase(), data: part.body.data });
  }
  (part.parts || []).forEach(child => collectMimeParts_(child, output));
}

function decodeBody_(base64UrlData) {
  const bytes = Utilities.base64DecodeWebSafe(base64UrlData);
  return Utilities.newBlob(bytes).getDataAsString("UTF-8");
}

function htmlToReadableText_(html) {
  return String(html)
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<head[\s\S]*?<\/head>/gi, " ")
    .replace(/<br\s*\/?\s*>/gi, "\n")
    .replace(/<\/(p|div|tr|td|table|h[1-6])>/gi, "\n")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;|&#160;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/[ \t]+/g, " ")
    .replace(/\n[ \t]*/g, "\n")
    .replace(/\n{2,}/g, "\n")
    .trim();
}

function parseHdfcAlert_(messageId, body, receivedAt) {
  if (!messageId || !body) return null;
  const text = String(body).replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
  // Same exclusions as the original HDFC SMS transaction detector.
  const nonTransactionTerms = [
    "is due on",
    "will be debited",
    "keep your account funded",
    "emi alert",
    "reminder",
    "avoid charges",
    "re-presentation"
  ];
  const lowerText = text.toLowerCase();
  if (nonTransactionTerms.some(term => lowerText.includes(term))) return null;

  const amountMatch = text.match(/(?:\bRs\.?|\bINR|₹)\s*([\d,]+(?:\.\d{1,2})?)/i);
  if (!amountMatch) return null;
  const amount = Number(amountMatch[1].replace(/,/g, ""));
  if (!Number.isFinite(amount)) return null;
  const referenceMatch = text.match(
    /\b(?:UPI\s+(?:transaction\s+)?reference\s*(?:no\.?|number)?|UPI\s+RRN|RRN|transaction\s+reference\s*(?:no\.?|number)?|UMRN)\s*[:#.-]?\s*([A-Z0-9]{8,})/i
  );
  const referenceId = referenceMatch ? referenceMatch[1] : "";

  let match = text.match(
    /Rs\.?\s*[\d,]+(?:\.\d{1,2})?\s+is debited from your account ending\s+(?:in\s+)?(\d{4})\s+towards VPA\s+[^()]*?\(([^()]*)\)\s+on\s+(\d{2}-\d{2}-\d{2,4})/i
  );
  if (match) {
    const date = parseHdfcDate_(match[3]);
    if (!date || date < HDFC_CONFIG.cutoff || !match[2].trim()) return null;
    return makeHdfcRecord_(messageId, "UPI", "DEBIT", amount, date, match[2], {
      account_last4: match[1], reference_id: referenceId, receivedAt: receivedAt
    });
  }

  if (/has been successfully credited to your HDFC Bank account/i.test(text)) {
    const account = text.match(/account ending in\s+(\d{4})/i);
    const dateMatch = text.match(/\bDate\s*:\s*(\d{2}-\d{2}-\d{2,4})/i);
    const sender = text.match(/\bSender\s*:\s*(.*?)\s*\(\s*VPA\s*:/i);
    const date = dateMatch ? parseHdfcDate_(dateMatch[1]) : null;
    if (!date || date < HDFC_CONFIG.cutoff || !account) return null;
    return makeHdfcRecord_(messageId, "UPI", "CREDIT", amount, date,
      sender && sender[1].trim() ? sender[1] : "UPI CREDIT", {
        account_last4: account[1], reference_id: referenceId, receivedAt: receivedAt
      });
  }

  match = text.match(
    /Rs\.?\s*[\d,]+(?:\.\d{1,2})?\s+is debited from your HDFC Bank Debit Card ending\s+(\d{4})\s+at\s+(.+?)\s+on\s+(\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4})\s+at\s+(\d{2}:\d{2}:\d{2})/i
  );
  if (match) {
    const date = parseHdfcDate_(match[3]);
    if (!date || date < HDFC_CONFIG.cutoff || !match[2].trim()) return null;
    return makeHdfcRecord_(messageId, "CARD", "DEBIT", amount, date, match[2], {
      card_last4: match[1], time: match[4], reference_id: referenceId, receivedAt: receivedAt
    });
  }

  match = text.match(
    /Debit Card ending\s+(\d{4}).*?ATM withdrawal for Rs\.?\s*[\d,]+(?:\.\d{1,2})?\s+in\s+(.+?)\s+at\s+(.+?)\s+on\s+(\d{2}-\d{2}-\d{4})\s+(\d{2}:\d{2}:\d{2})/i
  );
  if (match) {
    const date = parseHdfcDate_(match[4]);
    if (!date || date < HDFC_CONFIG.cutoff || !match[3].trim()) return null;
    return makeHdfcRecord_(messageId, "ATM_WITHDRAWAL", "DEBIT", amount, date,
      "ATM CASH WITHDRAWAL - " + match[3], {
        card_last4: match[1], location: match[2], time: match[5],
        reference_id: referenceId, receivedAt: receivedAt
      });
  }

  const generic = parseGenericHdfcTransaction_(
    messageId, text, amount, referenceId, receivedAt
  );
  if (generic) return generic;
  return null;
}

function parseGenericHdfcTransaction_(messageId, text, amount, referenceId, receivedAt) {
  const lower = text.toLowerCase();
  const ignored = [
    "will be debited", "is due on", "due date", "emi alert", "reminder",
    "keep your account funded", "avoid charges", "re-presentation",
    "scheduled for", "to be debited"
  ];
  if (ignored.some(term => lower.includes(term))) return null;

  const debit = ["has been debited", "is debited", "debited", "withdrawn",
    "withdrawal", "spent", "purchase", "paid from"].some(term => lower.includes(term));
  const credit = ["has been credited", "is credited", "credited", "received",
    "deposit", "refund", "cashback"].some(term => lower.includes(term));
  if (debit === credit) return null;

  let dateMatch = text.match(/\bon\s+(\d{1,2}[- ](?:[A-Za-z]{3,9}|\d{1,2})[- ]\d{2,4})\b/i);
  if (!dateMatch) dateMatch = text.match(/\bDate\s*:\s*(\d{1,2}[- ](?:[A-Za-z]{3,9}|\d{1,2})[- ]\d{2,4})\b/i);
  const date = dateMatch ? parseHdfcDate_(dateMatch[1]) : null;
  if (!date || date < HDFC_CONFIG.cutoff) return null;

  let description = "";
  const patterns = [
    /\btowards?\s+(.+?)(?=\s+(?:with\s+UMRN|UMRN|\b(?:on|dated)\s+\d)|$)/i,
    /\b(?:at|by)\s+(.+?)(?=\s+(?:on|dated)\s+\d|$)/i
  ];
  for (const pattern of patterns) {
    const found = text.match(pattern);
    if (found) { description = found[1].trim().replace(/[ .,:;-]+$/, ""); break; }
  }
  if (!description) {
    const found = text.match(/\bto\s+(?!your\s+HDFC|HDFC\s+Bank\s+Account)(.+?)(?=\s+(?:on|dated)\s+\d|$)/i);
    if (found) description = found[1].trim().replace(/[ .,:;-]+$/, "");
  }
  if (!description || description.length > 120) return null;

  let account = text.match(/(?:account\s+number|account\s+ending(?:\s+in)?)\s+[^\s]*?(\d{4})\b/i);
  if (!account) account = text.match(/A\/c\s*[Xx*]*(\d{4})\b/i);
  const type = /\b(?:ACH|NACH|UMRN|mandate|EMI)\b/i.test(text) ? "ACH" : "OTHER";
  return makeHdfcRecord_(messageId, type, debit ? "DEBIT" : "CREDIT", amount, date, description, {
    account_last4: account ? account[1] : "",
    reference_id: referenceId,
    receivedAt: receivedAt
  });
}

function makeHdfcRecord_(messageId, type, direction, amount, date, description, extra) {
  const receivedAt = extra.receivedAt;
  const fallbackTime = receivedAt
    ? Utilities.formatDate(receivedAt, HDFC_CONFIG.timezone, "HH:mm:ss")
    : "";
  return {
    gmail_message_id: messageId,
    transaction_type: type,
    direction: direction,
    amount: amount,
    date: date,
    time: extra.time || fallbackTime,
    description: String(description).trim().toUpperCase(),
    account_last4: extra.account_last4 || "",
    card_last4: extra.card_last4 || "",
    location: extra.location ? String(extra.location).trim().toUpperCase() : "",
    reference_id: extra.reference_id || ""
  };
}

function parseHdfcDate_(value) {
  const text = String(value || "").trim().replace(/,/g, "");
  let match = text.match(/^(\d{1,2})[- ]([A-Za-z]{3,9})[- ](\d{2,4})$/);
  if (match) {
    const months = {
      jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6,
      jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12
    };
    const month = months[match[2].slice(0, 3).toLowerCase()];
    if (!month) return null;
    return validIsoDate_(Number(match[3].length === 2 ? "20" + match[3] : match[3]),
      month, Number(match[1]));
  }
  match = text.match(/^(\d{1,2})-(\d{1,2})-(\d{2,4})$/);
  if (match) {
    const year = Number(match[3].length === 2 ? "20" + match[3] : match[3]);
    return validIsoDate_(year, Number(match[2]), Number(match[1]));
  }
  return null;
}

/**
 * Safe parser-only smoke test. Does not access Gmail or Sheets.
 * Run manually in Apps Script after saving the project.
 */
function testHdfcEmailParser() {
  const received = new Date("2026-12-02T09:10:11Z");
  const samples = [
    {
      name: "UPI debit",
      body: "Rs.5.00 is debited from your account ending 4299 towards VPA ******4026@ybl (Sri Ravi FANCY store) on 02-12-26. UPI transaction reference no.: 250596163366.",
      expected: { transaction_type: "UPI", direction: "DEBIT", date: "2026-12-02", description: "SRI RAVI FANCY STORE", account_last4: "4299", time: "14:40:11" }
    },
    {
      name: "UPI credit",
      body: "Rs.2100.00 has been successfully credited to your HDFC Bank account ending in 4299. Transaction Details: Date: 01-12-26 Sender: GANJI DIVYA CHANDRIKA (VPA: ********rika@ybl) UPI Reference No.: 616189805913",
      expected: { transaction_type: "UPI", direction: "CREDIT", date: "2026-12-01", description: "GANJI DIVYA CHANDRIKA", account_last4: "4299" }
    },
    {
      name: "Debit card",
      body: "Rs.360.00 is debited from your HDFC Bank Debit Card ending 3245 at KALYANI FILLING STATIO on 24 Dec, 2026 at 22:57:35.",
      expected: { transaction_type: "CARD", direction: "DEBIT", date: "2026-12-24", description: "KALYANI FILLING STATIO", card_last4: "3245", time: "22:57:35" }
    },
    {
      name: "ATM withdrawal",
      body: "Thank you for using your HDFC Bank Debit Card ending 7934 for ATM withdrawal for Rs 10000.00 in GUNTUR at MANGALAGIRI 2 on 15-05-2027 15:19:58.",
      expected: { transaction_type: "ATM_WITHDRAWAL", direction: "DEBIT", date: "2027-05-15", description: "ATM CASH WITHDRAWAL - MANGALAGIRI 2", card_last4: "7934", location: "GUNTUR", time: "15:19:58" }
    },
    {
      name: "ACH EMI debit",
      body: "Rs.10773.00 has been debited from HDFC Bank Account Number XXXXXXXXXX4299 towards IDFC FIRST BANK LT/0130731881 with UMRN HDFC7022304261031977 on 03-Dec-2026.",
      expected: { transaction_type: "ACH", direction: "DEBIT", date: "2026-12-03", description: "IDFC FIRST BANK LT/0130731881", account_last4: "4299", reference_id: "HDFC7022304261031977" }
    }
  ];

  samples.forEach(sample => {
    const actual = parseHdfcAlert_("smoke-test", sample.body, received);
    if (!actual) throw new Error("Parser failed sample: " + sample.name);
    Object.keys(sample.expected).forEach(key => {
      if (actual[key] !== sample.expected[key]) {
        throw new Error("Parser mismatch in " + sample.name + " field " + key);
      }
    });
    if (JSON.stringify(actual).toLowerCase().includes("vpa")) {
      throw new Error("VPA leaked into parsed record: " + sample.name);
    }
  });

  const preCutoff = parseHdfcAlert_(
    "old-test",
    "Rs.12.00 is debited from your account ending 4299 towards VPA ******9530@ybl (OLD MERCHANT) on 30-11-26.",
    received
  );
  if (preCutoff !== null) throw new Error("Pre-cutoff transaction was not rejected.");

  const unsupported = parseHdfcAlert_(
    "unsupported-test",
    "Your account update: Rs.2100.00 successfully credited. No transaction details.",
    received
  );
  if (unsupported !== null) throw new Error("Unsupported message was not ignored.");

  console.log("HDFC parser smoke test passed: 4 supported templates, cutoff, unsupported message, and VPA exclusion.");
}

function validIsoDate_(year, month, day) {
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 ||
      date.getUTCDate() !== day) return null;
  return [year, String(month).padStart(2, "0"), String(day).padStart(2, "0")].join("-");
}
