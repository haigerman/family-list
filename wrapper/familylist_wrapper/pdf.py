"""
Macht aus Markdown ein ordentliches PDF (A4, Titel, Datum, Seitenzahlen) – für Arbeitsaufträge
wie „Erstelle eine Pro- und Kontra-Liste als PDF“. Claude schreibt den Inhalt als Markdown,
der Wrapper setzt ihn.
"""

from __future__ import annotations

import os
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import markdown
from fontTools.ttLib import TTFont
from fpdf import FPDF
from fpdf.fonts import FontFace

FONT_DIR = Path(os.environ.get("FONT_DIR", "/usr/share/fonts/truetype/dejavu"))
FAMILY = "DejaVu"

# Zeichen, die DejaVu nicht kennt, durch ähnliche ersetzen (Emojis in Pro/Kontra-Listen)
_REPLACE = {
    "✅": "✔", "☑️": "☑", "✔️": "✔", "❌": "✘", "❎": "✘", "⚠️": "⚠", "⚠": "⚠", "👍": "+", "👎": "–",
    "➕": "+", "➖": "–", "⭐": "★", "🌟": "★", "💡": "→", "📌": "•", "🔹": "•", "🔸": "•", "▶️": "▶",
    "“": "“", "„": "„", " ": " ",
}


def _font(name: str) -> Path | None:
    p = FONT_DIR / name
    return p if p.exists() else None


@lru_cache(maxsize=1)
def _glyphs() -> frozenset[int]:
    regular = _font("DejaVuSans.ttf")
    if regular is None:
        raise RuntimeError(f"Schrift DejaVuSans.ttf fehlt in {FONT_DIR} (Paket fonts-dejavu-core installieren).")
    return frozenset(TTFont(str(regular)).getBestCmap().keys())


def _clean(text: str) -> str:
    for a, b in _REPLACE.items():
        text = text.replace(a, b)
    known = _glyphs()
    # unbekannte Zeichen (meist Emojis) weglassen statt leere Kästchen zu drucken
    return "".join(ch for ch in text if ch in "\n\t" or ord(ch) in known)


class _Doc(FPDF):
    footer_text = ""

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font(FAMILY, size=8)
        self.set_text_color(130, 130, 130)
        self.cell(0, 6, self.footer_text, align="L")
        self.set_x(-30)
        self.cell(20, 6, f"{self.page_no()}/{{nb}}", align="R")


def render(title: str, body_markdown: str, *, created: datetime | None = None) -> bytes:
    """PDF aus Titel und Markdown (Überschriften, Listen, Tabellen, fett/kursiv, Code, Links)."""
    created = created or datetime.now()
    pdf = _Doc(format="A4")
    pdf.footer_text = f"Erstellt am {created:%d.%m.%Y, %H:%M} · Family List"
    pdf.set_margins(20, 18, 20)
    pdf.set_auto_page_break(True, margin=20)
    pdf.add_font(FAMILY, "", str(_font("DejaVuSans.ttf")))
    pdf.add_font(FAMILY, "B", str(_font("DejaVuSans-Bold.ttf") or _font("DejaVuSans.ttf")))
    pdf.add_font(FAMILY, "I", str(_font("DejaVuSans-Oblique.ttf") or _font("DejaVuSans.ttf")))
    pdf.add_font(FAMILY, "BI", str(_font("DejaVuSans-BoldOblique.ttf") or _font("DejaVuSans-Bold.ttf") or _font("DejaVuSans.ttf")))
    mono = _font("DejaVuSansMono.ttf")
    if mono:
        pdf.add_font("DejaVuMono", "", str(mono))
    pdf.set_title(_clean(title))
    pdf.set_creator("Family List Wrapper")
    pdf.add_page()

    # Titel
    pdf.set_font(FAMILY, "B", 20)
    pdf.set_text_color(25, 40, 48)
    pdf.multi_cell(0, 9, _clean(title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)
    pdf.set_draw_color(232, 199, 122)
    pdf.set_line_width(0.8)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + 30, pdf.get_y())
    pdf.ln(6)

    body = markdown.markdown(_clean(body_markdown), extensions=["tables", "sane_lists", "fenced_code"], output_format="html")
    # etwas Luft vor Tabellen, sonst kleben sie an der Liste davor
    body = body.replace("<table>", "<br><table>")
    pdf.set_font(FAMILY, "", 11)
    pdf.set_text_color(30, 30, 30)
    pdf.write_html(
        body,
        font_family=FAMILY,
        ul_bullet_char="•",
        li_prefix_color=(200, 150, 60),
        table_line_separators=True,
        warn_on_tags_not_matching=False,
        tag_styles={
            "h1": FontFace(family=FAMILY, emphasis="BOLD", size_pt=16, color=(25, 40, 48)),
            "h2": FontFace(family=FAMILY, emphasis="BOLD", size_pt=14, color=(25, 40, 48)),
            "h3": FontFace(family=FAMILY, emphasis="BOLD", size_pt=12, color=(25, 40, 48)),
            "code": FontFace(family="DejaVuMono" if mono else FAMILY, size_pt=10),
            "pre": FontFace(family="DejaVuMono" if mono else FAMILY, size_pt=10),
            "a": FontFace(family=FAMILY, color=(31, 110, 120)),
            "blockquote": FontFace(family=FAMILY, emphasis="ITALICS", color=(70, 95, 100)),
        },
    )
    return bytes(pdf.output())

