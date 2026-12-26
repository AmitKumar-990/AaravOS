import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring


def inspect_document(path: Path) -> str:
    """Bounded, read-only previews. Never follow relationships or extract files."""
    if path.stat().st_size > 4_000_000:
        raise ValueError("Document too large")
    if path.suffix == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(path, strict=True)
        if reader.is_encrypted or len(reader.pages) > 50:
            raise ValueError("Unsupported PDF")
        return "\n".join(page.extract_text()[:3000] for page in reader.pages[:10])[:12000]
    if path.suffix in {".txt", ".md", ".csv", ".json"}:
        with path.open("rb") as file:
            text = file.read(64001)
        if len(text) > 64000:
            raise ValueError("Text too large")
        value = text.decode("utf-8-sig")
        if path.suffix == ".csv":
            rows = csv.reader(io.StringIO(value))
            return "\n".join(" | ".join(row) for row in rows)[:12000]
        if path.suffix == ".json":
            return json.dumps(json.loads(value), ensure_ascii=False, indent=2)[:12000]
        return value[:12000]
    parts: list[str] = []
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 500 or sum(i.file_size for i in entries) > 12_000_000:
            raise ValueError("Archive budget exceeded")
        for entry in entries:
            name = entry.filename
            if path.suffix == ".pptx" and name == "ppt/printerSettings/printerSettings1.bin":
                continue  # Inert print configuration. Never open it.
            if (
                "\\" in name
                or ":" in name
                or name.startswith("/")
                or ".." in name.split("/")
                or entry.flag_bits & 1
                or name.lower().endswith(".bin")
            ):
                raise ValueError("Unsafe archive")
            if not (
                (path.suffix == ".docx" and name == "word/document.xml")
                or (
                    path.suffix == ".pptx"
                    and name.startswith("ppt/slides/slide")
                    and name.endswith(".xml")
                )
                or (
                    path.suffix == ".xlsx"
                    and (
                        name == "xl/sharedStrings.xml"
                        or (name.startswith("xl/worksheets/sheet") and name.endswith(".xml"))
                    )
                )
            ):
                continue
            if entry.file_size > 1_000_000:
                raise ValueError("Part too large")
            tree = fromstring(archive.read(entry), forbid_dtd=True)
            parts.append(
                name
                + "\n"
                + " ".join(
                    node.text
                    for node in tree.iter()
                    if node.text and node.tag.rsplit("}", 1)[-1] in ("t", "v")
                )
            )
    if not parts:
        raise ValueError("Unsupported document")
    return "Raw text and stored values (sheet indices unresolved)\n" + "\n".join(parts)[:12000]
