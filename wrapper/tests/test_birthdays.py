"""Geburtstage.md muss mit der App übereinstimmen: beide Seiten prüfen spec/geburtstage-beispiel.md."""

from datetime import date
from pathlib import Path

from familylist_wrapper.birthdays import Birthday, age_on, next_date, parse_birthdays, valid, write_birthdays

SAMPLE = (Path(__file__).resolve().parents[2] / "spec" / "geburtstage-beispiel.md").read_text(encoding="utf-8")

EXPECTED = [
    Birthday("b1c2d3e4", "Lea", 2, 29, 2004, ""),
    Birthday("b5f6g7h8", "Oma Erna", 3, 14, 1948, "Anna Maria"),
    Birthday("b9i0j1k2", "Mia", 11, 23, None, "David"),
]


def test_reads_shared_sample():
    assert parse_birthdays(SAMPLE) == EXPECTED


def test_writes_shared_sample_sorted_by_calendar():
    assert write_birthdays(list(reversed(EXPECTED))) == SAMPLE


def test_hand_written_lines_like_the_app():
    # dieselben Fälle wie BirthdaysTest.handWrittenLines in der App
    items = parse_birthdays("# Geburtstage\n- Opa 🎂 1.5.1950\n- Kaputt 🎂 31.02.\n- ohne Datum\n- 🎂 01.01.")
    assert [(b.name, b.month, b.day) for b in items] == [("Opa", 5, 1)]


def test_dates_and_ages_like_the_app():
    today = date(2026, 11, 23)
    mia, oma, lea = EXPECTED[2], EXPECTED[1], EXPECTED[0]
    assert next_date(mia, today) == today
    assert next_date(oma, today) == date(2027, 3, 14)
    assert age_on(oma, next_date(oma, today)) == 79
    assert age_on(mia, today) is None
    assert next_date(lea, today) == date(2027, 2, 28)
    assert next_date(lea, date(2027, 3, 1)) == date(2028, 2, 29)
    assert valid(29, 2, None) and not valid(29, 2, 2001) and not valid(31, 4, None)
