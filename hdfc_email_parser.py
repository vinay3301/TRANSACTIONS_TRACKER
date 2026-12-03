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
    formats = ("%d-%m-%y", "%d-%m-%Y", "%d-%b-%y", "%d-%b-%Y", "%d %b, %Y", "%d %B, %Y", "%d %b %Y", "%d %B %Y")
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

    return None    # Generic fallback for new HDFC transaction templates. This deliberately\n    # runs only after the known templates and requires amount, explicit direction,\n    # transaction date, and a meaningful counterparty/description.\n    generic = _parse_generic_transaction(\n        message_id, text, amount, reference_id, received_at_ms\n    )\n    if generic is not None:\n        return generic\n\n
\n\ndef _parse_generic_transaction(message_id, text, amount, reference_id, received_at_ms):\n    """Field-based fallback inspired by the original HDFC SMS classifier.\n\n    Sender filtering happens in the Gmail query. This function still requires\n    transaction language and independently extractable fields; reminders and\n    scheduled/due alerts are not treated as completed transactions.\n    """\n    lower = text.lower()\n    non_transaction_terms = (\n        "will be debited", "is due on", "due date", "emi alert",\n        "reminder", "keep your account funded", "avoid charges",\n        "re-presentation", "scheduled for", "to be debited",\n    )\n    if any(term in lower for term in non_transaction_terms):\n        return None\n\n    debit_terms = ("has been debited", "is debited", "debited", "withdrawn",\n                   "withdrawal", "spent", "purchase", "paid from")\n    credit_terms = ("has been credited", "is credited", "credited",\n                    "received", "deposit", "refund", "cashback")\n    is_debit = any(term in lower for term in debit_terms)\n    is_credit = any(term in lower for term in credit_terms)\n    if is_debit == is_credit:\n        return None\n    direction = "DEBIT" if is_debit else "CREDIT"\n\n    # Prefer an explicit transaction date after 'on'; do not use email date\n    # as the transaction date because that could silently misdate a record.\n    date_match = re.search(\n        r"\\bon\\s+(\\d{1,2}[- ](?:[A-Za-z]{3,9}|\\d{1,2})[- ]\\d{2,4})\\b",\n        text, re.IGNORECASE,\n    )\n    if not date_match:\n        date_match = re.search(\n            r"\\bDate\\s*:\\s*(\\d{1,2}[- ](?:[A-Za-z]{3,9}|\\d{1,2})[- ]\\d{2,4})\\b",\n            text, re.IGNORECASE,\n        )\n    date = _parse_date(date_match.group(1)) if date_match else None\n    if not date:\n        return None\n\n    # Extract a beneficiary/merchant phrase, stopping before reference and\n    # date metadata. 'towards' is preferred for ACH/NACH/mandate alerts.\n    description = ""\n    description_patterns = (\n        r"\\btowards?\\s+(.+?)(?=\\s+(?:with\\s+UMRN|UMRN|\\b(?:on|dated)\\s+\\d)|$)",\n        r"\\b(?:at|by)\\s+(.+?)(?=\\s+(?:on|dated)\\s+\\d|$)",\n    )\n    for pattern in description_patterns:\n        found = re.search(pattern, text, re.IGNORECASE)\n        if found:\n            description = found.group(1).strip(" .,:;-\\t")\n            break\n    if not description:\n        # A limited 'to' fallback, excluding account-number boilerplate.\n        found = re.search(\n            r"\\bto\\s+(?!your\\s+HDFC|HDFC\\s+Bank\\s+Account)(.+?)(?=\\s+(?:on|dated)\\s+\\d|$)",\n            text, re.IGNORECASE,\n        )\n        if found:\n            description = found.group(1).strip(" .,:;-\\t")\n    if not description or len(description) > 120:\n        return None\n\n    account = re.search(\n        r"(?:account\\s+number|account\\s+ending(?:\\s+in)?)\\s+[^\\s]*?(\\d{4})\\b",\n        text, re.IGNORECASE,\n    )\n    if not account:\n        account = re.search(r"\\bA/c\\s*\\*{0,}[Xx*]*(\\d{4})\\b", text, re.IGNORECASE)\n    transaction_type = (\n        "ACH" if any(term in lower for term in ("ach", "nach", "umrn", "mandate", "emi"))\n        else "OTHER"\n    )\n    if transaction_type == "ACH" and not re.search(r"\\b(?:ACH|NACH|UMRN|mandate|EMI)\\b", text, re.IGNORECASE):\n        return None\n\n    return _record(\n        message_id, transaction_type, direction, amount, date, description,\n        account_last4=account.group(1) if account else None,\n        reference_id=reference_id, received_at_ms=received_at_ms,\n    )\n