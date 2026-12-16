"""Read and validate recipients from a CSV file."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

# Pragmatic check, not full RFC 5322: one @, no spaces, a dot in the domain.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Header spellings we accept for each required column.
ALIASES = {
    "email": {"email", "email_address", "emailaddress", "e_mail", "mail"},
    "first_name": {"first_name", "firstname", "first", "given_name", "givenname"},
    "last_name": {"last_name", "lastname", "last", "surname", "family_name"},
}


@dataclass
class Recipient:
    email: str
    first_name: str
    last_name: str
    row: int
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def context(self) -> dict[str, str]:
        """Values available to the template."""
        return {
            **self.extra,
            "email": self.email,
            "first_name": self.first_name,
            "last_name": self.last_name,
            "full_name": self.full_name,
        }


@dataclass
class RowProblem:
    row: int
    reason: str


@dataclass
class RecipientList:
    recipients: list[Recipient]
    problems: list[RowProblem]


def normalize_header(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _map_columns(headers: list[str]) -> dict[str, str]:
    """Map our canonical names to the CSV's actual headers."""
    mapping: dict[str, str] = {}
    for header in headers:
        key = normalize_header(header)
        for canonical, options in ALIASES.items():
            if key in options and canonical not in mapping:
                mapping[canonical] = header
    missing = [c for c in ALIASES if c not in mapping]
    if missing:
        raise ValueError(
            f"CSV is missing required column(s): {', '.join(missing)}. "
            f"Found: {', '.join(headers) or '(none)'}"
        )
    return mapping


def load_recipients(path: str | Path) -> RecipientList:
    """Load recipients, skipping invalid and duplicate rows (reported in ``problems``)."""
    path = Path(path)
    # utf-8-sig strips the BOM Excel adds when saving "CSV UTF-8".
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        mapping = _map_columns(reader.fieldnames or [])
        used = set(mapping.values())

        recipients: list[Recipient] = []
        problems: list[RowProblem] = []
        seen: set[str] = set()

        for i, raw in enumerate(reader, start=2):  # row 1 is the header
            if not any((v or "").strip() for v in raw.values()):
                continue  # blank line
            email = (raw.get(mapping["email"]) or "").strip()
            first = (raw.get(mapping["first_name"]) or "").strip()
            last = (raw.get(mapping["last_name"]) or "").strip()

            if not email:
                problems.append(RowProblem(i, "missing email"))
                continue
            if not EMAIL_RE.match(email):
                problems.append(RowProblem(i, f"invalid email '{email}'"))
                continue
            if email.lower() in seen:
                problems.append(RowProblem(i, f"duplicate email '{email}'"))
                continue
            if not first:
                problems.append(RowProblem(i, f"missing first name for '{email}'"))
                continue
            seen.add(email.lower())

            extra = {
                normalize_header(k): (v or "").strip()
                for k, v in raw.items()
                if k is not None and k not in used
            }
            recipients.append(Recipient(email, first, last, i, extra))

    return RecipientList(recipients, problems)
