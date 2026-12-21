"""
Der MCP-Server: macht die Family List (Notizen, Tasks, Geburtstage, Einkaufsliste) und die Termine
von Ultra Calendar für Claude erreichbar. In claude.ai als eigener Connector eingebunden, kann
Claude in jedem Chat Einträge lesen, anlegen, ändern und löschen – Notizen samt Anhängen (fertige
PDFs aus Markdown, Fotos, Dateien aus dem Netz).

Zugang nur über den geheimen Pfad: https://<host>/<WRAPPER_SECRET>/mcp
"""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass
from typing import Annotated, Callable

from datetime import datetime
from zoneinfo import ZoneInfo

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from . import __version__
from .inputs import AttachmentInput, to_file
from .notes import Note
from .opencloud import OpenCloud, OpenCloudError
from .service import KEEP, NotesService
from .birthdays import Birthday, age_on, next_date
from .event_tools import EVENT_INSTRUCTIONS, register as register_event_tools
from .shop import ShopItem
from .tasks import Task
from .upload import UploadGrants, upload_routes

log = logging.getLogger("familylist_wrapper")

INSTRUCTIONS = """\
Family List is the family's shared app (shopping list, tasks, birthdays, notes); Ultra Calendar is the
family's calendar app. These tools manage NOTES, TASKS, BIRTHDAYS, the SHOPPING LIST and calendar EVENTS.
All live in a shared OpenCloud space as Markdown and appear in the Android apps. A note is visible only
to the person who owns it; tasks, birthdays and the shopping list are visible to the whole family.

CHANGING AND DELETING: every entry can be changed (`update_…`) and deleted (`delete_…`). Look up the id
with the matching `list_…` tool first; never guess an id. Only the fields you pass change. Change the
existing entry instead of creating a second one. Delete only when the user clearly asks for it.

Use them when the user dictates something to keep ("schreib mir auf …", "merk dir …",
"leg eine Notiz an …") or gives a work order whose result should be filed
("erstelle eine Pro- und Kontra-Liste als PDF und leg sie als Notiz ab").

- Write note titles and text in the user's language (usually German). Markdown is fine in the text.
- For documents you write yourself, attach them with `pdf_markdown`: the server typesets a clean
  A4 PDF. Put the full content in the PDF and a short summary in the note text.
- `person` defaults to the wrapper's owner. Only set it when the user names someone else; valid
  names come from `list_family`.
- After creating a note, tell the user its title and attachment names briefly.
- `update_note` replaces the whole text: call `read_note` first and pass the complete new text. To only
  add something, use `append_to_note`.
- Files the user has (photos, PDFs, documents from their device or from this chat): do NOT
  base64 them unless they are tiny (a few KB) – tool arguments cannot carry large files. Instead call
  `attachment_upload_link` for the note and give the user the link; they pick the files in their
  browser (up to 50 MB each, link valid 24 h). Files you write yourself go in via `pdf_markdown`.

TASKS (to-dos, optionally with a reminder push at a given time):
- Use `create_task` for things to do ("erinner mich morgen um 18 Uhr an …", "Task für Anna: …").
- `assignees`: family members the task is for (names from `list_family`); empty = whole family.
  Only the assignees get the reminder; without assignees everyone does.
- `due`: reminder time in the family's local time (German time), format "YYYY-MM-DD HH:MM".
  Resolve relative dates ("morgen", "Freitag") yourself. Reminders for others need ≥ 10 minutes lead.
- Use a note instead when there is nothing to do, only something to keep.
- To move, reword or reassign a task use `update_task`; `complete_task` ticks it off.

BIRTHDAYS (shared family birthday calendar):
- Use `add_birthday` when the user dictates a birthday ("Omas Geburtstag ist am 14. März 1948").
  The year is optional; leave it out if unknown – never guess it.
- Reminders are automatic and fixed (day before 15:00, on the day 10:00, for everyone); don't
  create a task for them.

SHOPPING LIST (shared by the whole family):
- `add_shopping_items` for things to buy ("setz Milch und Eier auf die Einkaufsliste") – one entry per item,
  quantity in the text ("2 l Milch"). `update_shopping_item` with done=true ticks an item off.
""" + EVENT_INSTRUCTIONS


@dataclass(frozen=True)
class Config:
    opencloud_url: str
    user: str
    token: str
    space: str
    space_url: str
    owner: str
    secret: str
    port: int = 8000
    tz: str = "Europe/Berlin"
    public_url: str = "https://backup.winterkind.me/family-list"

    @staticmethod
    def from_env() -> "Config":
        def need(name: str) -> str:
            value = os.environ.get(name, "").strip()
            if not value:
                raise SystemExit(f"Umgebungsvariable {name} fehlt – siehe wrapper/.env.example")
            return value

        secret = need("WRAPPER_SECRET")
        if len(secret) < 24 or not secret.replace("-", "").replace("_", "").isalnum():
            raise SystemExit("WRAPPER_SECRET muss mindestens 24 Zeichen lang sein (nur Buchstaben, Ziffern, - und _). Tipp: openssl rand -hex 24")
        space = os.environ.get("OPENCLOUD_SPACE", "").strip()
        space_url = os.environ.get("OPENCLOUD_SPACE_URL", "").strip()
        if not space and not space_url:
            raise SystemExit("OPENCLOUD_SPACE (Name des Space) oder OPENCLOUD_SPACE_URL setzen.")
        return Config(
            opencloud_url=need("OPENCLOUD_URL"), user=need("OPENCLOUD_USER"), token=need("OPENCLOUD_TOKEN"),
            space=space, space_url=space_url, owner=os.environ.get("NOTE_OWNER", "").strip(), secret=secret,
            port=int(os.environ.get("PORT", "8000")),
            tz=os.environ.get("TZ", "").strip() or "Europe/Berlin",
            public_url=(os.environ.get("PUBLIC_URL", "").strip() or "https://backup.winterkind.me/family-list").rstrip("/"),
        )


def service_factory(config: Config) -> Callable[[], NotesService]:
    """Verbindet sich beim ersten Aufruf (so startet der Server auch, wenn OpenCloud gerade fehlt)."""
    lock = threading.Lock()
    cached: dict[str, NotesService] = {}

    def get() -> NotesService:
        with lock:
            if "s" not in cached:
                cloud = OpenCloud(config.opencloud_url, config.user, config.token)
                url = config.space_url or cloud.find_space(config.space).webdav_url
                zone = ZoneInfo(config.tz)
                # Ortszeit der Familie (der Server selbst läuft meist in UTC)
                cached["s"] = NotesService(cloud, url, config.owner, now=lambda: datetime.now(zone).replace(tzinfo=None))
            return cached["s"]

    return get


def _describe(n: Note, *, full: bool = False) -> str:
    lines = [f"[{n.id}] {n.title}" + (f" — {n.created:%d.%m.%Y %H:%M}" if n.created else "") + (f" (für {n.by})" if n.by else "")]
    if full and n.text:
        lines.append(n.text)
    elif n.text:
        first = n.text.strip().splitlines()[0]
        lines.append("  " + (first[:120] + ("…" if len(first) > 120 else "")))
    for a in n.attachments:
        lines.append(f"  📎 {a.name}  ({a.path})")
    return "\n".join(lines)


Person = Annotated[str | None, Field(description="Family member who owns the note (only they see it in the app). Default: the wrapper's owner.")]
Files = Annotated[list[AttachmentInput] | None, Field(description="Optional attachments (PDF from Markdown, base64 file, or URL).")]


Due = Annotated[str | None, Field(description="Reminder time, family's local time, 'YYYY-MM-DD HH:MM'. Omit for no reminder.")]
Names = Annotated[list[str] | None, Field(description="Family members the task is for (from list_family). Empty = whole family.")]


_WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


def _parse_due(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    v = value.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            d = datetime.strptime(v, fmt)
            return d.replace(hour=9, minute=0) if fmt == "%Y-%m-%d" else d
        except ValueError:
            continue
    raise OpenCloudError(f"Zeit „{value}“ nicht verstanden – Format: JJJJ-MM-TT HH:MM.")


def _describe_task(t: Task) -> str:
    parts = [f"[{t.id}] {'✓ ' if t.done else ''}{t.title}"]
    parts.append("für " + ", ".join(t.assignees) if t.assignees else "für alle")
    if t.due:
        parts.append(f"⏰ {t.due:%d.%m.%Y %H:%M}")
    line = " — ".join(parts)
    return line + ("\n  " + t.note.replace("\n", "\n  ") if t.note else "")


def _describe_birthday(b: Birthday, s: NotesService) -> str:
    nxt = next_date(b, s.now().date())
    age = age_on(b, nxt)
    return (f"{b.name}, {b.day:02d}.{b.month:02d}." + (str(b.year) if b.year else "")
            + f" – nächster Geburtstag {nxt:%d.%m.%Y}" + (f", wird {age}" if age is not None else "") + f". [{b.id}]")


def _describe_item(i: ShopItem) -> str:
    return f"[{i.id}] {'✓ ' if i.done else ''}{i.text}" + (f" (von {i.by})" if i.by else "")


def build_server(get_service: Callable[[], NotesService], grants: UploadGrants | None = None, public_url: str = "") -> MCPServer:
    mcp = MCPServer(name="Family List", instructions=INSTRUCTIONS, version=__version__)
    grants = grants or UploadGrants()

    async def run(fn):
        try:
            return await anyio.to_thread.run_sync(fn)
        except OpenCloudError as e:
            raise ToolError(str(e)) from e

    @mcp.tool(annotations=ToolAnnotations(title="Notiz anlegen", destructiveHint=False, idempotentHint=False))
    async def create_note(
        title: Annotated[str, Field(description="Short title, e.g. 'Pro und Kontra Nintendo Switch'.")],
        text: Annotated[str, Field(description="Note body in Markdown. May be empty if the attachments say it all.")] = "",
        person: Person = None,
        attachments: Files = None,
    ) -> str:
        """Create a new note in the Family List (optionally with attachments). Returns the note with its id."""
        def go() -> str:
            s = get_service()
            files = [to_file(a, now=s.now()) for a in (attachments or [])]
            note = s.create(title, text, person, files)
            return "Notiz angelegt:\n" + _describe(note)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Notiz ergänzen", destructiveHint=False, idempotentHint=False))
    async def append_to_note(
        note_id: Annotated[str, Field(description="Id of the note (from list_notes or create_note).")],
        text: Annotated[str, Field(description="Markdown text appended as a new paragraph. May be empty.")] = "",
        attachments: Files = None,
        person: Person = None,
    ) -> str:
        """Add text and/or attachments to an existing note."""
        def go() -> str:
            s = get_service()
            files = [to_file(a, now=s.now()) for a in (attachments or [])]
            return "Notiz ergänzt:\n" + _describe(s.append(note_id, text, person, files))
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Upload-Link für Anhänge", readOnlyHint=False, destructiveHint=False))
    async def attachment_upload_link(
        note_id: Annotated[str, Field(description="Id of the note the files should be attached to (create the note first if needed).")],
        person: Person = None,
    ) -> str:
        """Create a link where the user uploads files (photos, PDFs …) from their browser straight to a note.
        Use this for any file the user has – large files cannot be passed through tool arguments."""
        def go() -> str:
            note = get_service().find(note_id, person)
            token = grants.create(note.id, person, note.title)
            return (f"Upload-Link für „{note.title}“ (24 Stunden gültig, Dateien bis 50 MB):\n"
                    f"{public_url}/upload/{token}")
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Notizen auflisten", readOnlyHint=True))
    async def list_notes(person: Person = None) -> str:
        """List the notes of a family member, newest first, with id, date, first line and attachments."""
        def go() -> str:
            notes = get_service().notes_of(person)
            return "\n\n".join(_describe(n) for n in notes) if notes else "Keine Notizen."
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Notiz lesen", readOnlyHint=True))
    async def read_note(note_id: Annotated[str, Field(description="Id of the note.")], person: Person = None) -> str:
        """Read one note completely (full text and attachment list)."""
        return await run(lambda: _describe(get_service().find(note_id, person), full=True))

    @mcp.tool(annotations=ToolAnnotations(title="Notiz ändern", destructiveHint=True, idempotentHint=True))
    async def update_note(
        note_id: Annotated[str, Field(description="Id of the note (from list_notes).")],
        title: Annotated[str | None, Field(description="New title.")] = None,
        text: Annotated[str | None, Field(description="The complete new text in Markdown – replaces the old text. Read the note first.")] = None,
        remove_attachments: Annotated[list[str] | None, Field(
            description="Names of attachments to remove; their files are deleted. Only when the user clearly asks for it.")] = None,
        person: Person = None,
    ) -> str:
        """Change a note's title or text, or remove attachments. Only the fields you pass change.
        To only add text or files use append_to_note."""
        return await run(lambda: "Notiz geändert:\n" + _describe(get_service().update(
            note_id, person, title=title, text=text, remove_attachments=remove_attachments), full=True))

    @mcp.tool(annotations=ToolAnnotations(title="Notiz löschen", destructiveHint=True, idempotentHint=True))
    async def delete_note(note_id: Annotated[str, Field(description="Id of the note to delete.")], person: Person = None) -> str:
        """Delete a note and its attachments. Only do this when the user clearly asks for it."""
        return await run(lambda: "Gelöscht: " + get_service().delete(note_id, person).title)

    @mcp.tool(annotations=ToolAnnotations(title="Task anlegen", destructiveHint=False, idempotentHint=False))
    async def create_task(
        title: Annotated[str, Field(description="What to do, short, e.g. 'Müll rausbringen'.")],
        assignees: Names = None,
        due: Due = None,
        note: Annotated[str, Field(description="Optional details, shown under the task.")] = "",
    ) -> str:
        """Create a task in the Family List (optionally assigned to family members, optionally with a reminder push)."""
        def go() -> str:
            task = get_service().create_task(title, note, assignees, _parse_due(due))
            return "Task angelegt:\n" + _describe_task(task)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Tasks auflisten", readOnlyHint=True))
    async def list_tasks(
        assignee: Annotated[str | None, Field(description="Only tasks for this person (plus tasks for everyone).")] = None,
        include_done: Annotated[bool, Field(description="Also list completed tasks.")] = False,
    ) -> str:
        """List the family's tasks: open ones by default, the next reminder first."""
        def go() -> str:
            tasks = get_service().tasks()
            if assignee:
                who = assignee.strip().lower()
                tasks = [t for t in tasks if not t.assignees or any(a.lower() == who for a in t.assignees)]
            if not include_done:
                tasks = [t for t in tasks if not t.done]
            tasks.sort(key=lambda t: (t.done, t.due or datetime.max))
            return "\n".join(_describe_task(t) for t in tasks) if tasks else "Keine Tasks."
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Task erledigt", destructiveHint=False, idempotentHint=True))
    async def complete_task(task_id: Annotated[str, Field(description="Id of the task (from list_tasks or create_task).")]) -> str:
        """Mark a task as done."""
        return await run(lambda: "Erledigt: " + get_service().complete_task(task_id).title)

    @mcp.tool(annotations=ToolAnnotations(title="Task ändern", destructiveHint=True, idempotentHint=True))
    async def update_task(
        task_id: Annotated[str, Field(description="Id of the task (from list_tasks or create_task).")],
        title: Annotated[str | None, Field(description="New title.")] = None,
        assignees: Annotated[list[str] | None, Field(
            description="Replaces all assigned family members (names from list_family). [] = whole family.")] = None,
        due: Annotated[str | None, Field(
            description="New reminder time, family's local time, 'YYYY-MM-DD HH:MM'. '' removes the reminder.")] = None,
        note: Annotated[str | None, Field(description="New details, replaces the old ones; '' removes them.")] = None,
        done: Annotated[bool | None, Field(description="true = done, false = open again.")] = None,
    ) -> str:
        """Change a task. Only the fields you pass change; everything else stays."""
        return await run(lambda: "Task geändert:\n" + _describe_task(get_service().update_task(
            task_id, title=title, note=note, assignees=assignees, due=KEEP if due is None else _parse_due(due), done=done)))

    @mcp.tool(annotations=ToolAnnotations(title="Task löschen", destructiveHint=True, idempotentHint=False))
    async def delete_task(task_id: Annotated[str, Field(description="Id of the task (from list_tasks or create_task).")]) -> str:
        """Delete a task for the whole family. Only do this when the user clearly asks for it; use complete_task when it is done."""
        return await run(lambda: "Task gelöscht: " + get_service().delete_task(task_id).title)

    @mcp.tool(annotations=ToolAnnotations(title="Geburtstag eintragen", destructiveHint=False, idempotentHint=True))
    async def add_birthday(
        name: Annotated[str, Field(description="Whose birthday, as the family calls them, e.g. 'Oma Erna'.")],
        day: Annotated[int, Field(description="Day of month, 1–31.")],
        month: Annotated[int, Field(description="Month, 1–12.")],
        year: Annotated[int | None, Field(description="Year of birth if known; omit if unknown.")] = None,
    ) -> str:
        """Add a birthday to the family birthday calendar. Everyone gets reminded automatically."""
        def go() -> str:
            s = get_service()
            b = s.add_birthday(name, day, month, year)
            return "Eingetragen: " + _describe_birthday(b, s)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Geburtstag ändern", destructiveHint=True, idempotentHint=True))
    async def update_birthday(
        birthday_id: Annotated[str, Field(description="Id of the birthday (from list_birthdays).")],
        name: Annotated[str | None, Field(description="New name.")] = None,
        day: Annotated[int | None, Field(description="New day of month, 1–31.")] = None,
        month: Annotated[int | None, Field(description="New month, 1–12.")] = None,
        year: Annotated[int | None, Field(description="New year of birth; 0 = unknown (removes the year).")] = None,
    ) -> str:
        """Change a birthday. Only the fields you pass change; everything else stays."""
        def go() -> str:
            s = get_service()
            b = s.update_birthday(birthday_id, name=name, day=day, month=month, year=KEEP if year is None else year or None)
            return "Geändert: " + _describe_birthday(b, s)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Geburtstag löschen", destructiveHint=True, idempotentHint=False))
    async def delete_birthday(birthday_id: Annotated[str, Field(description="Id of the birthday (from list_birthdays).")]) -> str:
        """Delete a birthday from the family birthday calendar. Only do this when the user clearly asks for it."""
        return await run(lambda: "Geburtstag gelöscht: " + get_service().delete_birthday(birthday_id).name)

    @mcp.tool(annotations=ToolAnnotations(title="Geburtstage", readOnlyHint=True))
    async def list_birthdays(
        count: Annotated[int, Field(description="How many upcoming birthdays to list (0 = all).")] = 10,
    ) -> str:
        """List upcoming birthdays from the family calendar with their ids, the next one first, with age if the year is known."""
        def go() -> str:
            s = get_service()
            today = s.now().date()
            items = sorted(s.birthdays(), key=lambda b: (next_date(b, today) - today).days)
            if count > 0:
                items = items[:count]
            lines = []
            for b in items:
                nxt = next_date(b, today)
                days = (nxt - today).days
                when = "heute" if days == 0 else "morgen" if days == 1 else f"in {days} Tagen"
                age = age_on(b, nxt)
                lines.append(f"{nxt:%d.%m.%Y} ({_WEEKDAYS[nxt.weekday()]}) – {b.name}" + (f", wird {age}" if age is not None else "") + f" – {when} [{b.id}]")
            return "\n".join(lines) if lines else "Noch keine Geburtstage eingetragen."
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Einkaufsliste", readOnlyHint=True))
    async def list_shopping_items(
        include_done: Annotated[bool, Field(description="Also list items that are already ticked off.")] = False,
    ) -> str:
        """List the family's shopping list with ids (open items by default)."""
        def go() -> str:
            items = [i for i in get_service().shopping() if include_done or not i.done]
            return "\n".join(_describe_item(i) for i in sorted(items, key=lambda i: i.done)) if items else "Die Einkaufsliste ist leer."
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Auf die Einkaufsliste", destructiveHint=False, idempotentHint=True))
    async def add_shopping_items(
        items: Annotated[list[str], Field(description="One entry per item, with quantity if known, e.g. ['2 l Milch', 'Eier'].")],
    ) -> str:
        """Add items to the family's shopping list. Items that are already open on the list are not added twice."""
        def go() -> str:
            added, known = get_service().add_shopping(items)
            lines = ["Auf der Einkaufsliste:"] + [_describe_item(i) for i in added] if added else []
            if known:
                lines.append("Stand schon drauf: " + ", ".join(i.text for i in known))
            return "\n".join(lines)
        return await run(go)

    @mcp.tool(annotations=ToolAnnotations(title="Einkaufseintrag ändern", destructiveHint=True, idempotentHint=True))
    async def update_shopping_item(
        item_id: Annotated[str, Field(description="Id of the item (from list_shopping_items).")],
        text: Annotated[str | None, Field(description="New text.")] = None,
        done: Annotated[bool | None, Field(description="true = bought (ticked off), false = open again.")] = None,
    ) -> str:
        """Change an item on the shopping list or tick it off. Only the fields you pass change."""
        return await run(lambda: "Geändert: " + _describe_item(get_service().update_shopping(item_id, text=text, done=done)))

    @mcp.tool(annotations=ToolAnnotations(title="Von der Einkaufsliste löschen", destructiveHint=True, idempotentHint=False))
    async def delete_shopping_items(
        item_ids: Annotated[list[str], Field(description="Ids of the items to delete (from list_shopping_items).")],
    ) -> str:
        """Delete items from the shopping list. Only do this when the user clearly asks for it; tick bought items off instead."""
        return await run(lambda: "Gelöscht: " + ", ".join(i.text for i in get_service().delete_shopping(item_ids)))

    register_event_tools(mcp, run, get_service)

    @mcp.tool(annotations=ToolAnnotations(title="Familie", readOnlyHint=True))
    async def list_family() -> str:
        """Names of the family members (valid values for `person`, `assignees` and `persons`) and the default owner."""
        def go() -> str:
            s = get_service()
            names = s.family()
            owner = f"\nStandard-Person: {s.default_person}" if s.default_person else ""
            return ("Familie: " + ", ".join(names) if names else "Familie.md ist noch leer.") + owner
        return await run(go)

    return mcp


def build_app(config: Config, get_service: Callable[[], NotesService] | None = None) -> Starlette:
    service = get_service or service_factory(config)
    grants = UploadGrants()
    mcp = build_server(service, grants, config.public_url)
    app = mcp.streamable_http_app(
        streamable_http_path=f"/{config.secret}/mcp",
        stateless_http=True,
        json_response=True,
        # PDFs und Fotos als Base64 brauchen mehr als die üblichen 4 MB
        max_request_body_size=40 * 1024 * 1024,
        # Zugang regelt der geheime Pfad; hinter dem Reverse Proxy kommt der öffentliche Host an
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host="0.0.0.0",
    )

    async def health(_: Request) -> PlainTextResponse:
        return PlainTextResponse(f"ok {__version__}")

    async def no_stream(_: Request) -> PlainTextResponse:
        # Kein Ereignis-Strom per GET (zustandslos, Antworten kommen direkt auf den POST).
        # Ohne das würde GET mit 200 antworten und offen bleiben – Claudes Prüfung beim
        # Einrichten des Connectors liest das als „Anmeldung nötig“.
        return PlainTextResponse("Method Not Allowed", status_code=405, headers={"Allow": "POST, DELETE"})

    # vor die MCP-Route, damit GET hier landet; POST geht weiter an MCP
    app.router.routes.insert(0, Route(f"/{config.secret}/mcp", no_stream, methods=["GET"]))
    app.router.routes.append(Route("/health", health))
    app.router.routes.extend(upload_routes(grants, service, config.tz))
    return app


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = Config.from_env()
    log.info("Family List Wrapper %s – MCP-Endpunkt: /<WRAPPER_SECRET>/mcp, Port %s", __version__, config.port)
    # access_log aus: die Zugriffszeilen enthielten das Geheimnis aus dem Pfad
    uvicorn.run(build_app(config), host="0.0.0.0", port=config.port, access_log=False, proxy_headers=True, forwarded_allow_ips="*")
