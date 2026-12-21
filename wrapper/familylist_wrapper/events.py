"""
Liest und schreibt Kalender/<Jahr>.md – genau wie Ultra Calendar (data/Markdown.kt, parseEvents/writeEvents).

    - 2026-12-24 18:00–20:00 Bescherung @David 🔔 30m 📍 Wohnzimmer <!-- id:p0q1r2s3 von:Anna -->
      Geschenke vorher aus dem Keller holen

Ohne Uhrzeit ist ein Termin ganztägig. Das Format ist in spec/kalender-beispiel.md festgehalten
(Kopie von spec/kalender-beispiel.md aus haigerman/ultra-calendar); App und Wrapper testen beide dagegen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta

from .notes import _WS, _decode, _encode, _head, _java_hash_hex, _lines, _meta, _one_line

FOLDER = "Kalender"
FAMILY_TAG = "Familie"  # „@Familie“: für alle sichtbar, alle werden erinnert
CHILD_PREFIX = "kind-"  # Kennung der Kinder in Familie.md (ohne eigenen Zugang)
MINUTES_PER_DAY = 24 * 60

_MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]

_ITEM = re.compile(r" ?[-*+]" + _WS + r"+(?:\[[ xX]\]" + _WS + r"*)?(.*)")
_HEAD = re.compile(r"([0-9]{4}-[0-9]{1,2}-[0-9]{1,2})(?:" + _WS + r"+([0-9]{1,2}[:.][0-9]{2}))?")
_RANGE = re.compile(_WS + r"*(?:–|—|-|bis)" + _WS + r"*([0-9]{4}-[0-9]{1,2}-[0-9]{1,2})?(?:" + _WS + r"*([0-9]{1,2}[:.][0-9]{2}))?")
_REMINDER = re.compile(
    r"🔔" + _WS + r"*([0-9]{1,5})" + _WS + r"*(m|min|h|std|d|t|w)?(?![^\W\d_])(?:" + _WS + r"+([0-9]{1,2}[:.][0-9]{2}))?", re.IGNORECASE)
_TAG = re.compile(r"(?:^|(?<=[ \t\n\x0b\f\r]))@([^ \t\n\x0b\f\r@]+)")
_YEAR_FILE = re.compile(r"([0-9]{4})\.md")


@dataclass(frozen=True)
class Reminder:
    """[minutes] vor Beginn; mit [at] „N Tage vorher um HH:MM“ (minutes ist dann ein Vielfaches eines Tages)."""
    minutes: int
    at: time | None = None

    @property
    def days(self) -> int:
        return self.minutes // MINUTES_PER_DAY


@dataclass(frozen=True)
class Event:
    """Ganztägige Termine gehen bis einschließlich zum Tag von [end]; sonst ist [end] das Ende."""
    id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    persons: tuple[str, ...] = field(default_factory=tuple)
    reminders: tuple[Reminder, ...] = field(default_factory=tuple)
    location: str = ""
    note: str = ""
    by: str = ""

    @property
    def last_date(self) -> date:
        """Letzter Tag, an dem der Termin stattfindet (ein Ende um 00:00 zählt zum Vortag)."""
        if not self.all_day and self.end > self.start and self.end.time() == time.min:
            return self.end.date() - timedelta(days=1)
        return max(self.end.date(), self.start.date())

    @property
    def for_family(self) -> bool:
        return any(p.lower() == FAMILY_TAG.lower() for p in self.persons)

    def concerns(self, name: str) -> bool:
        """Betrifft der Termin [name]? Ja, wenn er ihm, der ganzen Familie oder niemandem zugeordnet ist."""
        return not self.persons or self.for_family or any(p.lower() == name.strip().lower() for p in self.persons)


def year_file(year: int) -> str:
    return f"{FOLDER}/{year:04d}.md"


def year_of(file_name: str) -> int | None:
    m = _YEAR_FILE.fullmatch(file_name)
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- Lesen


def _date(s: str) -> date | None:
    try:
        y, m, d = (int(p) for p in s.split("-"))
        return date(y, m, d)
    except ValueError:
        return None


def _time(s: str) -> time | None:
    h, m = (int(p) for p in re.split(r"[:.]", s))
    if h == 24 and m == 0:
        return time(23, 59)
    try:
        return time(h, m)
    except ValueError:
        return None


def _reminder(n: str, unit: str | None, at: str | None) -> Reminder:
    unit = (unit or "").lower()
    factor = {"": 1, "m": 1, "min": 1, "h": 60, "std": 60, "d": MINUTES_PER_DAY, "t": MINUTES_PER_DAY, "w": 7 * MINUTES_PER_DAY}[unit]
    clock = _time(at) if at else None
    # „um HH:MM“ gibt es nur mit ganzen Tagen
    return Reminder(int(n) * factor, clock if unit in ("d", "t", "w") else None)


def parse_reminder(text: str) -> Reminder | None:
    """Eine einzelne Erinnerung wie „30m“, „2h“, „1d 18:00“; None, wenn sie nicht zu verstehen ist."""
    m = _REMINDER.fullmatch("🔔 " + text.strip().removeprefix("🔔").strip())
    if m is None:
        return None
    r = _reminder(*m.groups())
    return None if m.group(3) and r.at is None else r


def sort_reminders(items) -> tuple[Reminder, ...]:
    unique = list(dict.fromkeys(items))
    return tuple(sorted(unique, key=lambda r: r.minutes - (r.at.hour * 60 + r.at.minute if r.at else 0)))


def _parse_event(body: str) -> Event | None:
    """Eine Zeile ohne Spiegelstrich und Kommentar lesen; None, wenn sie mit keinem Datum beginnt."""
    head = _HEAD.match(body)
    if head is None:
        return None
    start_date = _date(head.group(1))
    if start_date is None:
        return None
    start_time = _time(head.group(2)) if head.group(2) else None
    rest = body[head.end():]
    end_date: date | None = None
    end_time: time | None = None
    m = _RANGE.match(rest)
    if m:
        d = _date(m.group(1)) if m.group(1) else None
        t = _time(m.group(2)) if m.group(2) else None
        if d is not None or t is not None:
            end_date, end_time = d, t
            rest = rest[m.end():]
    # der Titel muss vom Datum getrennt sein („2026-12-24Weihnachten“ ist kein Termin)
    if rest and not rest[0].isspace():
        return None

    all_day = start_time is None
    start = datetime.combine(start_date, start_time or time.min)
    if all_day:
        last = end_date if end_date is not None and end_date >= start_date else start_date
        end = datetime.combine(last, time.min)
    elif end_date is not None:
        end = max(datetime.combine(end_date, end_time or start_time), start)
    elif end_time is not None:
        end = datetime.combine(start_date, end_time)
        if end < start:
            end += timedelta(days=1)
    else:
        end = start

    location = ""
    pin = rest.find("📍")
    if pin >= 0:
        location = re.sub(_WS + "+", " ", rest[pin + 1:]).strip()
        rest = rest[:pin]
    reminders = [_reminder(*r.groups()) for r in _REMINDER.finditer(rest)]
    rest = _REMINDER.sub(" ", rest)
    persons: dict[str, str] = {}
    for t in _TAG.finditer(rest):
        name = _decode(t.group(1))
        persons.setdefault(name.lower(), name)
    title = re.sub(_WS + "+", " ", _TAG.sub("", rest)).strip()
    if not title and not persons:
        return None
    return Event("", title, start, end, all_day, tuple(persons.values()), sort_reminders(reminders), location)


def parse_events(text: str) -> list[Event]:
    events: list[Event] = []
    seen: set[str] = set()
    for line in _lines(text):
        m = _ITEM.fullmatch(line.rstrip())
        if m is None:
            # eingerückte Zeilen unter einem Termin sind seine Notiz
            if events and line.strip() and (line.startswith("  ") or line.startswith("\t")):
                last = events[-1]
                events[-1] = replace(last, note=line.strip() if not last.note else last.note + "\n" + line.strip())
            continue
        body, meta = _head(m.group(1))
        event = _parse_event(body)
        if event is None:
            continue
        base = meta.get("id") or ("x" + _java_hash_hex(body))
        eid, n = base, 2
        while eid in seen:
            eid = f"{base}-{n}"
            n += 1
        seen.add(eid)
        events.append(replace(event, id=eid, by=meta.get("von", "")))
    return events


# ---------------------------------------------------------------- Schreiben


def format_reminder(r: Reminder) -> str:
    if r.at is not None:
        return f"{r.days}d {r.at:%H:%M}"
    if r.minutes == 0:
        return "0m"
    for unit, size in (("w", 7 * MINUTES_PER_DAY), ("d", MINUTES_PER_DAY), ("h", 60)):
        if r.minutes % size == 0:
            return f"{r.minutes // size}{unit}"
    return f"{r.minutes}m"


def format_when(e: Event) -> str:
    """Die Zeit eines Termins, wie sie in der Datei steht („2026-12-24 18:00–20:00“)."""
    day = e.start.date().isoformat()
    if e.all_day:
        return f"{day} – {e.last_date.isoformat()}" if e.last_date > e.start.date() else day
    head = f"{day} {e.start:%H:%M}"
    if e.end <= e.start:
        return head
    if e.end.date() == e.start.date():
        return f"{head}–{e.end:%H:%M}"
    return f"{head} – {e.end.date().isoformat()} {e.end:%H:%M}"


def clean_title(title: str) -> str:
    return _one_line(_one_line(title).replace("📍", "").replace("🔔", ""))


def write_events(year: int, events: list[Event]) -> str:
    """Eine Jahresdatei: nach Monaten gegliedert, innerhalb nach Beginn sortiert."""
    out = [f"# Kalender {year}\n"]
    month = 0
    for e in sorted(events, key=lambda x: (x.start, x.title.lower(), x.id)):
        if e.start.month != month:
            month = e.start.month
            out.append(f"\n## {_MONTHS[month - 1]}\n\n")
        out.append("- " + format_when(e))
        title = _one_line(e.title).replace("📍", "").replace("🔔", "")
        if title:
            out.append(" " + title)
        for name in e.persons:
            out.append(" @" + _encode(name))
        for r in sort_reminders(e.reminders):
            out.append(" 🔔 " + format_reminder(r))
        location = _one_line(e.location)
        if location:
            out.append(" 📍 " + location)
        out.append(_meta(("id", e.id), ("von", e.by)) + "\n")
        for line in _lines(e.note):
            if line.strip():
                out.append("  " + _one_line(line) + "\n")
    return "".join(out)


# ---------------------------------------------------------------- Dienste (wie data/Shifts.kt)


@dataclass(frozen=True)
class Shift:
    short: str
    title: str
    begin: time = time.min
    until: time = time.min
    all_day: bool = False
    person: str | None = None

    def start(self, day: date) -> datetime:
        return datetime.combine(day, time.min if self.all_day else self.begin)

    def end(self, day: date) -> datetime:
        if self.all_day:
            return datetime.combine(day, time.min)
        return datetime.combine(day if self.until > self.begin else day + timedelta(days=1), self.until)


SHIFTS = (
    Shift("Früh", "Frühdienst", time(6, 10), time(14, 10)),
    Shift("Spät", "Spätdienst", time(13, 30), time(21, 30)),
    Shift("Nacht", "Nachtdienst", time(21, 0), time(6, 35)),
    Shift("David - MUC", "David - MUC", all_day=True, person="David"),
)


def find_shift(name: str) -> Shift | None:
    key = name.strip().lower()
    return next((s for s in SHIFTS if key in (s.short.lower(), s.title.lower())), None)


def is_shift(e: Event) -> bool:
    """Ein Dienst (am Titel erkannt) – Dienste sieht immer die ganze Familie."""
    return any(s.title.lower() == e.title.strip().lower() for s in SHIFTS)


def visible_for(e: Event, me: str, children: list[str]) -> bool:
    """Was der Kalender für [me] zeigt – wie CalendarData.visibleFor in der App."""
    if not me.strip():
        return True
    kids = {c.lower() for c in children}
    return is_shift(e) or e.concerns(me) or e.by.lower() == me.strip().lower() or any(p.lower() in kids for p in e.persons)
