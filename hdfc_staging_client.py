"""Authenticated client for invoking the HDFC Gmail staging Apps Script Web App."""
from __future__ import annotations

import os
import re
import time

import requests


# Retry only failures that may be temporary. The Apps Script endpoint is
# idempotent by Gmail message ID and serializes staging with a script lock.
_RETRYABLE_HTTP_STATUSES = {429, 500, 502, 503, 504}
_HTTP_RETRY_DELAYS_SECONDS = (5, 15, 30)  # Three retries after the first attempt.
_TRANSPORT_RETRY_DELAYS_SECONDS = (5, 15)  # Two retries after the first attempt.


def _response_body_summary(value: object) -> str:
    """Classify common gateway responses without logging arbitrary response text."""
    body = str(value or "").lower()
    if not body:
        return "empty response body"
    if "accounts.google.com" in body and ("signin" in body or "sign in" in body):
        return "Google sign-in page"
    if any(term in body for term in ("access denied", "permission denied", "not authorized")):
        return "access denied"
    if "deployment" in body and "not found" in body:
        return "deployment not found"
    if any(term in body for term in ("too many requests", "rate limit", "quota")):
        return "rate limit or quota response"
    if any(term in body for term in ("exception", "script error", "internal error")):
        return "Apps Script error page"
    return "response body omitted for privacy"


def _safe_reason(value: object) -> str:
    """Keep the HTTP reason phrase short and free of control characters."""
    reason = re.sub(r"[^A-Za-z0-9 ._-]", "", str(value or ""))
    return reason[:80] or "unknown reason"


def _http_error_diagnostic(exc: requests.HTTPError) -> str:
    """Build useful HTTP diagnostics without logging response content."""
    response = exc.response
    if response is None:
        return f"HTTP response unavailable ({type(exc).__name__})"

    status = response.status_code
    reason = _safe_reason(getattr(response, "reason", "") or "")
    content_type = response.headers.get("Content-Type", "unknown")
    body = _response_body_summary(getattr(response, "text", ""))
    body_bytes = len(getattr(response, "content", b"") or b"")
    return (
        f"HTTP {status} {reason}; content-type={content_type}; "
        f"response-summary={body}; response-bytes={body_bytes}"
    )


def _post_with_retries(endpoint: str, token: str):
    """POST the idempotent staging request with bounded transient-error retries."""
    payload = {"action": "stage_hdfc_emails", "token": token}
    headers = {"Content-Type": "application/json"}
    http_retries = 0
    transport_retries = 0

    while True:
        try:
            response = requests.post(
                endpoint,
                json=payload,
                headers=headers,
                timeout=(10, 120),
            )
            response.raise_for_status()
            return response
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if (
                status in _RETRYABLE_HTTP_STATUSES
                and http_retries < len(_HTTP_RETRY_DELAYS_SECONDS)
            ):
                delay = _HTTP_RETRY_DELAYS_SECONDS[http_retries]
                http_retries += 1
                time.sleep(delay)
                continue
            diagnostic = _http_error_diagnostic(exc)
            raise RuntimeError(
                "HDFC Gmail staging request was rejected: "
                f"{diagnostic}. Monthly transaction updates were not started."
            ) from None
        except (requests.Timeout, requests.ConnectionError) as exc:
            if transport_retries < len(_TRANSPORT_RETRY_DELAYS_SECONDS):
                delay = _TRANSPORT_RETRY_DELAYS_SECONDS[transport_retries]
                transport_retries += 1
                time.sleep(delay)
                continue
            raise RuntimeError(
                "HDFC Gmail staging request failed after "
                f"{transport_retries + 1} attempts ({type(exc).__name__}). "
                "No HTTP response was available. Monthly transaction updates "
                "were not started."
            ) from None
        except requests.RequestException as exc:
            raise RuntimeError(
                f"HDFC Gmail staging request failed ({type(exc).__name__}). "
                "No HTTP response was available. Monthly transaction updates "
                "were not started."
            ) from None


def stage_hdfc_emails_before_update() -> dict:
    """Request Gmail staging and fail closed unless Apps Script confirms success."""
    endpoint = os.environ.get("HDFC_STAGING_WEB_APP_URL", "").strip()
    token = os.environ.get("HDFC_STAGING_WEB_APP_TOKEN", "").strip()

    if not endpoint or not token:
        raise RuntimeError(
            "HDFC automatic staging is not configured. Set the "
            "HDFC_STAGING_WEB_APP_URL and HDFC_STAGING_WEB_APP_TOKEN "
            "GitHub Actions secrets before running the transaction updater."
        )

    response = _post_with_retries(endpoint, token)
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(
            "HDFC Gmail staging returned an invalid response. "
            "Monthly transaction updates were not started."
        ) from None

    if not isinstance(result, dict) or result.get("ok") is not True:
        raw_error = (
            str(result.get("error", "staging_rejected"))
            if isinstance(result, dict)
            else "invalid_response"
        )
        allowed_errors = {
            "endpoint_not_configured",
            "invalid_request",
            "unauthorized",
            "staging_failed",
        }
        error_code = raw_error if raw_error in allowed_errors else "staging_rejected"
        raise RuntimeError(
            "HDFC Gmail staging was not confirmed successful "
            f"({error_code}). Monthly transaction updates were not started."
        )

    counts = {}
    for key in ("scanned", "newly_staged", "unsupported_or_pre_cutoff",
                "already_staged_skipped"):
        value = result.get(key, 0)
        if not isinstance(value, int) or value < 0:
            raise RuntimeError(
                "HDFC Gmail staging returned invalid aggregate counts. "
                "Monthly transaction updates were not started."
            )
        counts[key] = value

    return counts
