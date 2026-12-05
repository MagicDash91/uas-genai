"""Load the knowledge base: PDF pages and PowerPoint slides -> text units with source + page/slide number."""
import logging
from pathlib import Path

from pptx import Presentation
from pypdf import PdfReader

from . import config

SUPPORTED = {".pdf": "pdf", ".pptx": "pptx"}
logging.getLogger("pypdf").setLevel(logging.ERROR)  # some theses have broken xref tables: harmless, very noisy


def list_documents() -> list[Path]:
    config.KNOWLEDGE_DIR.mkdir(exist_ok=True)
    return sorted(p for p in config.KNOWLEDGE_DIR.iterdir() if p.suffix.lower() in SUPPORTED)


def _pdf_pages(path: Path) -> list[dict]:
    out = []
    for i, page in enumerate(PdfReader(str(path)).pages, 1):
        text = (page.extract_text() or "").replace("\x00", "")
        if text.strip():
            out.append({"source": path.name, "page": i, "kind": "pdf", "text": text})
    return out


def _slide_text(slide) -> str:
    parts = []
    for shape in slide.shapes:
        if shape.has_text_frame and shape.text_frame.text.strip():
            parts.append(shape.text_frame.text.strip())
        elif getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:  # tables become "a | b | c" lines so numbers stay with their labels
                parts.append(" | ".join(c.text.strip() for c in row.cells))
    if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
        parts.append("Speaker notes: " + slide.notes_slide.notes_text_frame.text.strip())
    return "\n".join(parts)


def _pptx_slides(path: Path) -> list[dict]:
    out = []
    for i, slide in enumerate(Presentation(str(path)).slides, 1):
        text = _slide_text(slide)
        if text.strip():
            out.append({"source": path.name, "page": i, "kind": "pptx", "text": text})
    return out


def load_units(paths: list[Path] | None = None) -> list[dict]:
    units = []
    for p in paths or list_documents():
        units += _pdf_pages(p) if p.suffix.lower() == ".pdf" else _pptx_slides(p)
    return units


def save_upload(name: str, content: bytes) -> Path:
    safe = Path(name).name  # strip any directory parts
    if Path(safe).suffix.lower() not in SUPPORTED:
        raise ValueError("Only .pdf and .pptx files are supported")
    dest = config.KNOWLEDGE_DIR / safe
    dest.write_bytes(content)
    try:
        load_units([dest])
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise ValueError(f"Could not read {safe}: {e}") from e
    return dest
