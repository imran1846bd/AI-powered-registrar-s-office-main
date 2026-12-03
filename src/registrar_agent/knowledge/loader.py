"""Knowledge source loading: parse Markdown documents into searchable chunks."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Chunk:
    """One section of a knowledge-base document."""

    source: str
    title: str
    section: str
    text: str
    effective: str
    url: str

    @property
    def citation(self) -> str:
        return f"{self.title} › {self.section}"


def _split_header(raw: str) -> tuple[dict[str, str], str]:
    if not raw.startswith("---"):
        return {}, raw
    _, header, body = raw.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, body


def load_chunks(root: str | Path) -> list[Chunk]:
    """Read every Markdown file under root (except archive/) and split at ## headings."""
    root = Path(root)
    chunks: list[Chunk] = []
    for path in sorted(root.rglob("*.md")):
        relative = path.relative_to(root)
        if "archive" in relative.parts:
            continue
        meta, body = _split_header(path.read_text(encoding="utf-8"))
        title = meta.get("title", path.stem.replace("_", " ").title())
        section, lines = "Overview", []

        def flush() -> None:
            text = " ".join(line.strip() for line in lines if line.strip())
            if text:
                chunks.append(Chunk(
                    source=str(relative),
                    title=title,
                    section=section,
                    text=text,
                    effective=meta.get("effective", ""),
                    url=meta.get("source", ""),
                ))

        for line in body.splitlines():
            if line.startswith("## "):
                flush()
                section, lines = line[3:].strip(), []
            elif not line.startswith("# "):
                lines.append(line)
        flush()
    return chunks
