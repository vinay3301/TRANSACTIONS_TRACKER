"""Extract private transaction references from HDFC email text.

This module intentionally contains no SMS parsing or cross-source matching.
"""
from __future__ import annotations

import re
from typing import Optional


def extract_reference_id(text: str) -> Optional[str]:
    """Extract a transaction reference only when a clear reference label exists."""
    if not text:
        return None
    patterns = (
        r"\bUPI\s+(?:transaction\s+)?reference\s*(?:no\.?|number)?\s*[:#.-]?\s*(\d{8,})",
        r"\bUPI\s+RRN\s*[:#.-]?\s*(\d{8,})",
        r"\\bUMRN\\s*[:#.-]?\\s*([A-Z0-9]{8,})",
        r"\bRRN\s*[:#.-]?\s*(\d{8,})",
        r"\btransaction\s+reference\s*(?:no\.?|number)?\s*[:#.-]?\s*(\d{8,})",
    )
    for pattern in patterns:
        match = re.search(pattern, str(text), re.IGNORECASE)
        if match:
            return match.group(1)
    return None
