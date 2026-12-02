"""Conservative cross-source matching helpers for HDFC email replacement.

Reference IDs are transient matching metadata and never become transaction rows.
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
    hour, minute, second = int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return hour * 3600 + minute * 60 + second


def _description(record: dict) -> str:
    value = record.get("description") or record.get("purpose") or ""
    value = str(value).upper().strip()
    # Existing rows may have a category appended by the tracker.
    value = re.split(r"\s+FOR\s+", value, maxsplit=1)[0]
    return re.sub(r"[^A-Z0-9]", "", value)


def _is_generic_description(value: str) -> bool:
    return value in {"", "HDFCBANKAC", "HDFCBANKACXX4299", "UPICREDIT", "TOORFROMHDFC"}


def _descriptions_compatible(email_record: dict, sms_record: dict) -> bool:
    email_description = _description(email_record)
    sms_description = _description(sms_record)
    if _is_generic_description(email_description) or _is_generic_description(sms_description):
        return True
    return email_description == sms_description


def _reference(record: dict) -> str:
    direct = str(record.get("_reference_id") or record.get("reference_id") or "").strip()
    if direct:
        return direct
    return extract_reference_id(record.get("purpose") or "") or ""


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
    email_amount, sms_amount = _amount(email_record), _amount(sms_record)
    if email_amount is None or sms_amount is None or abs(email_amount - sms_amount) > 0.001:
        return False
    for field in ("account_last4", "card_last4"):
        left = str(email_record.get(field) or "").strip()
        right = str(sms_record.get(field) or "").strip()
        if left and right and left != right:
            return False
    return True


def find_sms_duplicate_candidates(
    email_record: dict,
    sms_records: Iterable[dict],
    tolerance_seconds: int = 30,
) -> list[int]:
    """Return all safe candidate indices; caller must reject ambiguous results."""
    sms_records = list(sms_records)
    email_reference = _reference(email_record)
    reference_matches = [
        index for index, sms_record in enumerate(sms_records)
        if email_reference and _reference(sms_record) == email_reference
        and _core_fields_match(email_record, sms_record)
    ]
    if reference_matches:
        return reference_matches

    candidates = []
    for index, sms_record in enumerate(sms_records):
        sms_reference = _reference(sms_record)
        if email_reference and sms_reference and email_reference != sms_reference:
            continue
        if not _core_fields_match(email_record, sms_record):
            continue
        if not _descriptions_compatible(email_record, sms_record):
            continue
        email_time = _time_seconds(email_record.get("time"))
        sms_time = _time_seconds(sms_record.get("time"))
        if email_time is None or sms_time is None:
            continue
        difference = abs(email_time - sms_time)
        difference = min(difference, 86400 - difference)
        if difference <= tolerance_seconds:
            candidates.append(index)
    return candidates


def find_sms_duplicate_index(
    email_record: dict,
    sms_records: Iterable[dict],
    tolerance_seconds: int = 30,
) -> Optional[int]:
    """Return a unique match only; ambiguous matches are never merged."""
    candidates = find_sms_duplicate_candidates(email_record, sms_records, tolerance_seconds)
    return candidates[0] if len(candidates) == 1 else None
