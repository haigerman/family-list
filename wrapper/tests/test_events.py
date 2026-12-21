"""
Kalender/<Jahr>.md muss mit Ultra Calendar übereinstimmen. Die Fälle und Sollwerte sind die aus
MarkdownTest.kt und FamilyTest.kt in haigerman/ultra-calendar.
"""

import random
import re
from datetime import date, datetime, time
from pathlib import Path

from familylist_wrapper.event_service import describe_reminder
from familylist_wrapper.events import (
    SHIFTS, Event, Reminder, find_shift, format_reminder, parse_events, parse_reminder, visible_for, write_events, year_file, year_of,
)

SAMPLE = (Path(__file__).resolve().parents[2] / "spec" / "kalender-beispiel.md").read_text(encoding="utf-8")
DAY = 24 * 60


def at(s: str) -> datetime:
    return datetime.fromisoformat(s)


def test_spec_example():
    eve, gifts, ski, nye, dentist = parse_events(SAMPLE)
    assert (eve.title, eve.all_day, eve.start.date(), eve.last_date) == ("Heiligabend", True, date(2026, 12, 24), date(2026, 12, 24))
    assert eve.persons == ("David", "Anna", "Mia")
    assert eve.reminders == (Reminder(0, time(8, 0)), Reminder(DAY, time(18, 0)))
    assert (eve.id, eve.by) == ("k3f9x2ab", "David")

    assert (gifts.all_day, gifts.start, gifts.end) == (False, at("2026-12-24T18:00"), at("2026-12-24T20:00"))
    assert (gifts.location, gifts.reminders, gifts.persons) == ("Wohnzimmer", (Reminder(30),), ())
    assert gifts.note == "Geschenke vorher aus dem Keller holen\nKerzen nicht vergessen"

    assert ski.all_day and ski.last_date == date(2026, 12, 30) and ski.location == "Hochfügen"
    assert ski.reminders == (Reminder(7 * DAY, time(9, 0)),)
    assert (nye.start, nye.end, nye.reminders) == (at("2026-12-31T20:00"), at("2027-01-01T02:00"), (Reminder(120),))
    # von Hand ergänzt: ohne Kennung, ohne Ende
    assert (dentist.title, dentist.start, dentist.end) == ("Zahnarzt Mia", at("2026-12-28T10:30"), at("2026-12-28T10:30"))
    assert dentist.id


def test_round_trip():
    events = parse_events(SAMPLE)
    written = write_events(2026, events)
    assert parse_events(written) == sorted(events, key=lambda e: e.start)
    assert written.startswith("# Kalender 2026\n\n## Dezember\n\n- 2026-12-24 Heiligabend @David @Anna @Mia 🔔 0d 08:00 🔔 1d 18:00 <!-- id:k3f9x2ab von:David -->\n")
    assert "- 2026-12-31 20:00 – 2027-01-01 02:00 Silvester bei Bernd @David @Anna 🔔 2h <!-- id:e5f6g7h8 von:David -->\n" in written
    assert ("- 2026-12-24 18:00–20:00 Bescherung 🔔 30m 📍 Wohnzimmer <!-- id:p0q1r2s3 von:Anna -->\n"
            "  Geschenke vorher aus dem Keller holen\n  Kerzen nicht vergessen\n") in written


def test_months_and_names():
    text = write_events(2026, [
        Event("b", "Mai", at("2026-05-03T09:00"), at("2026-05-03T10:00"), persons=("Anna Lena",)),
        Event("a", "Neujahr", at("2026-01-01T00:00"), at("2026-01-01T00:00"), all_day=True),
    ])
    assert text == ("# Kalender 2026\n\n## Januar\n\n- 2026-01-01 Neujahr <!-- id:a -->\n"
                    "\n## Mai\n\n- 2026-05-03 09:00–10:00 Mai @Anna_Lena <!-- id:b -->\n")
    assert parse_events(text)[1].persons == ("Anna Lena",)


def test_hand_written_variants_like_the_app():
    events = parse_events(
        "- 2026-03-05 22:00-01:00 Nachtschicht\n- 2026-3-7 9.30 Frühstück\n- 2026-03-08 – 2026-03-06 Falsch herum\n"
        "- 2026-03-09Kein Termin\n* 2026-03-10 18:00 Kino 🔔 15 🔔 1 h\nFreier Text, der ignoriert wird")
    assert len(events) == 4
    assert events[0].end == at("2026-03-06T01:00")
    assert events[1].start == at("2026-03-07T09:30")
    assert events[2].last_date == date(2026, 3, 8)
    assert events[3].title == "Kino" and events[3].reminders == (Reminder(15), Reminder(60))


def test_midnight_end_belongs_to_previous_day():
    assert Event("x", "Party", at("2026-06-01T20:00"), at("2026-06-02T00:00")).last_date == date(2026, 6, 1)


def test_shifts_like_the_app():
    day = date(2026, 12, 18)
    early, late, night, muc = SHIFTS
    assert (early.start(day), early.end(day)) == (at("2026-12-18T06:10"), at("2026-12-18T14:10"))
    assert (late.start(day), late.end(day)) == (at("2026-12-18T13:30"), at("2026-12-18T21:30"))
    assert (night.start(day), night.end(day)) == (at("2026-12-18T21:00"), at("2026-12-19T06:35"))
    assert muc.all_day and muc.person == "David"
    e = Event("n", night.title, night.start(day), night.end(day), persons=("Anna",))
    text = write_events(2026, [e])
    assert "- 2026-12-18 21:00 – 2026-12-19 06:35 Nachtdienst @Anna" in text and parse_events(text) == [e]
    assert find_shift("frühdienst") is early and find_shift(" Nacht ") is night and find_shift("Mittag") is None


def test_visibility_like_the_app():
    d, end = at("2026-12-18T10:00"), at("2026-12-18T11:00")
    events = [
        Event("a", "Zahnarzt", d, end, persons=("Anna",), by="Anna"),
        Event("b", "Training", d, end, persons=("david",), by="Anna"),
        Event("c", "Essen", d, end),
        Event("d", "Spätdienst", d, end, persons=("Anna",)),
        Event("e", "Schule", d, end, persons=("Mia",), by="Anna"),
        Event("f", "Geschenk für Anna", d, end, persons=("Anna",), by="David"),
        Event("g", "Bescherung", d, end, persons=("Familie",), by="Anna"),
    ]
    see = lambda me: "".join(e.id for e in events if visible_for(e, me, ["Mia"]))
    assert (see("David"), see("Anna"), see("")) == ("bcdefg", "abcdefg", "abcdefg")


def test_reminders():
    assert parse_reminder("30m") == Reminder(30) and parse_reminder("0m") == Reminder(0) and parse_reminder("2 Std") == Reminder(120)
    assert parse_reminder("1d 18:00") == Reminder(DAY, time(18, 0)) and parse_reminder("🔔 1w 09:00") == Reminder(7 * DAY, time(9, 0))
    for wrong in ("", "morgen", "30m 18:00", "1d 25:00", "1x", "-5m"):
        assert parse_reminder(wrong) is None, wrong
    for text in ("0m", "10m", "90m", "2h", "1d", "3d", "1w", "0d 08:00", "1d 18:00", "7d 09:00"):
        assert format_reminder(parse_reminder(text)) == text
    # dieselben Texte wie Labels.reminder in der App (dort großgeschrieben)
    assert [describe_reminder(parse_reminder(t)) for t in ("0m", "10m", "90m", "1h", "1d", "2w", "0d 08:00", "1d 18:00", "3d 07:00", "7d 09:00")] == [
        "zu Beginn", "10 Min. vorher", "1 Std. 30 Min. vorher", "1 Std. vorher", "1 Tag vorher", "2 Wochen vorher",
        "am Tag um 08:00", "am Vortag um 18:00", "3 Tage vorher um 07:00", "1 Woche vorher um 09:00"]


def test_year_files():
    assert year_file(2026) == "Kalender/2026.md"
    assert (year_of("2026.md"), year_of("Einstellungen.md"), year_of("2026.md.bak")) == (2026, None, None)


def test_rewriting_loses_nothing():
    """Beliebige Zeilen lesen und schreiben: Danach sind noch dieselben Termine da."""
    rnd = random.Random(7)
    pieces = ["2026-12-24", "2026-1-3", "2027-01-01", "18:00", "9.30", "24:00", "99:99", "–", "-", "bis", "Zahnarzt", "@David", "@Anna_Maria",
              "@", "mail@example.com", "🔔 30m", "🔔 1d 18:00", "🔔 2 Std", "📍", "📍 Haus 3", "„Essen“", "1.", "Ö"]
    for _ in range(4000):
        text = "\n".join(
            rnd.choice(["- ", "- [ ] ", "* ", "  ", "", "\t"]) + rnd.choice(["2026-12-24 ", "2026-12-24 18:00 ", ""])
            + " ".join(rnd.choices(pieces, k=rnd.randint(1, 6)))
            + rnd.choice(["", " <!-- id:abc von:Anna -->"]) for _ in range(4))
        first = parse_events(text)
        once = write_events(2026, first)
        again = parse_events(once)
        # Ausnahme, die auch die App nicht abfängt: ein Titel, der selbst wie eine Zeit beginnt. Der Wrapper
        # legt so einen Termin gar nicht erst an (event_service._check_storable).
        plain = {e.id for e in first if not re.match(r"[0-9–—-]|bis", e.title)}
        what = lambda events: {(e.id, e.start, e.end, e.all_day, e.title, e.persons, e.reminders, e.location) for e in events if e.id in plain}
        assert what(first) == what(again), text
