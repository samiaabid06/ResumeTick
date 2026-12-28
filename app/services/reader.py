"""Turns a PDF or Word file into a list of resume lines."""

import io
import re

from docx import Document
from docx.table import Table
from pypdf import PdfReader

HEADINGS = {
    "summary": [
        "summary",
        "professional summary",
        "career summary",
        "profile",
        "objective",
        "career objective",
        "about me",
        "about",
    ],
    "experience": [
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "internship",
        "internships",
        "work history",
    ],
    "projects": ["projects", "academic projects", "personal projects", "key projects", "project"],
    "skills": [
        "skills",
        "technical skills",
        "key skills",
        "core skills",
        "skills and tools",
        "tools",
        "technologies",
    ],
    "education": [
        "education",
        "academic background",
        "qualifications",
        "academics",
        "educational qualifications",
    ],
    "other": [
        "certifications",
        "certificates",
        "achievements",
        "awards",
        "languages",
        "interests",
        "hobbies",
        "activities",
        "extracurricular activities",
        "declaration",
        "links",
        "contact",
        "publications",
        "courses",
        "volunteering",
        "positions of responsibility",
        "personal details",
        "references",
    ],
}
LOOKUP = {name: section for section, names in HEADINGS.items() for name in names}
BULLET = re.compile(r"^\s*(?:[•●▪■◦‣∙·*➢✓\uf0b7\x7f]|[-–—](?=\s))\s*")


class CannotRead(Exception):
    """The message is shown to the person."""


def read_file(filename: str, data: bytes) -> str:
    name = filename.lower()
    try:
        if name.endswith(".pdf") and data.startswith(b"%PDF"):
            pages = PdfReader(io.BytesIO(data)).pages
            text = "\n".join(p.extract_text() or "" for p in list(pages)[:10])
        elif name.endswith(".docx") and data.startswith(b"PK"):
            text = _docx(data)
        else:
            raise CannotRead("Please choose a PDF or Word (.docx) file.")
    except CannotRead:
        raise
    except Exception as err:
        raise CannotRead(
            "This file could not be opened. Check it isn't damaged or password protected."
        ) from err
    text = text.replace("\x00", "")[:40000]
    if len(text.split()) < 30:
        raise CannotRead(
            "There is almost no text in this file. If it is a scan or a picture, export it again from Word or Google Docs."
        )
    return text


def _docx(data: bytes) -> str:
    out = []
    for block in Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                seen = []  # merged cells repeat, so keep each once
                for cell in row.cells:
                    if cell.text.strip() and cell.text not in seen:
                        seen.append(cell.text)
                out += seen
        else:
            style = (block.style.name if block.style else "") or ""
            out.append(("• " if style.startswith("List") and block.text.strip() else "") + block.text)
    return "\n".join(out)


def heading_of(line: str):
    return LOOKUP.get(re.sub(r"[^a-z ]", "", line.lower().replace("&", "and")).strip())


def split_lines(text: str) -> list[dict]:
    """Each line gets its section and kind: heading, bullet or text. Wrapped bullets are joined."""
    lines, section = [], "top"
    lone_bullet = False  # some PDFs put the bullet symbol on a line of its own
    for raw in text.splitlines():
        clean = re.sub(r"\s+", " ", raw).strip()
        if not clean:
            continue
        found = heading_of(clean)
        if found:
            section = found
            lines.append({"text": clean, "section": section, "kind": "heading"})
            continue
        is_bullet = bool(BULLET.match(clean)) or lone_bullet
        clean = BULLET.sub("", clean).strip()
        lone_bullet = not clean
        if not clean:
            continue
        last = lines[-1] if lines else None
        if not is_bullet and last and last["section"] == section and _continues(last, clean):
            last["text"] += " " + clean
            continue
        lines.append({"text": clean, "section": section, "kind": "bullet" if is_bullet else "text"})
    return lines[:250]


def _continues(last: dict, line: str) -> bool:
    """Is this line the wrapped end of the one before it?"""
    if last["kind"] == "heading" or last["text"].endswith((".", "!", "?")):
        return False
    long_enough = len(last["text"]) > 55
    if last["kind"] == "bullet":
        return line[0].islower() or line[0].isdigit() and long_enough
    return last["section"] == "summary" and long_enough or line[0].islower() and long_enough
