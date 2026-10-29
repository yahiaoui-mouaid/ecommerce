import logging
import re

# Algerian numbers in local (05/06/07…, 0XX landlines) or international (+213 / 00213) form,
# with optional spaces, dots or dashes between digits.
PHONE_RE = re.compile(r"(?:\+213|00213|\b0)[\s.-]?[1-9](?:[\s.-]?\d){7,8}\b")
MASK = "[tél. masqué]"


class RedactPhoneFilter(logging.Filter):
    """Mask phone numbers in log messages and their arguments before any handler writes them."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            record.msg = record.getMessage()
            record.args = None
        if isinstance(record.msg, str):
            record.msg = PHONE_RE.sub(MASK, record.msg)
        return True
