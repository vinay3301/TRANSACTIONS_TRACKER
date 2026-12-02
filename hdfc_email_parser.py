"""Strict parser for the first supported HDFC email alert formats.

Supported templates: UPI debit, UPI credit, debit-card purchase, ATM withdrawal.
Private underscore-prefixed metadata is for deduplication only and must never
be written to transaction-sheet or report columns.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from hdfc_email_dedup import extract_reference_id

IST = timezone(timedelta(hours=5, minutes=30))


def _amount(text: str) -> Optional[float]:
    match = re.search(r"\bRs\.?\s*([\d,]+(?:\.\d{1,2})?)", text, re.IGNORECASE)
    if not match:
        return None
    return round(float(match.group(1).replace(",", "")), 2)


def _parse_date(value: str) -> Optional[str]:
    value = " ".join(value.strip().split())
    formats = ("%d-%m-%y", "%d-%m-%Y", "%d %b, %Y", "%d %B, %Y", "%d %b %Y", "%d %B %Y")
    for date_format in formats:
        try:
            return datetime.strptime(value, date_format).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def _parse_time(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    for time_format in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(value.strip(), time_format).strftime("%H:%M:%S")
        except ValueError:
            continue
    return None


def _received_time(received_at_ms: Optional[int]) -> Optional[str]:
    """Convert Gmail API internalDate (epoch milliseconds) to India time."""
    if received_at_ms in (None, ""):
        return None
    try:
        received = datetime.fromtimestamp(float(received_at_ms) / 1000, IST)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    return received.strftime("%H:%M:%S")


def _record(
    message_id: str,
    transaction_type: str,
    direction: str,
    amount: float,
    date: str,
    description: str,
    account_last4: Optional[str] = None,
    card_last4: Optional[str] = None,
    time: Optional[str] = None,
    location: Optional[str] = None,
    reference_id: Optional[str] = None,
    received_at_ms: Optional[int] = None,
) -> Optional[dict]:
    # Email backfill starts on 1 December 2026 inclusive, by transaction date.
    if date < "2026-12-01":
        return None

    return {
        "gmail_message_id": message_id,
        "bank": "HDFC",
        "transaction_type": transaction_type,
        "direction": direction,
        "amount": amount,
        "date": date,
        # Explicit transaction time wins; UPI falls back to Gmail internalDate.
        "time": time or _received_time(received_at_ms),
        "description": description.strip().upper(),
        "account_last4": account_last4,
        "card_last4": card_last4,
        "location": location.strip().upper() if location else None,
        # Private matching metadata. Never write this field to a sheet/report.
        "_reference_id": reference_id,
    }


def parse_hdfc_email(
    message_id: str,
    body: str,
    received_at_ms: Optional[int] = None,
) -> Optional[dict]:
    """Parse a supported HDFC alert using Gmail's internalDate when needed."""
    if not message_id or not body:
        return None

    text = " ".join(str(body).replace("\xa0", " ").split())
    amount = _amount(text)
    if amount is None:
        return None
    reference_id = extract_reference_id(text)

    # UPI debit: counterparty is in parentheses after the masked VPA.
    upi_debit = re.search(
        r"Rs\.?\s*[\d,]+(?:\.\d{1,2})?\s+is debited from your account ending\s+(?:in\s+)?(\d{4})"
        r"\s+towards VPA\s+[^()]*?\(([^()]*)\)\s+on\s+(\d{2}-\d{2}-\d{2,4})",
        text, re.IGNORECASE,
    )
    if upi_debit:
        date = _parse_date(upi_debit.group(3))
        description = upi_debit.group(2).strip()
        if date and description:
            return _record(
                message_id, "UPI", "DEBIT", amount, date, description,
                account_last4=upi_debit.group(1), reference_id=reference_id,
                received_at_ms=received_at_ms,
            )

    # UPI credit: date and sender are in Transaction Details.
    if re.search(r"has been successfully credited to your HDFC Bank account", text, re.IGNORECASE):
        account = re.search(r"account ending in\s+(\d{4})", text, re.IGNORECASE)
        date_match = re.search(r"\bDate\s*:\s*(\d{2}-\d{2}-\d{2,4})", text, re.IGNORECASE)
        sender_match = re.search(
            r"\bSender\s*:\s*(.*?)\s*\(\s*VPA\s*:", text, re.IGNORECASE,
        )
        date = _parse_date(date_match.group(1)) if date_match else None
        description = sender_match.group(1).strip() if sender_match else ""
        if date and account:
            return _record(
                message_id, "UPI", "CREDIT", amount, date,
                description or "UPI CREDIT", account_last4=account.group(1),
                reference_id=reference_id, received_at_ms=received_at_ms,
            )

    # Debit-card purchase. Keep the template strict.
    card_debit = re.search(
        r"Rs\.?\s*[\d,]+(?:\.\d{1,2})?\s+is debited from your HDFC Bank Debit Card ending\s+(\d{4})"
        r"\s+at\s+(.+?)\s+on\s+(\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4})"
        r"\s+at\s+(\d{2}:\d{2}:\d{2})",
        text, re.IGNORECASE,
    )
    if card_debit:
        date = _parse_date(card_debit.group(3))
        time = _parse_time(card_debit.group(4))
        merchant = card_debit.group(2).strip(" .,-")
        if date and merchant:
            return _record(
                message_id, "CARD", "DEBIT", amount, date, merchant,
                card_last4=card_debit.group(1), time=time,
                reference_id=reference_id, received_at_ms=received_at_ms,
            )

    # ATM withdrawal: retain city/area and ATM identifier.
    atm = re.search(
        r"Debit Card ending\s+(\d{4}).*?ATM withdrawal for Rs\.?\s*[\d,]+(?:\.\d{1,2})?"
        r"\s+in\s+(.+?)\s+at\s+(.+?)\s+on\s+"
        r"(\d{2}-\d{2}-\d{4})\s+(\d{2}:\d{2}:\d{2})",
        text, re.IGNORECASE,
    )
    if atm:
        date = _parse_date(atm.group(4))
        time = _parse_time(atm.group(5))
        city = atm.group(2).strip(" .,-")
        atm_name = atm.group(3).strip(" .,-")
        if date and atm_name:
            return _record(
                message_id, "ATM_WITHDRAWAL", "DEBIT", amount, date,
                f"ATM CASH WITHDRAWAL - {atm_name}",
                card_last4=atm.group(1), time=time, location=city,
                reference_id=reference_id, received_at_ms=received_at_ms,
            )

    return None
