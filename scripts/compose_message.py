"""Assemble the per-listing landlord message from the template and check it before anyone sees it."""
from __future__ import annotations

import re

PLACEHOLDER_RE = re.compile(r"\{\{\s*[a-z_]+\s*\}\}")
MAX_WORDS = 190  # whole message incl. greeting and signature (body target is 90–150)
MIN_WORDS = 40
DEFAULT_GREETING = {"de": "Sehr geehrte Damen und Herren,", "en": "Dear Sir or Madam,"}
# Things that must never leave the user's machine in a first message.
SENSITIVE_PATTERNS = {
    "IBAN": re.compile(r"\bDE\d{2}[ ]?(\d{4}[ ]?){4}\d{2}\b"),
    "date of birth": re.compile(r"geb(oren|\.)\s*(am)?\s*\d{1,2}\.\d{1,2}\.\d{2,4}|date of birth", re.IGNORECASE),
    "tax / ID number": re.compile(r"steuer-?id|personalausweisnummer|passport number|ausweisnummer", re.IGNORECASE),
}


def compose(template: str, greeting: str | None, hook: str | None, lang: str = "de") -> str:
    text = template.replace("{{greeting}}", (greeting or DEFAULT_GREETING[lang]).strip())
    text = text.replace("{{listing_hook}}", (hook or "").strip())
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def check(message: str) -> list[str]:
    """Problems that block sending. Empty list = OK."""
    problems = []
    if PLACEHOLDER_RE.search(message):
        problems.append("unfilled placeholder")
    words = len(message.split())
    if words > MAX_WORDS:
        problems.append(f"too long ({words} words)")
    if words < MIN_WORDS:
        problems.append(f"too short ({words} words)")
    for name, pattern in SENSITIVE_PATTERNS.items():
        if pattern.search(message):
            problems.append(f"contains {name}")
    return problems
