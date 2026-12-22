"""Small deterministic text/vector PDF writer for repository-owned ASCII content.

No image decoders, remote resources, or external font files are needed. PDF
containers and streams are written by the existing hash-pinned pypdf package.
"""
from __future__ import annotations

from pathlib import Path

from pypdf import PdfWriter
from pypdf.generic import ContentStream, DictionaryObject, NameObject

A4 = (595.2756, 841.8898)
# Standard PDF Helvetica ASCII advance widths (1/1000 em, codes 32 through 126).
HELVETICA_WIDTHS = (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584,
)


def _ascii(text: str) -> str:
    if any(not 32 <= ord(char) <= 126 for char in text):
        raise ValueError("PDF text must use printable ASCII; no silent glyph substitution")
    return text


def text_width(text: str, size: float) -> float:
    return sum(HELVETICA_WIDTHS[ord(char) - 32] for char in _ascii(text)) * size / 1000


def wrap(text: str, size: float, width: float) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = (current + " " + word).strip()
        if text_width(trial, size) <= width:
            current = trial
        else:
            if current:
                lines.append(current)
            if text_width(word, size) > width:
                raise ValueError("PDF word exceeds its column width")
            current = word
    if current:
        lines.append(current)
    return lines


def _n(value: float) -> str:
    return f"{value:.4f}"


def _nums(*values: float) -> str:
    return " ".join(_n(value) for value in values)


def _colour(hex_colour: str) -> str:
    if len(hex_colour) != 7 or not hex_colour.startswith("#"):
        raise ValueError("Expected a six-digit RGB colour")
    return _nums(*(int(hex_colour[offset:offset + 2], 16) / 255 for offset in (1, 3, 5))) + " rg"


class TextPage:
    """A4 page of text and filled rectangles, with explicit coordinates."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def text(self, x: float, y: float, value: str, size: float, colour: str = "#000000", *, bold: bool = False) -> None:
        # Hex strings prevent PDF syntax injection, even for parentheses and backslashes.
        encoded = _ascii(value).encode("ascii").hex()
        font = "F2" if bold else "F1"
        self.commands.append(f"{_colour(colour)} BT /{font} {_n(size)} Tf 1 0 0 1 {_nums(x, y)} Tm <{encoded}> Tj ET")

    def rectangle(self, x: float, y: float, width: float, height: float, colour: str, *, radius: float = 0) -> None:
        if not 0 <= radius <= min(width, height) / 2:
            raise ValueError("Invalid rectangle radius")
        if not radius:
            self.commands.append(f"{_colour(colour)} {_nums(x, y, width, height)} re f")
            return
        right, top = x + width, y + height
        r, k = radius, radius * 0.5522847498
        self.commands.extend([
            _colour(colour), f"{_nums(x + r, y)} m", f"{_nums(right - r, y)} l",
            f"{_nums(right - r + k, y, right, y + r - k, right, y + r)} c",
            f"{_nums(right, top - r)} l",
            f"{_nums(right, top - r + k, right - r + k, top, right - r, top)} c",
            f"{_nums(x + r, top)} l",
            f"{_nums(x + r - k, top, x, top - r + k, x, top - r)} c",
            f"{_nums(x, y + r)} l", f"{_nums(x, y + r - k, x + r - k, y, x + r, y)} c h f",
        ])


def write_pdf(path: Path, pages: list[TextPage], *, title: str, author: str) -> None:
    writer = PdfWriter()
    writer.add_metadata({"/Title": title, "/Author": author})
    for drawing in pages:
        page = writer.add_blank_page(width=A4[0], height=A4[1])
        fonts = DictionaryObject()
        for name, font in (("/F1", "/Helvetica"), ("/F2", "/Helvetica-Bold")):
            fonts[NameObject(name)] = DictionaryObject({
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject(font),
                NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            })
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = ContentStream(None, writer)
        stream.set_data(("\n".join(drawing.commands) + "\n").encode("ascii"))
        page.replace_contents(stream)
    with path.open("wb") as output:
        writer.write(output)
