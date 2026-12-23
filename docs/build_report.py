"""Build docs/LAPORAN_TEKNIS.docx from docs/LAPORAN_TEKNIS.md (python-docx; no pandoc needed).

Supports what the report uses: # headings, paragraphs, - / 1. lists, | tables |, ``` code blocks, images
![alt](path), **bold**, `code` and [text](url) (rendered as text).

    python docs/build_report.py
"""
import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

HERE = Path(__file__).resolve().parent
SRC, OUT = HERE / "LAPORAN_TEKNIS.md", HERE / "LAPORAN_TEKNIS.docx"
INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|(?<![\w*])\*[^*\s][^*]*\*(?![\w*]))")
STRUCTURAL = re.compile(r"^(#{1,3}\s|```|\||!\[|>|\s*[-*]\s+|\s*\d+\.\s+)")


def add_inline(par, text: str, size: float | None = None, bold: bool = False):
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**"):
            run = par.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`"):
            run = par.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.font.color.rgb = RGBColor(0x8B, 0x1E, 0x3F)
        elif part.startswith("["):
            m = re.match(r"\[([^\]]+)\]\(([^)]+)\)", part)
            run = par.add_run(m.group(1))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = par.add_run(part[1:-1])
            run.italic = True
        else:
            run = par.add_run(part)
        if size:
            run.font.size = Pt(size)
        if bold:
            run.bold = True


def shade(cell, hex_fill: str):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tc_pr.append(shd)


def add_table(doc, rows: list[list[str]]):
    header, body = rows[0], rows[1:]
    table = doc.add_table(rows=len(body) + 1, cols=len(header))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    size = 8 if len(header) >= 6 else 9
    for r, row in enumerate([header, *body]):
        for c in range(len(header)):
            cell = table.cell(r, c)
            cell.paragraphs[0].text = ""
            add_inline(cell.paragraphs[0], row[c] if c < len(row) else "", size=size, bold=(r == 0))
            if r == 0:
                shade(cell, "D9E2F3")
    doc.add_paragraph()


def join_wrapped(lines: list[str]) -> list[str]:
    """Markdown soft wraps: a prose line that is not structural continues the previous paragraph, list item or
    quote. Code blocks are kept as they are."""
    out, in_code = [], False
    for line in lines:
        if line.startswith("```"):
            in_code = not in_code
            out.append(line)
            continue
        continuation = (not in_code and line.strip() and out and out[-1].strip() and not out[-1].startswith(("```", "|", "#", "!["))
                        and not STRUCTURAL.match(line))
        if not in_code and out and line.startswith(">") and out[-1].startswith(">"):
            out[-1] = out[-1] + " " + line.lstrip("> ").strip()
        elif continuation:
            prev = out[-1]
            out[-1] = prev + " " + (line.lstrip("> ").strip() if prev.startswith(">") else line.strip())
        else:
            out.append(line)
    return out


def split_row(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def main():
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Cm(2.2))
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(11)
    for lvl, size in ((1, 16), (2, 13), (3, 11.5)):
        st = doc.styles[f"Heading {lvl}"]
        st.font.name, st.font.size, st.font.bold = "Calibri", Pt(size), True
        st.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)

    lines = join_wrapped(SRC.read_text(encoding="utf-8").splitlines())
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            p = doc.add_paragraph()
            run = p.add_run("\n".join(block))
            run.font.name, run.font.size = "Consolas", Pt(8.5)
        elif line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            rows = [split_row(line)]
            i += 2
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            add_table(doc, rows)
            continue
        elif m := re.match(r"^(#{1,3})\s+(.*)", line):
            if len(m.group(1)) == 1 and i == 0:
                doc.add_heading(m.group(2), level=0)
            else:
                doc.add_heading(m.group(2), level=len(m.group(1)))
        elif m := re.match(r"^!\[[^\]]*\]\(([^)]+)\)", line):
            img = (HERE / m.group(1)).resolve() if not Path(m.group(1)).is_absolute() else Path(m.group(1))
            if img.exists():
                doc.add_picture(str(img), width=Cm(16))
        elif m := re.match(r"^\s*[-*]\s+(.*)", line):
            add_inline(doc.add_paragraph(style="List Bullet"), m.group(1))
        elif m := re.match(r"^\s*\d+\.\s+(.*)", line):
            add_inline(doc.add_paragraph(style="List Number"), m.group(1))
        elif line.startswith(">"):
            p = doc.add_paragraph()
            add_inline(p, line.lstrip("> "))
            p.paragraph_format.left_indent = Cm(0.8)
            for r in p.runs:
                r.italic = True
        elif line.strip():
            add_inline(doc.add_paragraph(), line)
        i += 1
    doc.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
