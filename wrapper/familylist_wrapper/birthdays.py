"""
Liest und schreibt Geburtstage.md – genau wie die App (data/Markdown.kt, parseBirthdays/writeBirthdays)
– und rechnet wie data/Birthdays.kt (nächster Geburtstag, Alter, 29. Februar).

    - Oma Erna 🎂 14.03.1948 <!-- id:b5f6g7h8 von:Anna_Maria -->

Format in spec/geburtstage-beispiel.md; App und Wrapper testen beide dagegen.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

from .notes import _WS, _head, _java_hash_hex, _lines, _meta, _one_line

FILE = "Geburtstage.md"

_ITEM = re.compile(r" ?[-*+]" + _WS + r"+(?:\[([ xX])\]" + _WS + r"*)?(.*)")
_BIRTH = re.compile(r"🎂" + _WS + r"*([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4})?")
# längster Monat ohne Jahr: der Februar darf den 29. haben
_MAX_DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


@dataclass(frozen=True)
class Birthday:
    id: str
    name: str
    month: int
    day: int
    year: int | None = None
    by: str = ""


def valid(day: int, month: int, year: int | None) -> bool:
    if not 1 <= month <= 12 or day < 1:
        return False
    limit = calendar.monthrange(year, month)[1] if year is not None else _MAX_DAYS[month - 1]
    return day <= limit


def parse_birthdays(text: str) -> list[Birthday]:
    out: list[Birthday] = []
    seen: set[str] = set()
    for line in _lines(text):
        m = _ITEM.fullmatch(line.rstrip())
        if m is None:
            continue
        body, meta = _head(m.group(2))
        b = _BIRTH.search(body)
        if b is None:
            continue
        day, month = int(b.group(1)), int(b.group(2))
        year = int(b.group(3)) if b.group(3) else None
        if not valid(day, month, year):
            continue
        name = re.sub(_WS + "+", " ", body[: b.start()] + body[b.end():]).strip()
        if not name:
            continue
        base = meta.get("id") or ("x" + _java_hash_hex(body))
        bid, n = base, 2
        while bid in seen:
            bid = f"{base}-{n}"
            n += 1
        seen.add(bid)
        out.append(Birthday(bid, name, month, day, year, meta.get("von", "")))
    return out


def write_birthdays(items: list[Birthday]) -> str:
    out = ["# Geburtstage\n\n"]
    for b in sorted(items, key=lambda x: (x.month, x.day, x.name.lower())):
        out.append(f"- {_one_line(b.name)} 🎂 {b.day:02d}.{b.month:02d}." + (str(b.year) if b.year else ""))
        out.append(_meta(("id", b.id), ("von", b.by)) + "\n")
    return "".join(out)


# ---------------------------------------------------------------- Rechnen (wie Birthdays.kt)


def in_year(b: Birthday, year: int) -> date:
    day = 28 if b.month == 2 and b.day == 29 and not calendar.isleap(year) else b.day
    return date(year, b.month, day)


def next_date(b: Birthday, today: date) -> date:
    this_year = in_year(b, today.year)
    return in_year(b, today.year + 1) if this_year < today else this_year


def age_on(b: Birthday, on: date) -> int | None:
    if b.year is None:
        return None
    age = on.year - b.year
    return age if age >= 0 else None
