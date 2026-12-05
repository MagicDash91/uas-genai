"""Load PDF/PPTX documents into Postgres document_pages (producer side of the knowledge-base CDC pipeline).

Only changed pages are written, so re-running on the same files creates no events and no re-embedding.
Usage:  python cdc/load_documents.py                  every PDF/PPTX in knowledge/
        python cdc/load_documents.py path/to/a.pdf    specific files
        python cdc/load_documents.py --delete NAME    remove a document (all its pages)
        python cdc/load_documents.py --list
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app import documents, pgstore  # noqa: E402


def load(path: Path) -> dict:
    units = documents.load_units([path])
    kind = documents.SUPPORTED[path.suffix.lower()]
    return pgstore.upsert_document(path.name, kind, [(u["page"], u["text"]) for u in units])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*", type=Path)
    ap.add_argument("--delete", metavar="NAME")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.delete:
        print(f"{args.delete}: deleted {pgstore.delete_document(args.delete)} page(s)")
    elif args.list:
        for name, kind, pages in pgstore.list_documents():
            print(f"{pages:>4} {kind:<4} {name}")
    else:
        for p in args.files or documents.list_documents():
            print(f"{p.name}: {load(p)}")


if __name__ == "__main__":
    main()
