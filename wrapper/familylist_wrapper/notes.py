"""
Liest und schreibt Notizen.md – genau wie die App (data/Markdown.kt, parseNotes/writeNotes).

Das Format ist in spec/notizen-beispiel.md festgehalten; beide Seiten prüfen ihre Tests gegen
diese Datei. Änderungen am Format immer auf beiden Seiten nachziehen.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass, field, replace
from datetime import datetime

FILE = "Notizen.md"
ATTACHMENT_FOLDER = "Anhänge"

# Java/Kotlin-\s: nur ASCII-Leerraum (Python-\s wäre Unicode)
_WS = r"[ \t\n\x0b\f\r]"
_NOTE_HEAD = re.compile(r"##" + _WS + r"+(.*)")
_ATTACHMENT = re.compile(r"📎" + _WS + r"*\[(.+?)\]\((.+)\)" + _WS + r"*")
_META = re.compile(_WS + r"*<!--(.*?)-->" + _WS + r"*$")
_CREATED = "%Y-%m-%dT%H:%M"


@dataclass(frozen=True)
class Attachment:
    name: str
    path: str


@dataclass(frozen=True)
class Note:
    id: str
    title: str
    text: str = ""
    by: str = ""
    created: datetime | None = None
    attachments: tuple[Attachment, ...] = field(default_factory=tuple)

    def visible_for(self, name: str) -> bool:
        """Wie in der App: nur der Ersteller sieht die Notiz; Notizen ohne Namen sehen alle."""
        return not self.by.strip() or (bool(name.strip()) and self.by.lower() == name.strip().lower())


def new_id() -> str:
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(secrets.choice(alphabet) for _ in range(8))


# ---------------------------------------------------------------- Lesen


def _lines(text: str) -> list[str]:
    return re.split(r"\r\n|\n|\r", text)


def _java_hash_hex(s: str) -> str:
    """Integer.toHexString(String.hashCode()) – für Kennungen von Hand geschriebener Notizen."""
    h = 0
    data = s.encode("utf-16-be")
    for i in range(0, len(data), 2):
        h = (31 * h + ((data[i] << 8) | data[i + 1])) & 0xFFFFFFFF
    return format(h, "x")


def _decode(value: str) -> str:
    return value.replace("_", " ").strip()


def _head(text: str) -> tuple[str, dict[str, str]]:
    meta: dict[str, str] = {}
    body = text
    m = _META.search(body)
    if m:
        for pair in re.split(_WS + "+", m.group(1).strip()):
            key, sep, value = pair.partition(":")
            if sep and key:
                meta[key] = _decode(value)
        body = body[: m.start()] + body[m.end():]
    return body.strip(), meta


def _parse_created(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, _CREATED)
    except ValueError:
        return None


def parse_notes(text: str) -> list[Note]:
    notes: list[Note] = []
    seen: set[str] = set()
    head: tuple[str, dict[str, str]] | None = None
    body: list[str] = []
    files: list[Attachment] = []

    def finish() -> None:
        if head is None:
            return
        title, meta = head
        lines = list(body)
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        base = meta.get("id") or ("x" + _java_hash_hex(title))
        nid, n = base, 2
        while nid in seen:
            nid = f"{base}-{n}"
            n += 1
        seen.add(nid)
        notes.append(Note(nid, title, "\n".join(lines), meta.get("von", ""), _parse_created(meta.get("am")), tuple(files)))
        body.clear()
        files.clear()

    for raw in _lines(text):
        line = raw.rstrip()
        heading = _NOTE_HEAD.fullmatch(line)
        if heading:
            finish()
            head = _head(heading.group(1))
            continue
        if head is None:
            continue
        att = _ATTACHMENT.fullmatch(line)
        if att:
            files.append(Attachment(att.group(1).strip(), att.group(2).strip()))
        elif line.startswith("\\#") or line.startswith("\\📎"):
            body.append(line[1:])
        else:
            body.append(line)
    finish()
    return [n for n in notes if n.title or n.text or n.attachments]


# ---------------------------------------------------------------- Schreiben


def _encode(value: str) -> str:
    return re.sub(_WS + "+", "_", value.strip()).replace("--", "-").replace(">", "")


def _one_line(text: str) -> str:
    return re.sub(_WS + "+", " ", text.replace("<!--", "").replace("-->", "")).strip()


def _meta(*pairs: tuple[str, str]) -> str:
    parts = " ".join(f"{k}:{_encode(v)}" for k, v in pairs if v.strip())
    return f" <!-- {parts} -->" if parts else ""


def write_notes(notes: list[Note]) -> str:
    out = ["# Notizen\n"]
    for n in notes:
        out.append("\n## " + (_one_line(n.title) or "Notiz"))
        out.append(_meta(("id", n.id), ("von", n.by), ("am", n.created.strftime(_CREATED) if n.created else "")) + "\n")
        lines = _lines(n.text)
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if lines:
            out.append("\n")
            for line in lines:
                clean = line.rstrip().replace("<!--", "").replace("-->", "")
                if clean.startswith("#") or clean.startswith("📎"):
                    out.append("\\")
                out.append(clean + "\n")
        if n.attachments:
            out.append("\n")
            for a in n.attachments:
                out.append(f"📎 [{a.name.replace(']', '')}]({a.path})\n")
    return "".join(out)


# ---------------------------------------------------------------- Hilfen


def safe_file_name(display: str) -> str:
    """Wie Attachments.safeName in der App: Buchstaben, Ziffern, Punkt, Minus, Unterstrich."""
    display = display.strip().replace("/", "-").replace("\\", "-")
    stem, dot, ext = display.rpartition(".")
    if not dot or not stem or len(ext) > 5:
        stem, ext = display, ""
    stem = re.sub(r"[^\w.\-]+", "-", stem, flags=re.UNICODE)
    stem = re.sub(r"-{2,}", "-", stem).strip("-._")[:80] or "Anhang"
    ext = re.sub(r"[^a-z0-9]", "", ext.lower())
    return f"{stem}.{ext}" if ext else stem


def folder_name(title: str, created: datetime) -> str:
    """
    Sprechender Ordnername für die Anhänge einer Notiz: „2026-12-03 Pro und Kontra Nintendo Switch“.
    Wie attachmentFolderName in der App: Buchstaben, Ziffern, Leerzeichen, Punkt, Minus, Unterstrich.
    """
    base = re.sub(r"[^\w .\-]+", " ", title, flags=re.UNICODE)
    base = re.sub(r"\s+", " ", base).strip(" .-_")[:60].rstrip(" .-_") or "Notiz"
    return f"{created:%Y-%m-%d} {base}"


def link_path(path: str) -> str:
    """Pfad für den Markdown-Link: Leerzeichen und Klammern kodiert, sonst bliebe der Link nicht ganz."""
    return path.replace("%", "%25").replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def note_folders(note: Note) -> set[str]:
    """Die Anhang-Ordner einer Notiz (z. B. „Anhänge/2026-12-03 Einkauf“), aus den Pfaden ihrer Anhänge."""
    from .opencloud import split_path

    folders = set()
    for a in note.attachments:
        parts = split_path(a.path)
        if len(parts) == 3 and parts[0] == ATTACHMENT_FOLDER:
            folders.add("/".join(parts[:2]))
    return folders


def with_title_fallback(title: str, text: str) -> str:
    title = _one_line(title)
    if title:
        return title
    for line in _lines(text):
        line = line.strip().lstrip("#").strip()
        if line:
            return line[:60]
    return "Notiz"


__all__ = [
    "ATTACHMENT_FOLDER", "Attachment", "FILE", "Note", "folder_name", "link_path", "new_id", "note_folders",
    "parse_notes", "replace", "safe_file_name", "with_title_fallback", "write_notes",
]
