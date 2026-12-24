"""Splits policy files by heading and indexes them. Run: python -m app.rag.ingest"""

import re
from pathlib import Path

from app.rag import store
from app.rag.embeddings import embed

POLICY_DIR = Path(__file__).resolve().parents[2] / "data" / "policies"


def chunk_markdown(text: str, source: str) -> list[dict]:
    """One chunk per heading; the document title is kept for context."""
    title, heading, lines, chunks = "", "", [], []

    def flush() -> None:
        body = "\n".join(lines).strip()
        if body:
            name = " - ".join(p for p in (title, heading) if p)
            chunks.append({"source": source, "heading": heading or title, "text": f"{name}\n{body}"})
        lines.clear()

    for line in text.splitlines():
        m = re.match(r"(#{1,3})\s+(.*)", line)
        if not m:
            lines.append(line)
            continue
        flush()
        if len(m.group(1)) == 1:
            title, heading = m.group(2).strip(), ""
        else:
            heading = m.group(2).strip()
    flush()
    return chunks


def ingest(policy_dir: Path = POLICY_DIR) -> int:
    chunks = [
        c for f in sorted(policy_dir.glob("*.md"))
        for c in chunk_markdown(f.read_text(encoding="utf-8"), f.name)
    ]
    if not chunks:
        raise RuntimeError(f"No policy text found in {policy_dir}")
    store.recreate(chunks, embed([c["text"] for c in chunks]))
    return len(chunks)


if __name__ == "__main__":
    print(f"Indexed {ingest()} chunks")