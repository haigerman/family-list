"""
Termine von Ultra Calendar: anlegen, auflisten, ändern, löschen – in „Kalender/<Jahr>.md“ im
selben Space wie die Family List. Regeln wie im Termin-Editor der App (ui/EventEditor.kt).

Sichtbar ist, was die App der Standard-Person auch zeigt (data/Shifts.kt, visibleFor): eigene
Termine, Termine für alle, Termine der Kinder und alle Dienste.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Callable

from .events import (
    CHILD_PREFIX, FAMILY_TAG, FOLDER, MINUTES_PER_DAY, SHIFTS, Event, Reminder, Shift, clean_title, find_shift, is_shift,
    parse_events, parse_reminder, sort_reminders, visible_for, write_events, year_file, year_of,
)
from .notes import _lines, _one_line, new_id
from .opencloud import OpenCloudError

if TYPE_CHECKING:
    from .service import NotesService

_WHEN = re.compile(r"(?:(\d{4})-(\d{1,2})-(\d{1,2}))?(?:(?:^|[ T]+)(\d{1,2}):(\d{2})(?::\d{2})?)?", re.ASCII)


@dataclass(frozen=True)
class When:
    """Eine Zeitangabe aus dem Chat: Datum, Uhrzeit oder beides."""
    day: date | None
    clock: time | None

    def __str__(self) -> str:
        return " ".join(p for p in (f"{self.day:%d.%m.%Y}" if self.day else "", f"{self.clock:%H:%M}" if self.clock else "") if p)


def parse_when(value: str | None) -> When | None:
    """„2026-12-24 18:00“, „2026-12-24“ oder „18:00“; None, wenn nichts angegeben ist."""
    v = (value or "").strip()
    if not v:
        return None
    m = _WHEN.fullmatch(v)
    if m:
        y, mo, d, h, mi = m.groups()
        try:
            return When(date(int(y), int(mo), int(d)) if y else None, time(int(h), int(mi)) if h else None)
        except ValueError:
            pass
    raise OpenCloudError(f"Zeit „{value}“ nicht verstanden – Format: JJJJ-MM-TT HH:MM (oder nur JJJJ-MM-TT für ganztägig).")


def _at_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min)


def _end_after(start: datetime, end: When, fallback: time | None = None) -> datetime:
    """Das Ende eines Termins mit Uhrzeit; nur eine Uhrzeit vor dem Beginn meint den nächsten Tag."""
    clock = end.clock or fallback
    if clock is None:
        raise OpenCloudError("Beim Ende fehlt die Uhrzeit (Format: JJJJ-MM-TT HH:MM).")
    result = datetime.combine(end.day or start.date(), clock)
    if end.day is None and result < start:
        result += timedelta(days=1)
    if result < start:
        raise OpenCloudError(f"Das Ende ({result:%d.%m.%Y %H:%M}) liegt vor dem Beginn ({start:%d.%m.%Y %H:%M}).")
    return result


def _last_day(first: date, end: When) -> date:
    if end.clock is not None or end.day is None:
        raise OpenCloudError("Ein ganztägiger Termin hat als Ende nur ein Datum (den letzten Tag), keine Uhrzeit.")
    if end.day < first:
        raise OpenCloudError(f"Das Ende ({end.day:%d.%m.%Y}) liegt vor dem Beginn ({first:%d.%m.%Y}).")
    return end.day


def new_times(start: When, end: When | None) -> tuple[datetime, datetime, bool]:
    """Beginn, Ende und „ganztägig“ eines neuen Termins; ohne Ende dauert er eine Stunde (wie in der App)."""
    if start.day is None:
        raise OpenCloudError("Beim Beginn fehlt das Datum (Format: JJJJ-MM-TT HH:MM).")
    if start.clock is None:
        last = _last_day(start.day, end) if end else start.day
        return _at_midnight(start.day), _at_midnight(last), True
    begin = datetime.combine(start.day, start.clock)
    return begin, _end_after(begin, end) if end else begin + timedelta(hours=1), False


def moved_times(e: Event, start: When | None, end: When | None, all_day: bool | None) -> tuple[datetime, datetime, bool]:
    """
    Neue Zeiten für einen vorhandenen Termin. Was nicht angegeben ist, bleibt: nur ein Datum lässt
    die Uhrzeit stehen, nur eine Uhrzeit das Datum, und ohne neues Ende bleibt die Dauer.
    """
    first = (start.day if start else None) or e.start.date()
    has_clock = bool(start and start.clock)
    if all_day and (has_clock or (end and end.clock)):
        raise OpenCloudError("Ganztägig und eine Uhrzeit passen nicht zusammen.")

    if all_day or (all_day is None and e.all_day and not has_clock):
        last = _last_day(first, end) if end else first + (e.last_date - e.start.date())
        return _at_midnight(first), _at_midnight(last), True

    if e.all_day:
        if not has_clock:
            raise OpenCloudError("Für einen Termin mit Uhrzeit fehlt die Uhrzeit beim Beginn (JJJJ-MM-TT HH:MM).")
        begin = datetime.combine(first, start.clock)
        if end is None and e.last_date > e.start.date():
            raise OpenCloudError("Der Termin geht über mehrere Tage – bitte auch das Ende mit Uhrzeit angeben.")
        return begin, _end_after(begin, end) if end else begin + timedelta(hours=1), False

    begin = datetime.combine(first, start.clock if has_clock else e.start.time())
    duration = e.end - e.start
    if end is None:
        return begin, begin + duration, False
    if end.day is None and duration >= timedelta(days=1):
        # mehrtägig und nur eine neue Uhrzeit: der letzte Tag bleibt
        end = When((begin + (e.end.date() - e.start.date())).date(), end.clock)
    return begin, _end_after(begin, end, e.end.time()), False


def fit_reminders(items: tuple[Reminder, ...], all_day: bool) -> tuple[Reminder, ...]:
    """„30 Min. vorher“ passt nicht zu ganztägig: wie in der App in „am Tag um 08:00“ umwandeln."""
    if all_day:
        items = tuple(r if r.at else Reminder(r.days * MINUTES_PER_DAY, time(8, 0)) for r in items)
    return sort_reminders(items)


def parse_reminders(values: list[str]) -> tuple[Reminder, ...]:
    out = []
    for v in values:
        r = parse_reminder(v)
        if r is None:
            raise OpenCloudError(f"Erinnerung „{v}“ nicht verstanden – möglich sind z. B. 30m, 2h, 1d, 1w oder „1d 18:00“ (am Vortag um 18:00).")
        out.append(r)
    return tuple(out)


def clean_note(note: str) -> str:
    """So, wie die Notiz nach dem Schreiben in der Datei steht (Leerzeilen fallen weg)."""
    return "\n".join(line for line in (_one_line(raw) for raw in _lines(note)) if line)


_SHIFT_TIMES = "Ein Dienst bringt seine Zeiten mit – dazu nur das Datum angeben (JJJJ-MM-TT)."


def _shift(name: str) -> Shift:
    shift = find_shift(name)
    if shift is None:
        raise OpenCloudError(f"Dienst „{name}“ gibt es nicht. Möglich: {', '.join(s.short for s in SHIFTS)}.")
    return shift


def _title(title: str) -> str:
    title = clean_title(title)
    if not title:
        raise OpenCloudError("Ein Termin braucht einen Titel.")
    return title


def _check_storable(e: Event) -> Event:
    """Kommt der Termin aus der Datei so zurück, wie er gemeint ist? Sonst lieber gar nicht schreiben."""
    if [replace(x, id=e.id, by=e.by) for x in parse_events(write_events(e.start.year, [e]))] != [e]:
        raise OpenCloudError(
            f"Der Titel „{e.title}“ lässt sich so nicht speichern: Er darf nicht mit Datum oder Uhrzeit beginnen und kein „@Wort“ enthalten. "
            "Personen, Zeiten und Ort bitte getrennt angeben."
        )
    return e


class EventService:
    def __init__(self, base: "NotesService"):
        self.base = base

    # ------------------------------------------------------------ Lesen

    def events(self, first: date, last: date, person: str | None = None, query: str = "") -> list[Event]:
        """Alle sichtbaren Termine, die zwischen [first] und [last] (einschließlich) stattfinden."""
        if last < first:
            raise OpenCloudError(f"Der Zeitraum endet ({last:%d.%m.%Y}) vor seinem Beginn ({first:%d.%m.%Y}).")
        who = self.persons([person])[0] if person else None
        words = query.lower().split()
        found = []
        see = self._visible()
        # mehrtägige Termine stehen in der Datei ihres Beginns, also auch im Jahr davor nachsehen
        for year in self._years():
            if not first.year - 1 <= year <= last.year:
                continue
            for e in self._read(year):
                if not see(e) or e.last_date < first or e.start.date() > last:
                    continue
                if who and not e.concerns(who):
                    continue
                if not all(w in f"{e.title} {e.location} {e.note}".lower() for w in words):
                    continue
                found.append(e)
        return sorted(found, key=lambda e: (e.start.date(), not e.all_day, e.start, e.title.lower()))

    def find(self, event_id: str) -> tuple[int, Event]:
        """Der Termin und das Jahr der Datei, in der er steht."""
        wanted, now = event_id.strip(), self.base.now().year
        see = self._visible()
        for year in sorted(self._years(), key=lambda y: (abs(y - now), y < now)):
            for e in self._read(year):
                if e.id == wanted and see(e):
                    return year, e
        raise OpenCloudError(f"Kein Termin mit der Kennung „{event_id}“ gefunden.")

    def persons(self, names: list[str] | None) -> tuple[str, ...]:
        """Namen wie in Familie.md; „Familie“ meint die ganze Familie und schließt einzelne aus."""
        if any(n.strip().lower() == FAMILY_TAG.lower() for n in names or []):
            return (FAMILY_TAG,)
        return self.base.assignees(names)

    # ------------------------------------------------------------ Ändern

    def create(self, title: str, start: When, end: When | None, persons: list[str] | None, reminders: tuple[Reminder, ...],
               location: str, note: str, shift: str | None) -> Event:
        who = self.persons(persons)
        if shift:
            template = _shift(shift)
            if start.clock or end:
                raise OpenCloudError(_SHIFT_TIMES)
            begin, until, all_day, who = self._apply_shift(template, start, who)
            title = title or template.title
        else:
            begin, until, all_day = new_times(start, end)
        event = _check_storable(Event(
            new_id(), _title(title), begin, until, all_day, who, fit_reminders(reminders, all_day),
            _one_line(location), clean_note(note), self.base.default_person,
        ))
        self._change(event.start.year, lambda events: events + [event])
        return event

    def update(self, event_id: str, *, title: str | None = None, start: When | None = None, end: When | None = None,
               all_day: bool | None = None, persons: list[str] | None = None, reminders: tuple[Reminder, ...] | None = None,
               location: str | None = None, note: str | None = None, shift: str | None = None) -> Event:
        """Ändert nur, was angegeben ist (nicht None); leere Listen und Texte löschen das Feld."""
        if all(v is None for v in (title, start, end, all_day, persons, reminders, location, note, shift)):
            raise OpenCloudError("Es ist nichts angegeben, was sich am Termin ändern soll.")
        template = _shift(shift) if shift else None
        if template and (start and start.clock or end or all_day is not None):
            raise OpenCloudError(_SHIFT_TIMES)
        who = self.persons(persons) if persons is not None else None

        def patch(e: Event) -> Event:
            assigned = e.persons if who is None else who
            if template:
                day = When((start.day if start else None) or e.start.date(), None)
                begin, until, whole, assigned = self._apply_shift(template, day, assigned)
                # wie in der App: ein eigener Titel bleibt, der eines anderen Dienstes wird ersetzt
                new_title = template.title if is_shift(e) or not e.title else e.title
            else:
                begin, until, whole = moved_times(e, start, end, all_day)
                new_title = e.title
            changed = replace(
                e, title=clean_title(new_title) if title is None else _title(title), start=begin, end=until, all_day=whole,
                persons=assigned, reminders=e.reminders if reminders is None else reminders,
                location=_one_line(e.location if location is None else location),
                note=clean_note(e.note if note is None else note),
            )
            if reminders is not None or whole != e.all_day:
                changed = replace(changed, reminders=fit_reminders(changed.reminders, whole))
            return _check_storable(changed)

        year, current = self.find(event_id)
        moved = patch(current)
        if moved.start.year == year:
            return self._replace(year, current.id, patch)
        # anderes Jahr: der Termin zieht in die Datei des neuen Jahres um. Erst dort anlegen, dann
        # hier löschen – bricht es dazwischen ab, ist er doppelt da statt verloren.
        self._change(moved.start.year, lambda events: [x for x in events if x.id != moved.id] + [moved])
        self._change(year, lambda events: [x for x in events if x.id != moved.id])
        return moved

    def delete(self, event_id: str) -> Event:
        year, current = self.find(event_id)
        self._change(year, lambda events: [x for x in events if x.id != current.id])
        return current

    # ------------------------------------------------------------

    def _apply_shift(self, shift: Shift, start: When, who: tuple[str, ...]) -> tuple[datetime, datetime, bool, tuple[str, ...]]:
        """Dienst-Vorlage: Zeiten setzen; ohne Zuordnung gehört der Dienst einem selbst."""
        if start.day is None:
            raise OpenCloudError("Für den Dienst fehlt das Datum (Format: JJJJ-MM-TT).")
        if shift.person:
            who = self.base.assignees([shift.person])
        elif not who and self.base.default_person:
            who = self.base.assignees([self.base.default_person])
        return shift.start(start.day), shift.end(start.day), shift.all_day, who

    def _visible(self) -> Callable[[Event], bool]:
        children = [name for mid, name in self.base.members() if mid.startswith(CHILD_PREFIX)]
        return lambda e: visible_for(e, self.base.default_person, children)

    def _years(self) -> list[int]:
        names = self.base.cloud.list_files(self.base.space_url, FOLDER)
        return sorted(y for y in map(year_of, names) if y is not None)

    def _read(self, year: int) -> list[Event]:
        text, _ = self.base.cloud.read(self.base.space_url, year_file(year))
        return parse_events(text or "")

    def _replace(self, year: int, event_id: str, patch: Callable[[Event], Event]) -> Event:
        result: dict[str, Event] = {}

        def change(events: list[Event]) -> list[Event]:
            # auf den neuesten Stand anwenden – vielleicht hat die App den Termin gerade auch geändert
            result.clear()
            out = []
            for e in events:
                if e.id == event_id:
                    e = result["event"] = patch(e)
                out.append(e)
            if not result:
                raise OpenCloudError("Der Termin wurde inzwischen gelöscht.")
            return out

        self._change(year, change)
        return result["event"]

    def _change(self, year: int, mutate: Callable[[list[Event]], list[Event]]) -> None:
        self.base._change_file(year_file(year), lambda text: write_events(year, mutate(parse_events(text))))


def describe_reminder(r: Reminder) -> str:
    """Wie Labels.reminder in der App."""
    def weeks(n: int) -> str:
        return f"{n} Woche" if n == 1 else f"{n} Wochen"

    if r.at is not None:
        day = ("am Tag" if r.days == 0 else "am Vortag" if r.days == 1
               else f"{weeks(r.days // 7)} vorher" if r.days % 7 == 0 else f"{r.days} Tage vorher")
        return f"{day} um {r.at:%H:%M}"
    m = r.minutes
    if m == 0:
        return "zu Beginn"
    if m % (7 * MINUTES_PER_DAY) == 0:
        return weeks(m // (7 * MINUTES_PER_DAY)) + " vorher"
    if m % MINUTES_PER_DAY == 0:
        return ("1 Tag" if r.days == 1 else f"{r.days} Tage") + " vorher"
    if m < 60:
        return f"{m} Min. vorher"
    return f"{m // 60} Std. " + (f"{m % 60} Min. " if m % 60 else "") + "vorher"
