"""
Liest und schreibt Tasks.md – genau wie die App (data/Markdown.kt, parseTasks/writeTasks).

    - [ ] Müll rausbringen @David @Anna_Maria ⏰ 2026-12-05 18:00 <!-- id:t1a2b3c4 von:David -->
      Gelbe Tonne

Das Format ist in spec/tasks-beispiel.md festgehalten; App und Wrapper testen beide dagegen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from .notes import _WS, _decode, _encode, _head, _java_hash_hex, _lines, _meta, _one_line

FILE = "Tasks.md"

_ITEM = re.compile(r" ?[-*+]" + _WS + r"+(?:\[([ xX])\]" + _WS + r"*)?(.*)")
_DUE = re.compile(r"⏰" + _WS + r"*([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[ T]([0-9]{1,2}:[0-9]{2}))?")
_TAG = re.compile(r"(?:^|(?<=[ \t\n\x0b\f\r]))@([^ \t\n\x0b\f\r@]+)")


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    done: bool = False
    assignees: tuple[str, ...] = field(default_factory=tuple)
    due: datetime | None = None
    note: str = ""
    by: str = ""


def parse_tasks(text: str) -> list[Task]:
    tasks: list[Task] = []
    seen: set[str] = set()
    for line in _lines(text):
        m = _ITEM.fullmatch(line.rstrip())
        if m is None:
            # eingerückte Zeilen unter einem Task sind seine Notiz
            if tasks and line.strip() and (line.startswith("  ") or line.startswith("\t")):
                last = tasks[-1]
                note = line.strip() if not last.note else last.note + "\n" + line.strip()
                tasks[-1] = Task(last.id, last.title, last.done, last.assignees, last.due, note, last.by)
            continue
        done = m.group(1) is not None and m.group(1).lower() == "x"
        body, meta = _head(m.group(2))
        key_body = body
        due = None
        d = _DUE.search(body)
        if d:
            try:
                due = datetime.strptime(d.group(1) + " " + (d.group(2) or "9:00"), "%Y-%m-%d %H:%M")
            except ValueError:
                due = None
            body = body[: d.start()] + body[d.end():]
        assignees: list[str] = []
        for t in _TAG.finditer(body):
            name = _decode(t.group(1))
            if name not in assignees:
                assignees.append(name)
        title = re.sub(_WS + "+", " ", _TAG.sub("", body)).strip()
        if not title and not assignees:
            continue
        base = meta.get("id") or ("x" + _java_hash_hex(key_body))
        tid, n = base, 2
        while tid in seen:
            tid = f"{base}-{n}"
            n += 1
        seen.add(tid)
        tasks.append(Task(tid, title, done, tuple(assignees), due, "", meta.get("von", "")))
    return tasks


def write_tasks(tasks: list[Task]) -> str:
    out = ["# Tasks\n\n"]
    for t in tasks:
        out.append(("- [x] " if t.done else "- [ ] ") + _one_line(t.title))
        for name in t.assignees:
            out.append(" @" + _encode(name))
        if t.due:
            out.append(f" ⏰ {t.due:%Y-%m-%d} {t.due:%H:%M}")
        out.append(_meta(("id", t.id), ("von", t.by)) + "\n")
        for line in _lines(t.note):
            if line.strip():
                out.append("  " + _one_line(line) + "\n")
    return "".join(out)
