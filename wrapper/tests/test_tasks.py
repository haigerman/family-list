"""Tasks.md muss mit der App übereinstimmen: beide Seiten prüfen spec/tasks-beispiel.md."""

from datetime import datetime
from pathlib import Path

from familylist_wrapper.tasks import Task, parse_tasks, write_tasks

SAMPLE = (Path(__file__).resolve().parents[2] / "spec" / "tasks-beispiel.md").read_text(encoding="utf-8")

EXPECTED = [
    Task("t1a2b3c4", "Müll rausbringen", False, ("David", "Anna Maria"), datetime(2026, 12, 5, 18, 0), "Gelbe Tonne\nnicht vergessen", "David"),
    Task("t5d6e7f8", "Oma anrufen", True, (), None, "", "Anna Maria"),
    Task("t9g0h1i2", "Zahnarzt Termin machen", False, ("Mia",), datetime(2027, 1, 3, 7, 5), "", ""),
]


def test_reads_shared_sample():
    assert parse_tasks(SAMPLE) == EXPECTED


def test_writes_shared_sample_exactly():
    assert write_tasks(EXPECTED) == SAMPLE


def test_hand_written_tasks_like_the_app():
    # dieselben Fälle wie MarkdownTest.handWrittenTasks in der App
    tasks = parse_tasks("- [ ] @Anna Auto waschen ⏰ 2026-12-01\n    mit Wachs\n\n- Mail an info@example.com schreiben ⏰ 2026-12-02T8:30")
    assert tasks[0].title == "Auto waschen"
    assert tasks[0].assignees == ("Anna",)
    assert tasks[0].due == datetime(2026, 12, 1, 9, 0)
    assert tasks[0].note == "mit Wachs"
    assert tasks[1].title == "Mail an info@example.com schreiben"
    assert tasks[1].assignees == ()
    assert tasks[1].due == datetime(2026, 12, 2, 8, 30)


def test_ids_of_hand_written_tasks_match_the_app():
    # Sollwert aus Java: Integer.toHexString("Auto waschen".hashCode()) == "3ac870e6"
    a, b = parse_tasks("- [ ] Auto waschen\n- Auto waschen")
    assert (a.id, b.id) == ("x3ac870e6", "x3ac870e6-2")
