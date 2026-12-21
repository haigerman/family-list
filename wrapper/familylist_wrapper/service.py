"""
Was der Wrapper mit dem Space tut: Notizen (samt Anhängen), Tasks, Geburtstage und Einkaufsliste
lesen, anlegen, ändern und löschen. Termine stehen in event_service.py.

Geschrieben wird wie in der App (data/Sync.kt): neuesten Stand holen, nur die eigene Änderung
anwenden, mit ETag-Prüfung speichern – kommt jemand dazwischen, neu lesen und wiederholen.
So gehen weder Notizen aus der App noch gleichzeitige Änderungen verloren.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Callable

from .notes import (
    ATTACHMENT_FOLDER, FILE, Attachment, Note, _head, _one_line, folder_name, link_path, new_id, note_folders, parse_notes,
    safe_file_name, with_title_fallback, write_notes,
)
from .opencloud import Conflict, OpenCloud, OpenCloudError, split_path
from .event_service import EventService
from .shop import FILE as SHOP_FILE
from .shop import ShopItem, parse_shop, write_shop
from .birthdays import FILE as BIRTHDAYS_FILE
from .birthdays import Birthday, parse_birthdays, valid, write_birthdays
from .tasks import FILE as TASKS_FILE
from .tasks import Task, parse_tasks, write_tasks

# so viel Vorlauf braucht eine Erinnerung für andere – wie in der App (TaskEditor, MIN_LEAD_MINUTES)
MIN_LEAD = timedelta(minutes=10)

FAMILY_FILE = "Familie.md"

# „nicht angegeben“ dort, wo None selbst ein Wert ist (keine Erinnerung, kein Geburtsjahr)
KEEP: Any = object()


@dataclass(frozen=True)
class FileInput:
    """Ein Anhang, der hochgeladen werden soll."""
    name: str
    data: bytes
    content_type: str


class NotesService:
    def __init__(self, cloud: OpenCloud, space_url: str, default_person: str, *, now: Callable[[], datetime] = datetime.now):
        self.cloud = cloud
        self.space_url = space_url
        self.default_person = default_person.strip()
        self.now = now
        self.calendar = EventService(self)

    # ------------------------------------------------------------ Lesen

    def family(self) -> list[str]:
        """Die Namen aus Familie.md (dort trägt sich jeder ein, der die App eingerichtet hat)."""
        return [name for _, name in self.members()]

    def members(self) -> list[tuple[str, str]]:
        """Kennung und Name aus Familie.md; Kinder erkennt man an der Kennung „kind-…“."""
        text, _ = self.cloud.read(self.space_url, FAMILY_FILE)
        members = []
        for line in (text or "").splitlines():
            m = re.match(r"^ ?[-*+]\s+(.*)$", line.rstrip())
            if not m:
                continue
            name = re.sub(r"<!--.*?-->", "", m.group(1))
            name = re.sub(r"\s*\(#[0-9a-fA-F]{6}\)\s*$", "", name.strip()).strip()
            if name:
                members.append((_head(m.group(1))[1].get("id", ""), name))
        return members

    def notes(self) -> list[Note]:
        text, _ = self.cloud.read(self.space_url, FILE)
        return parse_notes(text or "")

    def notes_of(self, person: str | None) -> list[Note]:
        who = self.person(person)
        mine = [n for n in self.notes() if n.visible_for(who)]
        return sorted(mine, key=lambda n: n.created or datetime.min, reverse=True)

    def find(self, note_id: str, person: str | None = None) -> Note:
        for n in self.notes_of(person):
            if n.id == note_id.strip():
                return n
        raise OpenCloudError(f"Keine Notiz mit der Kennung „{note_id}“ gefunden (für {self.person(person)}).")

    def person(self, person: str | None) -> str:
        """Für wen die Notiz ist – sie erscheint in der App nur bei dieser Person."""
        who = (person or self.default_person).strip()
        if not who:
            raise OpenCloudError("Keine Person angegeben, und im Wrapper ist keine Standard-Person (NOTE_OWNER) eingestellt.")
        family = self.family()
        for name in family:
            if name.lower() == who.lower():
                return name
        if family:
            raise OpenCloudError(f"„{who}“ steht nicht in der Familienliste. Möglich: {', '.join(family)}.")
        return who

    # ------------------------------------------------------------ Ändern

    def create(self, title: str, text: str, person: str | None, files: list[FileInput]) -> Note:
        who = self.person(person)
        created = self.now().replace(second=0, microsecond=0)
        clean_title = with_title_fallback(title, text)
        folder = self._new_folder(clean_title, created) if files else None
        attachments = self._upload(folder, files) if folder else []
        note = Note(
            id=new_id(), title=clean_title, text=text.strip("\n"), by=who,
            created=created, attachments=tuple(attachments),
        )
        try:
            self._change(lambda notes: notes + [note])
        except Exception:
            if folder:
                self._remove_folder(folder)
            raise
        return note

    def append(self, note_id: str, text: str, person: str | None, files: list[FileInput]) -> Note:
        current = self.find(note_id, person)
        # gleicher Ordner wie die bisherigen Anhänge; hat die Notiz noch keine, einen neuen anlegen
        folders = sorted(note_folders(current))
        folder = folders[0] if folders else (self._new_folder(current.title, current.created or self.now()) if files else None)
        attachments = self._upload(folder, files) if folder and files else []
        result: dict[str, Note] = {}

        def change(notes: list[Note]) -> list[Note]:
            out = []
            for n in notes:
                if n.id == current.id:
                    body = n.text.rstrip("\n")
                    if text.strip():
                        body = (body + "\n\n" + text.strip("\n")) if body else text.strip("\n")
                    n = replace(n, text=body, attachments=n.attachments + tuple(attachments))
                    result["note"] = n
                out.append(n)
            if "note" not in result:
                raise OpenCloudError("Die Notiz wurde inzwischen gelöscht.")
            return out

        try:
            self._change(change)
        except Exception:
            for a in attachments:
                self.cloud.delete(self.space_url, a.path)
            raise
        return result["note"]

    def update(self, note_id: str, person: str | None, *, title: str | None = None, text: str | None = None,
               remove_attachments: list[str] | None = None) -> Note:
        """Titel und/oder Text ersetzen, Anhänge entfernen; Ersteller, Datum und übrige Anhänge bleiben."""
        if title is None and text is None and not remove_attachments:
            raise OpenCloudError("Es ist nichts angegeben, was sich an der Notiz ändern soll.")
        current = self.find(note_id, person)
        unwanted = {name.strip() for name in remove_attachments or []}
        unknown = unwanted - {a.name for a in current.attachments}
        if unknown:
            have = ", ".join(a.name for a in current.attachments) or "keine"
            raise OpenCloudError(f"Anhang nicht gefunden: {', '.join(sorted(unknown))}. Vorhanden: {have}.")
        result: dict[str, Note] = {}
        removed: list[Attachment] = []
        remaining: list[Note] = []

        def change(notes: list[Note]) -> list[Note]:
            result.clear()
            remaining.clear()
            for n in notes:
                if n.id == current.id:
                    removed[:] = [a for a in n.attachments if a.name in unwanted]
                    body = n.text if text is None else text.strip("\n")
                    n = result["note"] = replace(
                        n, title=n.title if title is None else with_title_fallback(title, body), text=body,
                        attachments=tuple(a for a in n.attachments if a.name not in unwanted),
                    )
                remaining.append(n)
            if not result:
                raise OpenCloudError("Die Notiz wurde inzwischen gelöscht.")
            return list(remaining)

        self._change(change)
        # wie in der App: entfernte Dateien im Space löschen – außer eine andere Notiz verweist noch darauf
        still_used = {tuple(split_path(a.path)) for n in remaining for a in n.attachments}
        for a in removed:
            parts = split_path(a.path)
            if len(parts) >= 2 and parts[0] == ATTACHMENT_FOLDER and tuple(parts) not in still_used:
                self.cloud.delete(self.space_url, a.path)
        return result["note"]

    def delete(self, note_id: str, person: str | None) -> Note:
        current = self.find(note_id, person)
        remaining: list[Note] = []

        def change(notes: list[Note]) -> list[Note]:
            remaining[:] = [n for n in notes if n.id != current.id]
            return remaining

        self._change(change)
        # Anhang-Ordner nur löschen, wenn keine andere Notiz darauf verweist
        still_used = set().union(*(note_folders(n) for n in remaining)) if remaining else set()
        for folder in note_folders(current) - still_used:
            self._remove_folder(folder)
        self._remove_folder(f"{ATTACHMENT_FOLDER}/{current.id}")  # Ordner aus Version 1.0
        return current

    # ------------------------------------------------------------

    def _new_folder(self, title: str, created: datetime) -> str:
        """Freier, sprechender Ordner: „Anhänge/2026-12-03 Titel“, sonst „… (2)“, „… (3)“."""
        base = f"{ATTACHMENT_FOLDER}/{folder_name(title, created)}"
        for n in range(1, 100):
            candidate = base if n == 1 else f"{base} ({n})"
            if not self.cloud.exists(self.space_url, candidate):
                return candidate
        raise OpenCloudError("Kein freier Ordnername für die Anhänge gefunden.")

    def _upload(self, folder: str, files: list[FileInput]) -> list[Attachment]:
        done: list[Attachment] = []
        try:
            for f in files:
                path = self.cloud.upload(self.space_url, folder, safe_file_name(f.name), f.data, f.content_type)
                done.append(Attachment(path.rsplit("/", 1)[-1], link_path(path)))
        except Exception:
            for a in done:
                self.cloud.delete(self.space_url, a.path)
            raise
        return done

    def _remove_folder(self, folder: str) -> None:
        # nur ein Ordner direkt unter „Anhänge“ – nie etwas anderes im Space
        parts = split_path(folder)
        if len(parts) == 2 and parts[0] == ATTACHMENT_FOLDER:
            try:
                self.cloud.delete(self.space_url, "/".join(parts))
            except OpenCloudError:
                pass

    # ------------------------------------------------------------ Tasks

    def tasks(self) -> list[Task]:
        text, _ = self.cloud.read(self.space_url, TASKS_FILE)
        return parse_tasks(text or "")

    def assignees(self, names: list[str] | None) -> tuple[str, ...]:
        """Namen wie in Familie.md (Groß-/Kleinschreibung angeglichen); leer heißt: alle."""
        if not names:
            return ()
        family = self.family()
        out: list[str] = []
        for raw in names:
            who = raw.strip()
            match = next((n for n in family if n.lower() == who.lower()), None)
            if match is None and family:
                raise OpenCloudError(f"„{who}“ steht nicht in der Familienliste. Möglich: {', '.join(family)}.")
            name = match or who
            if name and name not in out:
                out.append(name)
        return tuple(out)

    def create_task(self, title: str, note: str, assignees: list[str] | None, due: datetime | None) -> Task:
        title = re.sub(r"\s+", " ", title).strip()
        if not title:
            raise OpenCloudError("Ein Task braucht einen Titel.")
        who = self.assignees(assignees)
        by = self.default_person or ""
        if due is not None:
            due = self._check_due(due, who)
        task = Task(new_id(), title, False, who, due, note.strip(), by)
        self._change_tasks(lambda tasks: tasks + [task])
        return task

    def _check_due(self, due: datetime, who: tuple[str, ...]) -> datetime:
        """Eine neue Erinnerungszeit: in der Zukunft und, wenn andere erinnert werden, mit etwas Vorlauf."""
        due = due.replace(second=0, microsecond=0)
        if due <= self.now():
            raise OpenCloudError(f"Die Erinnerungszeit {due:%d.%m.%Y %H:%M} liegt in der Vergangenheit.")
        others = [n for n in who if n.lower() != self.default_person.lower()] if who else ["alle"]
        if others and due < self.now() + MIN_LEAD:
            raise OpenCloudError(
                f"Die Erinnerung ({due:%d.%m.%Y %H:%M}) muss mindestens 10 Minuten in der Zukunft liegen – "
                "so lange kann es dauern, bis der Task auf den Handys der anderen ankommt."
            )
        return due

    def update_task(self, task_id: str, *, title: str | None = None, note: str | None = None, assignees: list[str] | None = None,
                    due: datetime | None = KEEP, done: bool | None = None) -> Task:
        """Ändert nur, was angegeben ist; due=None nimmt die Erinnerung weg, assignees=[] heißt wieder „für alle“."""
        if title is None and note is None and assignees is None and due is KEEP and done is None:
            raise OpenCloudError("Es ist nichts angegeben, was sich am Task ändern soll.")
        if title is not None:
            title = _one_line(title)
            if not title:
                raise OpenCloudError("Ein Task braucht einen Titel.")
            back = parse_tasks(write_tasks([Task("x", title)]))
            if [(t.title, t.assignees, t.due) for t in back] != [(title, (), None)]:
                raise OpenCloudError("Im Titel darf kein „@Name“ und keine „⏰ Zeit“ stehen – Personen und Erinnerung bitte getrennt angeben.")
        who = self.assignees(assignees) if assignees is not None else None

        def patch(t: Task) -> Task:
            new_who = t.assignees if who is None else who
            return replace(
                t, title=t.title if title is None else title, note=t.note if note is None else note.strip(), assignees=new_who,
                due=t.due if due is KEEP else None if due is None else self._check_due(due, new_who),
                done=t.done if done is None else done,
            )

        return self._patch_task(task_id, patch)

    def complete_task(self, task_id: str) -> Task:
        return self._patch_task(task_id, lambda t: replace(t, done=True))

    def delete_task(self, task_id: str) -> Task:
        return self._delete(TASKS_FILE, parse_tasks, write_tasks, [task_id], "Task")[0]

    def _patch_task(self, task_id: str, patch: Callable[[Task], Task]) -> Task:
        return self._patch(TASKS_FILE, parse_tasks, write_tasks, task_id, patch, "Task")

    # ------------------------------------------------------------ Geburtstage

    def birthdays(self) -> list[Birthday]:
        text, _ = self.cloud.read(self.space_url, BIRTHDAYS_FILE)
        return parse_birthdays(text or "")

    def add_birthday(self, name: str, day: int, month: int, year: int | None) -> Birthday:
        """Wie „＋ Geburtstag“ in der App; Erinnerungen (Vortag 15:00, Tag 10:00) stellt die App selbst."""
        entry = self._check_birthday(Birthday(new_id(), name, month, day, year, self.default_person))

        def change(items: list[Birthday]) -> list[Birthday]:
            self._no_double(items, entry)
            return items + [entry]

        self._change_file(BIRTHDAYS_FILE, lambda text: write_birthdays(change(parse_birthdays(text))))
        return entry

    def update_birthday(self, birthday_id: str, *, name: str | None = None, day: int | None = None, month: int | None = None,
                        year: int | None = KEEP) -> Birthday:
        """Ändert nur, was angegeben ist; year=None heißt: Geburtsjahr unbekannt."""
        if name is None and day is None and month is None and year is KEEP:
            raise OpenCloudError("Es ist nichts angegeben, was sich am Geburtstag ändern soll.")

        def patch(b: Birthday) -> Birthday:
            return self._check_birthday(replace(
                b, name=b.name if name is None else name, day=b.day if day is None else day,
                month=b.month if month is None else month, year=b.year if year is KEEP else year,
            ))

        return self._patch(BIRTHDAYS_FILE, parse_birthdays, write_birthdays, birthday_id, patch, "Geburtstag", self._no_double)

    def delete_birthday(self, birthday_id: str) -> Birthday:
        return self._delete(BIRTHDAYS_FILE, parse_birthdays, write_birthdays, [birthday_id], "Geburtstag")[0]

    def _check_birthday(self, b: Birthday) -> Birthday:
        name = re.sub(r"\s+", " ", b.name.replace("<!--", "").replace("-->", "")).strip()[:40]
        if not name:
            raise OpenCloudError("Ein Geburtstag braucht einen Namen.")
        today = self.now().date()
        if b.year is not None and not 1900 <= b.year <= today.year:
            raise OpenCloudError(f"Das Jahr {b.year} passt nicht (1900 bis {today.year}).")
        if not valid(b.day, b.month, b.year):
            raise OpenCloudError(f"Den {b.day}.{b.month}.{b.year or ''} gibt es nicht.")
        if b.year is not None and (b.year, b.month, b.day) > (today.year, today.month, today.day):
            raise OpenCloudError("Der Geburtstag liegt in der Zukunft.")
        return replace(b, name=name)

    @staticmethod
    def _no_double(items: list[Birthday], entry: Birthday) -> None:
        for b in items:
            if b.id != entry.id and b.name.lower() == entry.name.lower():
                when = f"{b.day:02d}.{b.month:02d}." + (str(b.year) if b.year else "")
                raise OpenCloudError(f"{b.name} steht schon im Kalender ({when}, Kennung {b.id}) – zum Ändern update_birthday verwenden.")

    # ------------------------------------------------------------ Einkaufsliste

    def shopping(self) -> list[ShopItem]:
        text, _ = self.cloud.read(self.space_url, SHOP_FILE)
        return parse_shop(text or "")

    def add_shopping(self, texts: list[str]) -> tuple[list[ShopItem], list[ShopItem]]:
        """Neue Einträge – und die, die schon offen auf der Liste standen und nicht doppelt dazukommen."""
        wanted = [t for t in map(_one_line, texts) if t]
        if not wanted:
            raise OpenCloudError("Es ist nichts angegeben, was auf die Einkaufsliste soll.")
        added: list[ShopItem] = []
        known: list[ShopItem] = []

        def change(items: list[ShopItem]) -> list[ShopItem]:
            added.clear()
            known.clear()
            waiting = {i.text.lower(): i for i in items if not i.done}
            for text in wanted:
                if text.lower() in waiting:
                    known.append(waiting[text.lower()])
                    continue
                item = waiting[text.lower()] = ShopItem(new_id(), text, False, self.default_person)
                added.append(item)
            return items + added

        self._change_file(SHOP_FILE, lambda text: write_shop(change(parse_shop(text))))
        return list(added), [i for i in known if i not in added]

    def update_shopping(self, item_id: str, *, text: str | None = None, done: bool | None = None) -> ShopItem:
        if text is None and done is None:
            raise OpenCloudError("Es ist nichts angegeben, was sich am Eintrag ändern soll.")
        new_text = None if text is None else _one_line(text)
        if new_text == "":
            raise OpenCloudError("Der Eintrag braucht einen Text – zum Entfernen delete_shopping_items verwenden.")
        return self._patch(SHOP_FILE, parse_shop, write_shop, item_id, lambda i: replace(
            i, text=i.text if new_text is None else new_text, done=i.done if done is None else done), "Eintrag")

    def delete_shopping(self, item_ids: list[str]) -> list[ShopItem]:
        return self._delete(SHOP_FILE, parse_shop, write_shop, item_ids, "Eintrag")

    # ------------------------------------------------------------ Schreiben mit ETag-Prüfung

    def _change(self, mutate: Callable[[list[Note]], list[Note]]) -> None:
        self._change_file(FILE, lambda text: write_notes(mutate(parse_notes(text))))

    def _change_tasks(self, mutate: Callable[[list[Task]], list[Task]]) -> None:
        self._change_file(TASKS_FILE, lambda text: write_tasks(mutate(parse_tasks(text))))

    def _patch(self, file: str, parse: Callable[[str], list], write: Callable[[list], str], item_id: str,
               patch: Callable[[Any], Any], kind: str, check: Callable[[list, Any], None] | None = None) -> Any:
        """Einen Eintrag auf dem neuesten Stand der Datei ändern."""
        result: list[Any] = []

        def render(text: str) -> str:
            result.clear()
            items = parse(text)
            out = []
            for i in items:
                if i.id == item_id.strip():
                    i = patch(i)
                    result.append(i)
                out.append(i)
            if not result:
                raise OpenCloudError(f"Kein {kind} mit der Kennung „{item_id}“ gefunden.")
            if check:
                check(items, result[0])
            return write(out)

        self._change_file(file, render)
        return result[0]

    def _delete(self, file: str, parse: Callable[[str], list], write: Callable[[list], str], item_ids: list[str], kind: str) -> list:
        """Einträge löschen; fehlt einer, bleibt die Datei unverändert."""
        wanted = {i.strip() for i in item_ids if i.strip()}
        if not wanted:
            raise OpenCloudError("Keine Kennung angegeben.")
        gone: list[Any] = []

        def render(text: str) -> str:
            items = parse(text)
            gone[:] = [i for i in items if i.id in wanted]
            missing = wanted - {i.id for i in gone}
            if missing:
                raise OpenCloudError(f"Kein {kind} mit der Kennung „{'“, „'.join(sorted(missing))}“ gefunden.")
            return write([i for i in items if i.id not in wanted])

        self._change_file(file, render)
        return gone

    def _change_file(self, name: str, render: Callable[[str], str]) -> None:
        for _ in range(5):
            text, etag = self.cloud.read(self.space_url, name)
            new_text = render(text or "")
            if new_text == text:
                return
            try:
                self.cloud.write(self.space_url, name, new_text, etag, create=text is None)
                return
            except Conflict:
                continue
        raise OpenCloudError(f"{name} wird gerade von zu vielen gleichzeitig geändert – bitte gleich noch einmal versuchen.")
