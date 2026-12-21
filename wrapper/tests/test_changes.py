"""Ändern und Löschen von Tasks, Geburtstagen, Notizen, Einkaufsliste und Terminen – gegen den nachgebauten Space."""

from datetime import date, datetime, time

import httpx
import pytest

from familylist_wrapper.birthdays import Birthday, parse_birthdays, write_birthdays
from familylist_wrapper.event_service import parse_reminders, parse_when
from familylist_wrapper.events import Event, Reminder, parse_events, write_events
from familylist_wrapper.inputs import AttachmentInput, to_file
from familylist_wrapper.notes import parse_notes
from familylist_wrapper.opencloud import OpenCloud, OpenCloudError
from familylist_wrapper.service import NotesService
from familylist_wrapper.shop import ShopItem, parse_shop
from familylist_wrapper.tasks import Task, parse_tasks, write_tasks

from .fake_opencloud import SPACE, FakeOpenCloud

FAMILY = ("# Familie\n\n- David (#E8C77A) <!-- id:m1 -->\n- Anna Maria (#FF8A65) <!-- id:m2 -->\n"
          "- Mia (#82B1FF) <!-- id:kind-k3f9x2ab -->\n")
DAY = 24 * 60


def at(s: str) -> datetime:
    return datetime.fromisoformat(s)


@pytest.fixture
def cloud():
    fake = FakeOpenCloud()
    fake.put_file("Familie.md", FAMILY.encode())
    return fake


@pytest.fixture
def s(cloud):
    client = OpenCloud("cloud.test", "david", "geheim", transport=httpx.MockTransport(cloud.handler))
    return NotesService(client, SPACE, "David", now=lambda: at("2026-12-01T10:15:42"))


# ---------------------------------------------------------------- Tasks

TASKS = [
    Task("t1", "Müll rausbringen", False, ("Anna Maria",), at("2026-11-30T18:00"), "Gelbe Tonne", "Anna Maria"),
    Task("t2", "Oma anrufen", True, (), None, "", "David"),
]


def test_update_task_changes_only_what_is_given(cloud, s):
    cloud.put_file("Tasks.md", write_tasks(TASKS).encode())
    # die alte Erinnerung liegt in der Vergangenheit – das stört nur, wenn sie neu gesetzt wird
    assert s.update_task("t1", title="Papier  rausbringen").title == "Papier rausbringen"
    t1, t2 = parse_tasks(cloud.text("Tasks.md"))
    assert t1 == Task("t1", "Papier rausbringen", False, ("Anna Maria",), at("2026-11-30T18:00"), "Gelbe Tonne", "Anna Maria")
    assert t2 == TASKS[1]

    s.update_task("t1", due=at("2026-12-02T18:00"), assignees=["david", "mia"], note="")
    t1 = parse_tasks(cloud.text("Tasks.md"))[0]
    assert (t1.due, t1.assignees, t1.note, t1.by) == (at("2026-12-02T18:00"), ("David", "Mia"), "", "Anna Maria")
    s.update_task("t1", due=None, assignees=[])
    t1 = parse_tasks(cloud.text("Tasks.md"))[0]
    assert (t1.due, t1.assignees) == (None, ())
    assert s.update_task("t2", done=False).done is False


def test_update_task_checks_like_create(cloud, s):
    cloud.put_file("Tasks.md", write_tasks(TASKS).encode())
    before = cloud.text("Tasks.md")
    for kwargs, message in [
        ({"due": at("2026-11-30T09:00")}, "Vergangenheit"),
        ({"due": at("2026-12-01T10:20")}, "10 Minuten"),
        ({"assignees": ["Oma"]}, "Familienliste"),
        ({"title": " "}, "Titel"),
        ({"title": "Essen mit @Anna"}, "@Name"),
        ({}, "nichts angegeben"),
    ]:
        with pytest.raises(OpenCloudError, match=message):
            s.update_task("t1", **kwargs)
    with pytest.raises(OpenCloudError, match="Kein Task"):
        s.update_task("weg", title="x")
    assert cloud.text("Tasks.md") == before


def test_delete_task(cloud, s):
    cloud.put_file("Tasks.md", write_tasks(TASKS).encode())
    assert s.delete_task("t1").title == "Müll rausbringen"
    assert parse_tasks(cloud.text("Tasks.md")) == [TASKS[1]]
    with pytest.raises(OpenCloudError, match="Kein Task"):
        s.delete_task("t1")


def test_change_from_the_app_in_between_is_kept(cloud, s):
    cloud.put_file("Tasks.md", write_tasks(TASKS).encode())
    done_in_app = [Task("t1", "Müll rausbringen", True, ("Anna Maria",), None, "", "Anna Maria"), TASKS[1], Task("t3", "Neu", by="Anna Maria")]
    cloud.before_put = lambda: cloud.put_file("Tasks.md", write_tasks(done_in_app).encode())
    s.update_task("t1", title="Papier")
    t1, _, t3 = parse_tasks(cloud.text("Tasks.md"))
    assert (t1.title, t1.done, t1.due) == ("Papier", True, None) and t3.title == "Neu"


# ---------------------------------------------------------------- Geburtstage


def test_update_and_delete_birthday(cloud, s):
    cloud.put_file("Geburtstage.md", write_birthdays([Birthday("b1", "Oma Erna", 3, 14, 1948, "Anna Maria"), Birthday("b2", "Mia", 11, 23)]).encode())
    assert s.update_birthday("b1", day=15) == Birthday("b1", "Oma Erna", 3, 15, 1948, "Anna Maria")
    assert s.update_birthday("b1", year=None, name="Oma  Erni") == Birthday("b1", "Oma Erni", 3, 15, None, "Anna Maria")
    s.update_birthday("b2", name="mia", day=23)  # sich selbst nicht als Doppel sehen
    before = cloud.text("Geburtstage.md")
    for kwargs, message in [({"day": 31, "month": 2}, "gibt es nicht"), ({"year": 2030}, "passt nicht"), ({"name": "oma erni"}, "steht schon"),
                            ({"name": ""}, "Namen"), ({}, "nichts angegeben")]:
        with pytest.raises(OpenCloudError, match=message):
            s.update_birthday("b2", **kwargs)
    assert cloud.text("Geburtstage.md") == before
    assert s.delete_birthday("b2").name == "mia"
    assert [b.id for b in parse_birthdays(cloud.text("Geburtstage.md"))] == ["b1"]


# ---------------------------------------------------------------- Notizen


def test_update_note_and_remove_attachment(cloud, s):
    files = [to_file(AttachmentInput(filename=f"{n}.txt", content_base64="eA==")) for n in ("a", "b")]
    note = s.create("Urlaub", "Alt\n\nZeile 2", None, files)
    other = s.create("Andere", "bleibt", None, [])
    changed = s.update(note.id, None, text="# Neu\n- eins")
    assert (changed.title, changed.text, changed.created, changed.by) == ("Urlaub", "# Neu\n- eins", note.created, "David")
    assert changed.attachments == note.attachments
    changed = s.update(note.id, None, title="Urlaub 2027", remove_attachments=["a.txt"])
    assert (changed.title, changed.text, [a.name for a in changed.attachments]) == ("Urlaub 2027", "# Neu\n- eins", ["b.txt"])
    assert [f for f in cloud.files if f.startswith("Anhänge/")] == ["Anhänge/2026-12-01 Urlaub/b.txt"]
    assert parse_notes(cloud.text("Notizen.md")) == [changed, other]
    with pytest.raises(OpenCloudError, match="Vorhanden: b.txt"):
        s.update(note.id, None, remove_attachments=["a.txt"])
    # fremde Notizen bleiben zu
    with pytest.raises(OpenCloudError, match="Keine Notiz"):
        s.update(note.id, "Anna Maria", title="x")


# ---------------------------------------------------------------- Einkaufsliste


def test_shopping_list(cloud, s):
    added, known = s.add_shopping(["Milch", " Eier ", ""])
    assert [i.text for i in added] == ["Milch", "Eier"] and known == []
    cloud.put_file("Einkaufsliste.md", (cloud.text("Einkaufsliste.md") + "- [x] Brot\n").encode())
    added, known = s.add_shopping(["milch", "Brot", "Käse", "Käse"])
    # „Brot“ war schon erledigt, kommt also neu dazu; „Milch“ steht noch offen drauf
    assert [i.text for i in added] == ["Brot", "Käse"] and [i.text for i in known] == ["Milch"]
    milk, eggs, *_ = parse_shop(cloud.text("Einkaufsliste.md"))
    assert s.update_shopping(milk.id, done=True) == ShopItem(milk.id, "Milch", True, "David")
    assert s.update_shopping(eggs.id, text="10 Eier").text == "10 Eier"
    before = cloud.text("Einkaufsliste.md")
    with pytest.raises(OpenCloudError, match="weg"):
        s.delete_shopping([eggs.id, "weg"])
    with pytest.raises(OpenCloudError, match="delete_shopping_items"):
        s.update_shopping(eggs.id, text=" ")
    assert cloud.text("Einkaufsliste.md") == before
    assert [i.text for i in s.delete_shopping([milk.id, eggs.id])] == ["Milch", "10 Eier"]
    assert [(i.text, i.done) for i in parse_shop(cloud.text("Einkaufsliste.md"))] == [("Brot", True), ("Brot", False), ("Käse", False)]


# ---------------------------------------------------------------- Termine


def create(s, title="Zahnarzt", start="2026-12-28 10:30", end=None, persons=None, reminders=(), location="", note="", shift=None):
    return s.calendar.create(title, parse_when(start), parse_when(end), persons, parse_reminders(list(reminders)), location, note, shift)


def change(s, e, start=None, end=None, reminders=None, **kwargs):
    return s.calendar.update(e.id, start=parse_when(start), end=parse_when(end), reminders=None if reminders is None else parse_reminders(reminders), **kwargs)


def put_year(cloud, year, events):
    cloud.folders.add("Kalender")
    cloud.put_file(f"Kalender/{year}.md", write_events(year, events).encode())


def test_first_event_creates_folder_and_file(cloud, s):
    e = create(s, persons=["david"], reminders=["1h"], location="Dr. Maier", note="Karte\n\nmitnehmen")
    assert cloud.text("Kalender/2026.md") == (
        "# Kalender 2026\n\n## Dezember\n\n"
        f"- 2026-12-28 10:30–11:30 Zahnarzt @David 🔔 1h 📍 Dr. Maier <!-- id:{e.id} von:David -->\n  Karte\n  mitnehmen\n")
    assert parse_events(cloud.text("Kalender/2026.md")) == [e]


def test_create_variants(s):
    ski = create(s, "Skiurlaub", "2026-12-27", "2026-12-30", ["Familie", "Mia"], ["1d", "1d 18:00"])
    assert ski.all_day and ski.last_date == date(2026, 12, 30) and ski.persons == ("Familie",)
    # „1 Tag vorher“ wird bei ganztägig wie in der App zu „am Vortag um 08:00“
    assert ski.reminders == (Reminder(DAY, time(18, 0)), Reminder(DAY, time(8, 0)))
    party = create(s, "Party", "2026-12-31 20:00", "02:00")
    assert party.end == at("2027-01-01T02:00") and party.persons == ()
    night = create(s, "", "2026-12-18", shift="Nacht")
    assert (night.title, night.start, night.end, night.persons) == ("Nachtdienst", at("2026-12-18T21:00"), at("2026-12-19T06:35"), ("David",))
    muc = create(s, "", "2026-12-21", shift="David - MUC", persons=["Anna Maria"])
    assert muc.all_day and muc.persons == ("David",)


@pytest.mark.parametrize("kwargs, message", [
    ({"start": "10:30"}, "Datum"), ({"start": "morgen"}, "nicht verstanden"), ({"start": "2026-02-30"}, "nicht verstanden"),
    ({"end": "2026-12-27 09:00"}, "vor dem Beginn"), ({"end": "2026-12-29"}, "Uhrzeit"),
    ({"start": "2026-12-28", "end": "11:00"}, "nur ein Datum"), ({"title": " "}, "Titel"),
    ({"title": "18:00 Uhr Essen", "start": "2026-12-28"}, "lässt sich so nicht speichern"), ({"title": "Essen mit @Bernd"}, "lässt sich so nicht speichern"),
    ({"persons": ["Oma"]}, "Familienliste"), ({"reminders": ["bald"]}, "Erinnerung"),
    ({"shift": "Mittag", "start": "2026-12-28"}, "Möglich: Früh"), ({"shift": "Früh"}, "bringt seine Zeiten mit"),
])
def test_wrong_input_writes_nothing(cloud, s, kwargs, message):
    with pytest.raises(OpenCloudError, match=message):
        create(s, **kwargs)
    assert "Kalender/2026.md" not in cloud.files


def test_move_event(cloud, s):
    e = create(s, reminders=["30m"], persons=["David"], end="2026-12-28 12:00")
    put_year(cloud, 2026, parse_events(cloud.text("Kalender/2026.md")) + [Event("app", "Aus der App", at("2026-12-03T09:00"), at("2026-12-03T10:00"), by="Anna Maria")])
    span = lambda x: (x.start, x.end)
    assert span(change(s, e, "2026-12-29")) == (at("2026-12-29T10:30"), at("2026-12-29T12:00"))  # nur Datum: Uhrzeit bleibt
    assert span(change(s, e, "14:00")) == (at("2026-12-29T14:00"), at("2026-12-29T15:30"))  # nur Uhrzeit: Datum und Dauer bleiben
    assert span(change(s, e, end="16:00")) == (at("2026-12-29T14:00"), at("2026-12-29T16:00"))
    whole = change(s, e, all_day=True)
    assert whole.all_day and whole.reminders == (Reminder(0, time(8, 0)),)
    with pytest.raises(OpenCloudError, match="fehlt die Uhrzeit"):
        change(s, e, all_day=False)
    back = change(s, e, "2026-12-30 09:00", reminders=[])
    assert (back.all_day, span(back), back.reminders, back.persons) == (False, (at("2026-12-30T09:00"), at("2026-12-30T10:00")), (), ("David",))
    # der andere Termin ist unberührt
    assert [x.id for x in parse_events(cloud.text("Kalender/2026.md"))] == ["app", e.id]


def test_multi_day_events(s):
    ski = create(s, "Skiurlaub", "2026-12-27", "2026-12-30")
    moved = change(s, ski, "2026-12-26")
    assert (moved.start.date(), moved.last_date) == (date(2026, 12, 26), date(2026, 12, 29))
    assert change(s, ski, end="2026-12-28").last_date == date(2026, 12, 28)
    fair = create(s, "Messe", "2026-12-04 09:00", "2026-12-06 12:00")
    assert change(s, fair, end="14:00").end == at("2026-12-06T14:00")  # nur die Uhrzeit am letzten Tag
    night = create(s, "", "2026-12-18", shift="Nacht")
    assert change(s, night, end="07:00").end == at("2026-12-19T07:00")


def test_event_details_and_shift_swap(s):
    e = create(s, "", "2026-12-18", shift="Früh", persons=["Anna Maria"])
    late = change(s, e, shift="Spät")
    assert (late.title, late.start, late.end, late.persons) == ("Spätdienst", at("2026-12-18T13:30"), at("2026-12-18T21:30"), ("Anna Maria",))
    e = change(s, late, title="Tausch", location="Klinik", note="mit  Eva", persons=[])
    assert (e.title, e.location, e.note, e.persons, e.start) == ("Tausch", "Klinik", "mit Eva", (), late.start)
    e = change(s, e, location="", note="")
    assert (e.location, e.note) == ("", "")
    with pytest.raises(OpenCloudError, match="nichts angegeben"):
        change(s, e)


def test_moving_to_another_year_moves_the_file_entry(cloud, s):
    e = create(s, note="Karte")
    put_year(cloud, 2027, [Event("n", "Neujahr", at("2027-01-01T00:00"), at("2027-01-01T00:00"), True)])
    moved = change(s, e, "2027-01-05")
    assert (moved.id, moved.note, moved.by) == (e.id, "Karte", "David")
    assert parse_events(cloud.text("Kalender/2026.md")) == []
    assert [x.id for x in parse_events(cloud.text("Kalender/2027.md"))] == ["n", e.id]
    # und in ein Jahr, das es noch nicht gibt
    change(s, e, "2028-02-29 08:00")
    assert [x.id for x in parse_events(cloud.text("Kalender/2027.md"))] == ["n"]
    assert parse_events(cloud.text("Kalender/2028.md"))[0].start == at("2028-02-29T08:00")
    assert s.calendar.delete(e.id).title == "Zahnarzt"
    assert parse_events(cloud.text("Kalender/2028.md")) == []


def test_events_from_the_app_in_between_are_kept(cloud, s):
    e = create(s)
    new = Event("app", "Aus der App", at("2026-12-03T09:00"), at("2026-12-03T10:00"), by="Anna Maria")
    renamed = Event(e.id, "Zahnarzt Dr. Maier", e.start, e.end, by="David")
    cloud.before_put = lambda: put_year(cloud, 2026, [new, renamed])
    change(s, e, "11:00")
    a, b = parse_events(cloud.text("Kalender/2026.md"))
    assert a == new and (b.title, b.start) == ("Zahnarzt Dr. Maier", at("2026-12-28T11:00"))


def test_hand_written_event_can_be_changed(cloud, s):
    cloud.folders.add("Kalender")
    cloud.put_file("Kalender/2026.md", "- 2026-12-28 10:30 Zahnarzt\n  Karte  mitnehmen\n".encode())
    e, = s.calendar.events(date(2026, 12, 1), date(2026, 12, 31))
    assert change(s, e, "11:00").start == at("2026-12-28T11:00")
    after, = parse_events(cloud.text("Kalender/2026.md"))
    assert (after.id, after.title, after.note) == (e.id, "Zahnarzt", "Karte mitnehmen")


def test_list_events_shows_what_the_app_shows(cloud, s):
    d = lambda day, h=9: at(f"2026-12-{day:02d}T{h:02d}:00")
    put_year(cloud, 2025, [Event("old", "Weltreise", at("2025-12-30T00:00"), at("2026-12-02T00:00"), True)])
    put_year(cloud, 2026, [
        Event("anna", "Geheimer Termin", d(5), d(5, 10), persons=("Anna Maria",), by="Anna Maria"),
        Event("shift", "Spätdienst", d(5, 13), d(5, 21), persons=("Anna Maria",), by="Anna Maria"),
        Event("kid", "Schule", d(6), d(6, 10), persons=("Mia",), by="Anna Maria"),
        Event("all", "Essen", d(5, 8), d(5, 9), location="Gasthof"),
        Event("later", "Urlaub", d(24), d(27), True),
    ])
    cloud.put_file("Kalender/Einstellungen.md", b"# Kalender-Einstellungen\n\n- Dienste: #B39DDB\n")
    ids = lambda *a, **k: [e.id for e in s.calendar.events(*a, **k)]
    assert ids(date(2026, 12, 1), date(2026, 12, 31)) == ["old", "all", "shift", "kid", "later"]
    assert ids(date(2026, 12, 25), date(2026, 12, 25)) == ["later"]
    assert ids(date(2026, 12, 3), date(2026, 12, 31), "anna maria") == ["all", "shift", "later"]
    assert ids(date(2026, 12, 1), date(2026, 12, 31), query="gasthof essen") == ["all"]
    # was die App David nicht zeigt, lässt sich auch nicht ändern oder löschen
    for action in (lambda: s.calendar.delete("anna"), lambda: s.calendar.update("anna", title="x")):
        with pytest.raises(OpenCloudError, match="Kein Termin"):
            action()


def test_no_calendar_yet(s):
    assert s.calendar.events(date(2026, 12, 1), date(2026, 12, 31)) == []
    with pytest.raises(OpenCloudError, match="Kein Termin"):
        s.calendar.delete("x")
