"""Read and apply staged HDFC email records without leaking private metadata."""
from __future__ import annotations

import re
from datetime import date
from typing import Callable, Iterable

from hdfc_email_dedup import find_sms_duplicate_candidates

CUTOFF = date(2026, 12, 1)
EXPECTED_HEADERS = (
    "gmail_message_id", "bank", "transaction_type", "direction", "amount",
    "transaction_date", "transaction_time", "description", "account_last4",
    "card_last4", "location", "received_at_ist", "_reference_id",
    "stage_status", "staged_at_ist",
)


def load_hdfc_staging_records(values: list[list[str]]) -> list[dict]:
    """Validate staging schema and return supported records (metadata stays private)."""
    if not values:
        return []
    headers = [str(value).strip() for value in values[0]]
    if tuple(headers[:len(EXPECTED_HEADERS)]) != EXPECTED_HEADERS:
        raise ValueError("HDFC_EMAIL_STAGING header does not match the expected schema.")

    records = []
    seen_ids = set()
    for row_number, row in enumerate(values[1:], start=2):
        row = list(row) + [""] * max(0, len(EXPECTED_HEADERS) - len(row))
        message_id = str(row[0]).strip()
        if not message_id:
            continue
        if message_id in seen_ids:
            raise ValueError(f"Duplicate Gmail staging message ID at row {row_number}.")
        seen_ids.add(message_id)

        bank = str(row[1]).strip().upper()
        if bank != "HDFC":
            continue
        try:
            transaction_date = date.fromisoformat(str(row[5]).strip())
            amount = round(float(str(row[4]).replace(",", "").strip()), 2)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid HDFC staging date or amount at row {row_number}.")
        if transaction_date < CUTOFF:
            continue
        direction = str(row[3]).strip().upper()
        if direction not in {"DEBIT", "CREDIT"} or amount <= 0:
            raise ValueError(f"Invalid HDFC staging direction or amount at row {row_number}.")
        time_value = str(row[6]).strip()
        if time_value and not re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", time_value):
            raise ValueError(f"Invalid HDFC staging time at row {row_number}.")
        description = str(row[7]).strip()
        if not description:
            description = "UPI CREDIT" if direction == "CREDIT" else "HDFC TRANSACTION"

        records.append({
            "gmail_message_id": message_id,
            "bank": "HDFC",
            "transaction_type": str(row[2]).strip().upper(),
            "direction": direction,
            "amount": amount,
            "date": transaction_date.isoformat(),
            "time": time_value,
            "description": description,
            "account_last4": str(row[8]).strip(),
            "card_last4": str(row[9]).strip(),
            "location": str(row[10]).strip(),
            "_reference_id": str(row[12]).strip(),
        })
    return records


def replace_hdfc_sms_rows_with_email(
    existing_rows: list[list],
    email_records: Iterable[dict],
    sheet_year: int,
    sheet_month: int,
    map_purpose: Callable[[str], str],
) -> tuple[list[list], dict]:
    """Replace uniquely matched HDFC SMS rows; append unmatched email transactions.

    Existing tags are retained. No Gmail IDs, reference IDs, or VPA fields are
    copied to the monthly transaction row.
    """
    result = [list(row) for row in existing_rows]
    month_records = [
        record for record in email_records
        if record["date"][:7] == f"{sheet_year:04d}-{sheet_month:02d}"
    ]
    used_indices = set()
    original_row_count = len(result)
    counts = {"replaced": 0, "added": 0, "ambiguous": 0}

    for email_record in month_records:
        sms_candidates = []
        source_indices = []
        for index, row in enumerate(result[:original_row_count]):
            if index in used_indices or len(row) < 7:
                continue
            if str(row[6]).strip().upper() != "HDFC":
                continue
            try:
                day, month = (int(part) for part in str(row[0]).split("/", 1))
            except (TypeError, ValueError):
                continue
            if (sheet_year, month) != (sheet_year, sheet_month):
                continue
            sms_date = f"{sheet_year:04d}-{month:02d}-{day:02d}"
            sms_candidates.append({
                "bank": "HDFC",
                "date": sms_date,
                "time": row[1],
                "amt": row[3],
                "purpose": row[4],
                "account_last4": "",
                "card_last4": "",
            })
            source_indices.append(index)

        match_record = dict(email_record)
        # Existing SMS purpose may already be mapped to a category/contact label.
        # Apply the same contact map before comparing descriptions.
        match_record["description"] = map_purpose(email_record["description"])
        candidate_positions = find_sms_duplicate_candidates(match_record, sms_candidates)
        if len(candidate_positions) > 1:
            counts["ambiguous"] += 1
            raise ValueError(
                "Ambiguous HDFC SMS/email match for a staged transaction; "
                "monthly sheet was not updated for this worksheet."
            )

        amount = email_record["amount"]
        signed_amount = -amount if email_record["direction"] == "DEBIT" else amount
        year_text, month_text, day_text = email_record["date"].split("-")
        day, month = day_text, month_text
        purpose = map_purpose(email_record["description"])
        if len(candidate_positions) == 1:
            source_index = source_indices[candidate_positions[0]]
            old_row = result[source_index]
            tag = str(old_row[5]).strip() if len(old_row) > 5 else ""
            result[source_index] = [
                f"{int(day):02d}/{int(month):02d}",
                email_record["time"] or old_row[1],
                old_row[2] or "ONLINE",
                signed_amount,
                purpose,
                tag,
                "HDFC",
            ]
            used_indices.add(source_index)
            counts["replaced"] += 1
        else:
            if not email_record["time"]:
                raise ValueError(
                    "An unmatched HDFC email has no usable transaction time; "
                    "keeping the SMS fallback instead of adding a non-idempotent row."
                )
            result.append([
                f"{int(day):02d}/{int(month):02d}",
                email_record["time"],
                "ONLINE",
                signed_amount,
                purpose,
                "",
                "HDFC",
            ])
            counts["added"] += 1

    return result, counts


def email_covers_sms_item(
    sms_item: dict,
    email_records: Iterable[dict],
    map_purpose: Callable[[str], str],
) -> bool:
    """True only when exactly one staged email safely represents this HDFC XML SMS."""
    transaction_dt = sms_item.get("dt_obj")
    if transaction_dt is None:
        return False
    sms_record = {
        "bank": sms_item.get("bank", ""),
        "date": transaction_dt.strftime("%Y-%m-%d"),
        "time": sms_item.get("time", ""),
        "amt": sms_item.get("amt"),
        "purpose": map_purpose(str(sms_item.get("purpose") or "")),
    }
    matches = []
    for email_record in email_records:
        if email_record.get("date") != sms_record["date"]:
            continue
        match_record = dict(email_record)
        match_record["description"] = map_purpose(email_record["description"])
        if find_sms_duplicate_candidates(match_record, [sms_record]):
            matches.append(email_record)
    if len(matches) > 1:
        raise ValueError(
            "Multiple staged HDFC emails could represent one SMS transaction; "
            "refusing to discard the SMS record."
        )
    return len(matches) == 1
