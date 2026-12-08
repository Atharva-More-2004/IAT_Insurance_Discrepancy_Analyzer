"""Parse uploaded bytes; deliberately stop before chunking or indexing."""
from hashlib import sha256
from uuid import uuid4
import csv
import io
import re

from iat_rag_ingestion.components.parsers.strategies.pdf.pdf_parser import PDFParser
from iat_rag_ingestion.config.config_manager import ParserConfig
from iat_rag_ingestion.models.document_models import RawDocument


SECTION_HEADING = re.compile(r"^(\d{1,2})\.\s+([A-Za-z].+)$")


def organize_sections(parsed):
    """Keep native tables intact and associate content with numbered headings.

    Unnumbered content is retained as document context, never guessed into a
    section. This groups evidence; it does not split it into embedding chunks.
    """
    structures, sections = [], []
    current = None

    def append(kind, text, metadata):
        if not text.strip():
            return
        item = {"type": kind, "page_number": metadata.get("page_number"),
                "text": text, "section_number": current["section_number"] if current else None,
                "section_name": current["section_name"] if current else None,
                "metadata": dict(metadata)}
        if kind == "table":
            rows = list(csv.reader(io.StringIO(text), delimiter="|"))
            item["table_rows"] = rows
            if rows and any(len(row) != len(rows[0]) for row in rows):
                raise ValueError("A table has inconsistent column counts; review the source PDF.")
        structures.append(item)
        if current:
            current["structures"].append(item)
            page = item["page_number"]
            if page is not None and page not in current["page_numbers"]:
                current["page_numbers"].append(page)

    for structure in parsed.structures:
        # A new page's header is context, not part of the preceding section.
        if structures and structure.metadata.get("page_number") != structures[-1]["page_number"]:
            current = None
        if structure.structure_type != "text":
            append(structure.structure_type, structure.content, structure.metadata)
            continue
        buffer = []
        for line in structure.content.splitlines():
            heading = SECTION_HEADING.match(line.strip())
            if heading:
                append("text", "\n".join(buffer), structure.metadata)
                buffer = []
                current = {"section_number": int(heading[1]), "section_name": heading[2],
                           "page_numbers": [], "structures": []}
                sections.append(current)
            buffer.append(line)
        append("text", "\n".join(buffer), structure.metadata)
    return structures, sections


def parse_pdf(content: bytes, filename: str, upload_id: str, role: str) -> dict:
    document_id = "doc-" + uuid4().hex
    raw = RawDocument(
        id=document_id, content=content, format="pdf",
        metadata={"document_id": document_id, "upload_id": upload_id,
                  "document_role": role, "filename": filename,
                  "file_hash": sha256(content).hexdigest(), "path": filename},
    )
    parser = PDFParser(ParserConfig(
        enable_partitioning=False,
        parsers_config={"pdf": {"parser_engine": "pdfplumber", "enable_images": False}},
    ))
    parsed = parser.parse(raw)
    if parsed.metadata.get("error"):
        raise ValueError("The PDF could not be parsed. Check that it is valid and not password protected.")
    structures, sections = organize_sections(parsed)
    if not structures:
        raise ValueError("No readable text was found. Scanned PDFs need OCR, which is not enabled in this stage.")
    return {**raw.metadata, "size_bytes": len(content),
            "extracted_pages": len({s["page_number"] for s in structures if s["page_number"] is not None}),
            "character_count": sum(len(s["text"]) for s in structures),
            "table_count": sum(s["type"] == "table" for s in structures),
            "sections": sections, "structures": structures}
