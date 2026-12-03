"""
Was der Wrapper mit dem Space tut: Notizen lesen, anlegen, ergänzen, löschen und Anhänge ablegen.

Geschrieben wird wie in der App (data/Sync.kt): neuesten Stand holen, nur die eigene Änderung
anwenden, mit ETag-Prüfung speichern – kommt jemand dazwischen, neu lesen und wiederholen.
So gehen weder Notizen aus der App noch gleichzeitige Änderungen verloren.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Callable

from .notes import (
    ATTACHMENT_FOLDER, FILE, Attachment, Note, folder_name, link_path, new_id, note_folders, parse_notes,
    safe_file_name, with_title_fallback, write_notes,
)
from .opencloud import Conflict, OpenCloud, OpenCloudError, split_path
from .birthdays import FILE as BIRTHDAYS_FILE
from .birthdays import Birthday, parse_birthdays, valid, write_birthdays
from .tasks import FILE as TASKS_FILE
from .tasks import Task, parse_tasks, write_tasks

# so viel Vorlauf braucht eine Erinnerung für andere – wie in der App (TaskEditor, MIN_LEAD_MINUTES)
MIN_LEAD = timedelta(minutes=10)

FAMILY_FILE = "Familie.md"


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

    # ------------------------------------------------------------ Lesen

    def family(self) -> list[str]:
        """Die Namen aus Familie.md (dort trägt sich jeder ein, der die App eingerichtet hat)."""
        text, _ = self.cloud.read(self.space_url, FAMILY_FILE)
        names = []
        for line in (text or "").splitlines():
            m = re.match(r"^ ?[-*+]\s+(.*)$", line.rstrip())
            if not m:
                continue
            name = re.sub(r"<!--.*?-->", "", m.group(1))
            name = re.sub(r"\s*\(#[0-9a-fA-F]{6}\)\s*$", "", name.strip()).strip()
            if name:
                names.append(name)
        return names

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
            due = due.replace(second=0, microsecond=0)
            if due <= self.now():
                raise OpenCloudError(f"Die Erinnerungszeit {due:%d.%m.%Y %H:%M} liegt in der Vergangenheit.")
            others = [n for n in who if n.lower() != by.lower()] if who else ["alle"]
            if others and due < self.now() + MIN_LEAD:
                raise OpenCloudError(
                    f"Die Erinnerung ({due:%d.%m.%Y %H:%M}) muss mindestens 10 Minuten in der Zukunft liegen – "
                    "so lange kann es dauern, bis der Task auf den Handys der anderen ankommt."
                )
        task = Task(new_id(), title, False, who, due, note.strip(), by)
        self._change_tasks(lambda tasks: tasks + [task])
        return task

    def complete_task(self, task_id: str) -> Task:
        result: dict[str, Task] = {}

        def change(tasks: list[Task]) -> list[Task]:
            out = []
            for t in tasks:
                if t.id == task_id.strip():
                    t = replace(t, done=True)
                    result["task"] = t
                out.append(t)
            if "task" not in result:
                raise OpenCloudError(f"Kein Task mit der Kennung „{task_id}“ gefunden.")
            return out

        self._change_tasks(change)
        return result["task"]

    # ------------------------------------------------------------ Geburtstage

    def birthdays(self) -> list[Birthday]:
        text, _ = self.cloud.read(self.space_url, BIRTHDAYS_FILE)
        return parse_birthdays(text or "")

    def add_birthday(self, name: str, day: int, month: int, year: int | None) -> Birthday:
        """Wie „＋ Geburtstag“ in der App; Erinnerungen (Vortag 15:00, Tag 10:00) stellt die App selbst."""
        name = re.sub(r"\s+", " ", name.replace("<!--", "").replace("-->", "")).strip()[:40]
        if not name:
            raise OpenCloudError("Ein Geburtstag braucht einen Namen.")
        today = self.now().date()
        if year is not None and not 1900 <= year <= today.year:
            raise OpenCloudError(f"Das Jahr {year} passt nicht (1900 bis {today.year}).")
        if not valid(day, month, year):
            raise OpenCloudError(f"Den {day}.{month}.{year or ''} gibt es nicht.")
        if year is not None and (year, month, day) > (today.year, today.month, today.day):
            raise OpenCloudError("Der Geburtstag liegt in der Zukunft.")
        entry = Birthday(new_id(), name, month, day, year, self.default_person)

        def change(items: list[Birthday]) -> list[Birthday]:
            for b in items:
                if b.name.lower() == name.lower():
                    when = f"{b.day:02d}.{b.month:02d}." + (str(b.year) if b.year else "")
                    raise OpenCloudError(f"{b.name} steht schon im Kalender ({when}). Ändern geht in der App.")
            return items + [entry]

        self._change_file(BIRTHDAYS_FILE, lambda text: write_birthdays(change(parse_birthdays(text))))
        return entry

    # ------------------------------------------------------------ Schreiben mit ETag-Prüfung

    def _change(self, mutate: Callable[[list[Note]], list[Note]]) -> None:
        self._change_file(FILE, lambda text: write_notes(mutate(parse_notes(text))))

    def _change_tasks(self, mutate: Callable[[list[Task]], list[Task]]) -> None:
        self._change_file(TASKS_FILE, lambda text: write_tasks(mutate(parse_tasks(text))))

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
