"""Conservative cross-source matching helpers for HDFC email backfill.

Reference IDs are transient matching metadata. These helpers return only a
matching SMS row index and never add metadata to transaction-sheet rows.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional


def extract_reference_id(text: str) -> Optional[str]:
    """Extract a transaction reference only when a clear reference label exists."""
    if not text:
        return None
    patterns = (
        r"\bUPI\s+(?:transaction\s+)?reference\s*(?:no\.?|number)?\s*[:#.-]?\s*(\d{8,})",
        r"\bUPI\s+RRN\s*[:#.-]?\s*(\d{8,})",
        r"\bRRN\s*[:#.-]?\s*(\d{8,})",
        r"\btransaction\s+reference\s*(?:no\.?|number)?\s*[:#.-]?\s*(\d{8,})",
    )
    for pattern in patterns:
        match = re.search(pattern, str(text), re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def _date(value) -> str:
    value = str(value or "").strip()
    return value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else ""


def _time_seconds(value) -> Optional[int]:
    if not value:
        return None
    match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(value).strip())
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2))
    second = int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return hour * 3600 + minute * 60 + second


def _description(record: dict) -> str:
    value = record.get("description") or record.get("purpose") or ""
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())


def _reference(record: dict) -> str:
    return str(record.get("_reference_id") or record.get("reference_id") or "").strip()


def _direction(record: dict) -> str:
    direction = str(record.get("direction") or "").upper()
    if direction in {"DEBIT", "CREDIT"}:
        return direction
    try:
        amount = float(record.get("amount", record.get("amt", 0)))
    except (TypeError, ValueError):
        return ""
    return "DEBIT" if amount < 0 else "CREDIT" if amount > 0 else ""


def _amount(record: dict) -> Optional[float]:
    try:
        return round(abs(float(record.get("amount", record.get("amt")))), 2)
    except (TypeError, ValueError):
        return None


def _core_fields_match(email_record: dict, sms_record: dict) -> bool:
    if str(email_record.get("bank", "")).upper() != str(sms_record.get("bank", "")).upper():
        return False
    email_date = _date(email_record.get("date"))
    if not email_date or email_date != _date(sms_record.get("date")):
        return False
    if _direction(email_record) != _direction(sms_record):
        return False

    email_amount = _amount(email_record)
    sms_amount = _amount(sms_record)
    if email_amount is None or sms_amount is None or abs(email_amount - sms_amount) > 0.001:
        return False

    for field in ("account_last4", "card_last4"):
        left = str(email_record.get(field) or "").strip()
        right = str(sms_record.get(field) or "").strip()
        if left and right and left != right:
            return False
    return True


def _fallback_fields_match(
    email_record: dict,
    sms_record: dict,
    tolerance_seconds: int,
) -> bool:
    if not _core_fields_match(email_record, sms_record):
        return False
    email_description = _description(email_record)
    sms_description = _description(sms_record)
    if not email_description or email_description != sms_description:
        return False

    email_time = _time_seconds(email_record.get("time"))
    sms_time = _time_seconds(sms_record.get("time"))
    if email_time is None or sms_time is None:
        return False

    difference = abs(email_time - sms_time)
    difference = min(difference, 86400 - difference)
    return difference <= tolerance_seconds


def find_sms_duplicate_index(
    email_record: dict,
    sms_records: Iterable[dict],
    tolerance_seconds: int = 300,
) -> Optional[int]:
    """Return a unique matching SMS index, otherwise None.

    Equal references are strongest, but bank/date/direction/amount and any
    available account/card digits must also agree. Different references are
    never merged. Without two references, fallback requires exact description,
    compatible account/card digits, and times within five minutes by default.
    Multiple possible matches are treated as ambiguous and left untouched.
    """
    sms_records = list(sms_records)
    email_reference = _reference(email_record)

    reference_matches = [
        index for index, sms_record in enumerate(sms_records)
        if (
            email_reference
            and _reference(sms_record) == email_reference
            and _core_fields_match(email_record, sms_record)
        )
    ]
    if len(reference_matches) == 1:
        return reference_matches[0]
    if len(reference_matches) > 1:
        return None

    fallback_matches = []
    for index, sms_record in enumerate(sms_records):
        sms_reference = _reference(sms_record)
        if email_reference and sms_reference and email_reference != sms_reference:
            continue
        if _fallback_fields_match(email_record, sms_record, tolerance_seconds):
            fallback_matches.append(index)

    return fallback_matches[0] if len(fallback_matches) == 1 else None
