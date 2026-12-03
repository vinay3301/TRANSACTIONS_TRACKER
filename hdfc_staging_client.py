"""Authenticated client for invoking the HDFC Gmail staging Apps Script Web App."""
from __future__ import annotations

import html
import os
import re

import requests


def _sanitise_http_detail(value: object, *, token: str, endpoint: str) -> str:
    """Return a short diagnostic excerpt without credentials or likely PII."""
    detail = str(value or "")
    if token:
        detail = detail.replace(token, "[redacted]")
    if endpoint:
        detail = detail.replace(endpoint, "[staging endpoint]")
    detail = html.unescape(detail)
    detail = re.sub(r"<[^>]*>", " ", detail)
    detail = re.sub(r"https?://\\S+", "[url]", detail, flags=re.IGNORECASE)
    detail = re.sub(
        r"(?i)\\b(token|secret|authorization|api[_ -]?key)(\\s*[:=]\\s*)[^\\s&<>\"']+",
        r"\\1\\2[redacted]",
        detail,
    )
    detail = re.sub(r"\\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}\\b", "[email]", detail, flags=re.IGNORECASE)
    detail = re.sub(r"\\b\\d{4,}\\b", "[number]", detail)
    detail = re.sub(r"\\s+", " ", detail).strip()
    return detail[:240] or "no response body"


def _http_error_diagnostic(exc: requests.HTTPError, *, token: str, endpoint: str) -> str:
    """Build useful HTTP diagnostics without logging request credentials."""
    response = exc.response
    if response is None:
        return f"HTTP response unavailable ({type(exc).__name__})"

    status = response.status_code
    reason = _sanitise_http_detail(
        getattr(response, "reason", "") or "", token=token, endpoint=endpoint
    )
    content_type = response.headers.get("Content-Type", "unknown")
    body = _sanitise_http_detail(
        getattr(response, "text", ""), token=token, endpoint=endpoint
    )
    return (
        f"HTTP {status} {reason}; content-type={content_type}; "
        f"response={body}"
    )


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

    try:
        response = requests.post(
            endpoint,
            json={"action": "stage_hdfc_emails", "token": token},
            headers={"Content-Type": "application/json"},
            timeout=(10, 120),
        )
        response.raise_for_status()
        result = response.json()
    except requests.HTTPError as exc:
        diagnostic = _http_error_diagnostic(
            exc, token=token, endpoint=endpoint
        )
        raise RuntimeError(
            "HDFC Gmail staging request was rejected: "
            f"{diagnostic}. Monthly transaction updates were not started."
        ) from None
    except requests.RequestException as exc:
        # Do not include request headers, URL, or the secret in error output.
        raise RuntimeError(
            f"HDFC Gmail staging request failed ({type(exc).__name__}). "
            "No HTTP response was available. Monthly transaction updates "
            "were not started."
        ) from None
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
        # Only allow a fixed set of non-sensitive server error codes into logs.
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
