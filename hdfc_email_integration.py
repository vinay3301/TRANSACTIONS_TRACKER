"""Load staged HDFC Gmail records and rebuild post-cutoff HDFC rows from email only."""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Callable

CUTOFF = date(2026, 12, 1)
EXPECTED_HEADERS = (
    "gmail_message_id", "bank", "transaction_type", "direction", "amount",
    "transaction_date", "transaction_time", "description", "account_last4",
    "card_last4", "location", "received_at_ist", "_reference_id",
    "stage_status", "staged_at_ist",
)


def load_hdfc_staging_records(values: list[list[str]]) -> list[dict]:
    """Validate staging schema and return supported HDFC records only."""
    if not values or len(values) < 2:
        raise ValueError(
            "HDFC_EMAIL_STAGING has no transaction rows; refusing to rebuild monthly HDFC rows."
        )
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
        if direction not in {"DEBIT", "CREDIT"} or not math.isfinite(amount) or amount <= 0:
            raise ValueError(f"Invalid HDFC staging direction or amount at row {row_number}.")
        time_value = str(row[6]).strip()
        if not time_value or _time_seconds(time_value) is None:
            raise ValueError(
                f"Missing or invalid HDFC transaction time at row {row_number}; "
                "refusing to write a non-idempotent email transaction."
            )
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
    if not records:
        raise ValueError(
            "HDFC_EMAIL_STAGING contains no eligible post-cutoff HDFC email records; "
            "refusing to rebuild monthly HDFC rows."
        )
    return records


def _time_seconds(value: str):
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(value or "").strip())
    if not match:
        return None
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return hour * 3600 + minute * 60 + second


def _row_date(value: str, year: int):
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})", str(value or "").strip())
    if not match:
        return None
    try:
        return date(year, int(match.group(2)), int(match.group(1)))
    except ValueError:
        return None


def replace_hdfc_rows_with_email(
    existing_rows: list[list],
    email_records: list[dict],
    sheet_year: int,
    sheet_month: int,
    map_purpose: Callable[[str], str],
) -> tuple[list[list], dict]:
    """Remove all post-cutoff HDFC rows and rebuild them exclusively from staged email.

    Old rows are consulted only to retain a tag when exactly one prior row has the
    same date and signed amount, choosing the uniquely closest transaction time
    within 30 seconds. Ties do not donate a tag. SMS descriptions are never used
    to decide whether a transaction is retained.
    """
    result = []
    old_hdfc_rows = []
    removed_count = 0

    for row in existing_rows:
        normalized = list(row)
        if len(normalized) < 7 or str(normalized[6]).strip().upper() != "HDFC":
            result.append(normalized)
            continue
        row_date = _row_date(normalized[0], sheet_year)
        if row_date is None or row_date < CUTOFF:
            result.append(normalized)
            continue
        old_hdfc_rows.append(normalized)
        removed_count += 1

    month_records = [
        record for record in email_records
        if record["date"][:7] == f"{sheet_year:04d}-{sheet_month:02d}"
    ]
    used_old_rows = set()
    for record in month_records:
        amount = round(float(record["amount"]), 2)
        signed_amount = -amount if record["direction"] == "DEBIT" else amount
        transaction_date = date.fromisoformat(record["date"])
        email_seconds = _time_seconds(record.get("time", ""))
        candidates = []

        if email_seconds is not None:
            for index, old_row in enumerate(old_hdfc_rows):
                if index in used_old_rows:
                    continue
                old_date = _row_date(old_row[0], sheet_year)
                if old_date != transaction_date:
                    continue
                try:
                    old_amount = round(float(str(old_row[3]).replace(",", "").strip()), 2)
                except (TypeError, ValueError):
                    continue
                if abs(old_amount - signed_amount) > 0.001:
                    continue
                old_seconds = _time_seconds(old_row[1])
                if old_seconds is None:
                    continue
                difference = abs(old_seconds - email_seconds)
                difference = min(difference, 86400 - difference)
                if difference <= 30:
                    candidates.append((difference, index))

        tag = ""
        if candidates:
            best_difference = min(item[0] for item in candidates)
            best_matches = [index for difference, index in candidates if difference == best_difference]
            if len(best_matches) == 1:
                matched_index = best_matches[0]
                used_old_rows.add(matched_index)
                tag = str(old_hdfc_rows[matched_index][5]).strip() if len(old_hdfc_rows[matched_index]) > 5 else ""

        day_text = transaction_date.strftime("%d/%m")
        result.append([
            day_text,
            record.get("time", ""),
            "ONLINE",
            signed_amount,
            map_purpose(record["description"]),
            tag,
            "HDFC",
        ])

    return result, {
        "removed_existing_hdfc_rows": removed_count,
        "email_rows": len(month_records),
    }
