"""Einkaufsliste.md muss mit der App übereinstimmen: beide Seiten prüfen spec/einkaufsliste-beispiel.md."""

from pathlib import Path

from familylist_wrapper.shop import ShopItem, parse_shop, write_shop

SAMPLE = (Path(__file__).resolve().parents[2] / "spec" / "einkaufsliste-beispiel.md").read_text(encoding="utf-8")

EXPECTED = [
    ShopItem("s1a2b3c4", "2 l Milch", False, "Anna Maria"),
    ShopItem("s5d6e7f8", "Eier (10 Stück)", True, "David"),
    ShopItem("s9g0h1i2", "Brot", False, ""),
]


def test_reads_shared_sample():
    assert parse_shop(SAMPLE) == EXPECTED


def test_writes_shared_sample_exactly():
    assert write_shop(EXPECTED) == SAMPLE


def test_ids_of_hand_written_items_match_the_app():
    assert [i.id for i in parse_shop("- [ ] Auto waschen\n- Auto waschen\n- \nText")] == ["x3ac870e6", "x3ac870e6-2"]
