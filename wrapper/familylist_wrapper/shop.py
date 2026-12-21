"""
Liest und schreibt Einkaufsliste.md – genau wie die App (data/Markdown.kt, parseShop/writeShop).

    - [ ] Milch <!-- id:k3f9x2ab von:Anna_Maria -->

Das Format ist in spec/einkaufsliste-beispiel.md festgehalten; App und Wrapper testen beide dagegen.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .notes import _WS, _head, _java_hash_hex, _lines, _meta, _one_line

FILE = "Einkaufsliste.md"

_ITEM = re.compile(r" ?[-*+]" + _WS + r"+(?:\[([ xX])\]" + _WS + r"*)?(.*)")


@dataclass(frozen=True)
class ShopItem:
    id: str
    text: str
    done: bool = False
    by: str = ""


def parse_shop(text: str) -> list[ShopItem]:
    items: list[ShopItem] = []
    seen: set[str] = set()
    for line in _lines(text):
        m = _ITEM.fullmatch(line.rstrip())
        if m is None:
            continue
        body, meta = _head(m.group(2))
        if not body:
            continue
        base = meta.get("id") or ("x" + _java_hash_hex(body))
        iid, n = base, 2
        while iid in seen:
            iid = f"{base}-{n}"
            n += 1
        seen.add(iid)
        items.append(ShopItem(iid, body, (m.group(1) or "").lower() == "x", meta.get("von", "")))
    return items


def write_shop(items: list[ShopItem]) -> str:
    out = ["# Einkaufsliste\n\n"]
    for i in items:
        out.append(("- [x] " if i.done else "- [ ] ") + _one_line(i.text) + _meta(("id", i.id), ("von", i.by)) + "\n")
    return "".join(out)
