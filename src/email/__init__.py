"""Email handling module."""

from .handler import (
    EmailClient,
    EmailAnalyzer,
    EmailMessage,
    ParsedEmailIntent,
)

__all__ = [
    "EmailClient",
    "EmailAnalyzer",
    "EmailMessage",
    "ParsedEmailIntent",
]
