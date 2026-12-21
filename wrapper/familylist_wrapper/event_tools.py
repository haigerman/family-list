"""Die Werkzeuge für Ultra Calendar: Termine auflisten, anlegen, ändern, löschen."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Any, Callable

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from .event_service import describe_reminder, parse_reminders, parse_when
from .events import Event
from .opencloud import OpenCloudError
from .service import NotesService

MAX_LISTED = 200

_WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]

EVENT_INSTRUCTIONS = """
CALENDAR (the family's app "Ultra Calendar" – appointments with a date, not to-dos):
- Use `create_event` for appointments ("Zahnarzt am Dienstag um 10", "Skiurlaub vom 27. bis 30."). Use a task
  for something to do, and `add_birthday` for birthdays.
- `persons`: who the event is for. If the user enters their own appointment, pass the default person from
  `list_family`; ["Familie"] = the whole family. Empty = nobody in particular, it concerns everyone.
- Times are the family's local time. A date without a time means all-day. Resolve relative dates yourself.
- `reminders`: only when the user asks for one, e.g. ["30m"], ["1d 18:00"].
- Work shifts ("Frühdienst", "Spätdienst", "Nachtdienst", "David - MUC"): pass `shift` and only a date.
- To change or delete an event, find its id with `list_events` first. If several events match, ask which one.
"""

EventId = Annotated[str, Field(description="Id of the event (from list_events or create_event).")]
Persons = Annotated[list[str] | None, Field(
    description="Who the event is for: names from list_family, or ['Familie'] for the whole family. Empty = concerns everyone.")]
Reminders = Annotated[list[str] | None, Field(
    description="Reminders before the start: '0m', '30m', '2h', '1d', '1w', or at a fixed time '1d 18:00' (evening before), "
                "'0d 08:00' (same day; good for all-day events).")]


def _day(d: date) -> str:
    return f"{_WEEKDAYS[d.weekday()]} {d:%d.%m.%Y}"


def describe_when(e: Event) -> str:
    first = e.start.date()
    if e.all_day:
        return _day(first) + (f" – {_day(e.last_date)}" if e.last_date > first else "") + ", ganztägig"
    if e.end <= e.start:
        return f"{_day(first)}, {e.start:%H:%M}"
    if e.end.date() == first:
        return f"{_day(first)}, {e.start:%H:%M}–{e.end:%H:%M}"
    return f"{_day(first)}, {e.start:%H:%M} – {_day(e.end.date())}, {e.end:%H:%M}"


def describe_event(e: Event) -> str:
    parts = [f"[{e.id}] {describe_when(e)}", e.title or "(ohne Titel)"]
    parts.append("für die ganze Familie" if e.for_family else "für " + ", ".join(e.persons) if e.persons else "für alle")
    if e.location:
        parts.append(f"📍 {e.location}")
    if e.reminders:
        parts.append("🔔 " + ", ".join(describe_reminder(r) for r in e.reminders))
    line = " — ".join(parts)
    return line + ("\n  " + e.note.replace("\n", "\n  ") if e.note else "")


def register(mcp: MCPServer, run: Callable[[Callable[[], str]], Any], get_service: Callable[[], NotesService]) -> None:

    @mcp.tool(annotations=ToolAnnotations(title="Termine auflisten", readOnlyHint=True))
    async def list_events(
        start: Annotated[str | None, Field(description="First day, 'YYYY-MM-DD'. Default: today.")] = None,
        end: Annotated[str | None, Field(description="Last day (inclusive), 'YYYY-MM-DD'. Default: 30 days after start; with `query` one year.")] = None,
        person: Annotated[str | None, Field(description="Only events that concern this person (including events for everyone).")] = None,
        query: Annotated[str, Field(description="Only events with these words in title, place or note, e.g. 'Zahnarzt'.")] = "",
    ) -> str:
        """List events from the family calendar (Ultra Calendar) with their ids, in order. Shows what the app shows its owner."""
        def go() -> str:
            s = get_service()
            first, last = _only_day(start) or s.now().date(), _only_day(end)
            if last is None:
                last = first + timedelta(days=365 if query.strip() else 30)
            events = s.calendar.events(first, last, person, query)
            if not events:
                return f"Keine Termine vom {first:%d.%m.%Y} bis {last:%d.%m.%Y}."
            lines = [describe_event(e) for e in events[:MAX_LISTED]]
            if len(events) > MAX_LISTED:
                lines.append(f"… und {len(events) - MAX_LISTED} weitere – bitte den Zeitraum verkleinern.")
            return "\n".join(lines)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Termin anlegen", destructiveHint=False, idempotentHint=False))
    async def create_event(
        start: Annotated[str, Field(description="Start, 'YYYY-MM-DD HH:MM' (family's local time), or 'YYYY-MM-DD' for an all-day event.")],
        title: Annotated[str, Field(description="Short title, e.g. 'Zahnarzt'. No names or times in it. May be omitted with `shift`.")] = "",
        end: Annotated[str | None, Field(
            description="End: 'YYYY-MM-DD HH:MM' or just 'HH:MM'; for all-day events the last day 'YYYY-MM-DD'. Default: one hour, or one day.")] = None,
        persons: Persons = None,
        reminders: Reminders = None,
        location: Annotated[str, Field(description="Place (optional).")] = "",
        note: Annotated[str, Field(description="Details shown under the event (optional).")] = "",
        shift: Annotated[str | None, Field(
            description="Work shift template that sets title and times: 'Früh', 'Spät', 'Nacht' or 'David - MUC'. Then `start` is only a date.")] = None,
    ) -> str:
        """Create an event in the family calendar (Ultra Calendar)."""
        def go() -> str:
            begin = parse_when(start)
            if begin is None:
                raise OpenCloudError("Beim Termin fehlt der Beginn (Format: JJJJ-MM-TT HH:MM).")
            event = get_service().calendar.create(title, begin, parse_when(end), persons, parse_reminders(reminders or []), location, note, shift)
            return "Termin angelegt:\n" + describe_event(event)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Termin ändern", destructiveHint=True, idempotentHint=True))
    async def update_event(
        event_id: EventId,
        title: Annotated[str | None, Field(description="New title.")] = None,
        start: Annotated[str | None, Field(
            description="New start: 'YYYY-MM-DD HH:MM', only a date (keeps the time) or only 'HH:MM' (keeps the date). "
                        "Without `end` the event keeps its duration.")] = None,
        end: Annotated[str | None, Field(description="New end: 'YYYY-MM-DD HH:MM' or 'HH:MM'; for all-day events the last day 'YYYY-MM-DD'.")] = None,
        all_day: Annotated[bool | None, Field(description="true turns it into an all-day event; false into one with a time (then give `start` with a time).")] = None,
        persons: Annotated[list[str] | None, Field(
            description="Replaces all assigned persons (names from list_family, or ['Familie']). [] = concerns everyone.")] = None,
        reminders: Annotated[list[str] | None, Field(description="Replaces all reminders, same format as in create_event. [] = no reminder.")] = None,
        location: Annotated[str | None, Field(description="New place; '' removes it.")] = None,
        note: Annotated[str | None, Field(description="New note, replaces the old one; '' removes it.")] = None,
        shift: Annotated[str | None, Field(description="Turn it into this work shift: 'Früh', 'Spät', 'Nacht' or 'David - MUC'.")] = None,
    ) -> str:
        """Change an event in the family calendar. Only the fields you pass change; everything else stays."""
        def go() -> str:
            event = get_service().calendar.update(
                event_id, title=title, start=parse_when(start), end=parse_when(end), all_day=all_day, persons=persons,
                reminders=None if reminders is None else parse_reminders(reminders), location=location, note=note, shift=shift or None,
            )
            return "Termin geändert:\n" + describe_event(event)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Termin löschen", destructiveHint=True, idempotentHint=False))
    async def delete_event(event_id: EventId) -> str:
        """Delete an event from the family calendar. Only do this when the user clearly asks for it."""
        return await run(lambda: "Termin gelöscht:\n" + describe_event(get_service().calendar.delete(event_id)))


def _only_day(value: str | None) -> date | None:
    when = parse_when(value)
    if when is None:
        return None
    if when.day is None:
        raise OpenCloudError(f"Zeit „{value}“ nicht verstanden – hier wird ein Datum gebraucht (JJJJ-MM-TT).")
    return when.day
