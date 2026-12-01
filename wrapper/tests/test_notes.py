"""Das Notizformat muss mit der App übereinstimmen: beide Seiten prüfen spec/notizen-beispiel.md."""

from datetime import datetime
from pathlib import Path

from familylist_wrapper.notes import Attachment, Note, parse_notes, safe_file_name, with_title_fallback, write_notes

SAMPLE = (Path(__file__).resolve().parents[2] / "spec" / "notizen-beispiel.md").read_text(encoding="utf-8")

EXPECTED = [
    Note(
        "k3f9x2ab", "Pro und Kontra Nintendo Switch",
        "Gesammelt im Chat mit Claude.\n\n- Pro: gemeinsam spielen\n- Kontra: **Bildschirmzeit**\n"
        "## Keine Überschrift, sondern Text\n📎 auch kein Anhang",
        "Anna Maria", datetime(2026, 12, 1, 10, 15),
        (
            Attachment("Pro-Kontra-Switch.pdf", "Anhänge/k3f9x2ab/Pro-Kontra-Switch.pdf"),
            Attachment("Foto vom Laden.jpg", "Anhänge/k3f9x2ab/Foto-vom-Laden.jpg"),
        ),
    ),
    Note("p0q1r2s3", "Baumarkt", "Schrauben 4x40", "David", datetime(2026, 11, 30, 18, 2)),
    Note("t1t2t3t4", "Nur ein Titel", "", "David", datetime(2026, 11, 29, 7, 0)),
]


def test_reads_shared_sample():
    assert parse_notes(SAMPLE) == EXPECTED


def test_writes_shared_sample_exactly():
    assert write_notes(EXPECTED) == SAMPLE


def test_hand_written_ids_match_the_app():
    # Sollwerte aus Java: Integer.toHexString("…".hashCode())
    notes = parse_notes("## Idee\nText\n## Idee\n")
    assert [n.id for n in notes] == ["x22b31b", "x22b31b-2"]
    assert parse_notes("## Pro und Kontra Nintendo Switch")[0].id == "x49eb96a0"
    assert parse_notes("## Größe 📎")[0].id == "xe51e4c0"  # Umlaut und Emoji (UTF-16-Paar)


def test_visibility():
    assert EXPECTED[0].visible_for("anna maria")
    assert not EXPECTED[0].visible_for("David")
    assert not EXPECTED[0].visible_for("")
    assert Note("x", "ohne Namen").visible_for("Mia")


def test_safe_names_and_titles():
    assert safe_file_name("Pro & Kontra: Switch.PDF") == "Pro-Kontra-Switch.pdf"
    assert safe_file_name("Foto vom Laden.jpeg") == "Foto-vom-Laden.jpeg"
    assert safe_file_name("../../etc/passwd") == "etc-passwd"
    assert safe_file_name("Übersicht Größen") == "Übersicht-Größen"
    assert with_title_fallback("", "\n# Einkauf\n- Milch") == "Einkauf"
    # wie oneLine in der App: nur die Kommentarzeichen fallen weg
    assert with_title_fallback(" Titel <!-- x --> ", "") == "Titel x"
