"""One intact section per chunk; no arbitrary windows or forced overlap."""
from uuid import uuid4
from iat_rag_ingestion.models.document_models import DocumentChunk


def build_chunks(document):
    chunks = []
    units = list(document["sections"])
    # Keep unsectioned headers/context too; never silently discard extracted text.
    context = [s for s in document["structures"] if s["section_number"] is None]
    if context:
        units = [{"section_number": None, "section_name": "Document context",
                  "page_numbers": sorted({s["page_number"] for s in context if s["page_number"]}),
                  "structures": context}, *units]
    for unit in units:
        text = "\n\n".join(s["text"] for s in unit["structures"]).strip()
        if not text:
            continue
        chunk_id = "chunk-" + uuid4().hex
        metadata = {key: document[key] for key in (
            "document_id", "upload_id", "document_role", "filename", "file_hash")}
        metadata.update(analysis_id=document["upload_id"], chunk_id=chunk_id,
                        section_number=unit["section_number"], section_name=unit["section_name"],
                        page_numbers=unit["page_numbers"],
                        page_number=unit["page_numbers"][0] if unit["page_numbers"] else None,
                        chunking_strategy="section", embedding_model="qwen3-embedding:0.6b",
                        embedding_dimensions=1024)
        chunks.append(DocumentChunk(id=document["document_id"], chunk_id=chunk_id,
                                    text=text, augmented_text=text, metadata=metadata))
    if not chunks:
        raise ValueError("No chunks could be constructed from the document.")
    return chunks
