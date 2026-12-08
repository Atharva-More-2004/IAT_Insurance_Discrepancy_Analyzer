# Insurance ingestion workspace

## Run

From this folder run `.\Start.ps1`. It privately prompts for the SYSTEM password and uses the shared workshop interpreter `..\.venv\Scripts\python.exe`. Open http://127.0.0.1:8002/ui/. Stop the old server before restarting. No password is saved to disk.

Run `.\Start.ps1 -Verify` to ingest both supplied sample pairs through the real upload route in-process, using live Ollama and Oracle. Successful test rows remain in the database. Each run receives distinct upload IDs.

## Flow and configuration

UI uploads two PDFs -> IAT Service router -> native IAT PDFParser -> complete-section chunks -> local qwen3-embedding:0.6b -> native IAT OracleVectorIndexer -> stored-data verification -> UI.

Destination: SYSTEM.INSURANCE_DOCUMENT_CHUNKS in FREEPDB1; DSN localhost:1521/FREEPDB1. The existing table is never created or altered by the app. INSURANCE_DB_PASSWORD is required; INSURANCE_DB_DSN optionally overrides the DSN when starting manually. Ollama defaults to http://localhost:11434; OLLAMA_URL overrides it. Vectors are 1024-dimensional FLOAT32. No cloud inference is used.

Sections and tables are kept intact, with no forced overlap or arbitrary size splitting. Unsectioned document context is preserved separately. Each supplied document produces nine section chunks and one context chunk. Numbered-heading recognition is designed for these documents; other layouts require validation. Oversized sections fail visibly if the embedding model cannot accept them; input truncation is disabled.

Chunks carry upload_id/analysis_id, document ID/role, filename/hash, section details, page references, chunk ID and embedding model/dimensions. Future retrieval must filter by pair ID. Repeated uploads are separate ingestions; automatic content deduplication is not implemented.

Successful indexing is followed by readback checks of text, metadata, chunk identity and finite nonzero 1024-dimensional vectors. The SDK commits writes before verification. On failure, compensating cleanup deletes only this newly generated upload ID; a cleanup failure requires inspecting that ID before retrying. Earlier uploads are preserved.

## Repository structure

- frontend/: upload, progress and extracted-page preview.
- service_pipeline/: IATApp, IATRouter, upload validation and serialized ingestion.
- ingestion_pipeline/pdf_parser.py: native IAT parsing plus table rows and section grouping.
- ingestion_pipeline/chunking.py: section-preserving IAT DocumentChunk construction.
- ingestion_pipeline/indexing.py: local embeddings with native IAT indexing and Oracle verification.
- local_embeddings.py: local Ollama adapter from Repo 4.
- tests/: four-policy parser regression tests and live full-ingestion verifier.
- requirements.txt: unchanged Repo 4 workshop baseline.

Parser regression tests: `& ..\.venv\Scripts\python.exe -B -m unittest discover -s tests -v`.

Uploads require exactly two PDFs, at most 20 MB each. OCR is not enabled. Extracted text and vectors persist in Oracle; original PDFs are not retained by application code. No analysis agent or premium conclusion is included yet. No sign-in is included; bind to loopback for local testing.


## Analysis and follow-up chat

Restart with `.\Start.ps1`, upload the previous/current pair, wait for verified ingestion, then click Analyse policies. Background analysis reports its real stage on the same screen. The report shows premiums, changes, Python-calculated contributing factors, unresolved conflicts, original-page sources and chat.

Initial analysis uses IAT Retrieval to read all required numbered sections from each document, then invokes the PremiumCalculator through an IAT-built tool. IAT Agent SDK executes a bounded single-agent graph using local qwen3:4b for the explanation. This deliberately uses application-enforced retrieval/calculation before generation rather than an unrestricted model tool loop. The two prompts are in agent_pipeline/prompts.py. Calculator rules are explicitly limited to the supplied synthetic document format and validated against the extracted rule text; no external insurance rules are assumed.

Chat uses local qwen3-embedding:0.6b with the same query adapter as ingestion/retrieval, searches four candidates per document with mandatory upload/role filters, and supplies the verified report plus only the last two exchanges to Qwen. Questions cannot select another pair. Calculation requests beyond the prepared report are declined by prompt rather than evaluated as arbitrary code. Source IDs are checked against supplied evidence; this is not a general semantic hallucination detector.

Analysis sessions and chat live in server memory, with one serialized local model queue. Duplicate clicks reuse an existing running/completed analysis; failed analyses may be explicitly retried. A server restart requires a fresh upload for a new verified session. Sessions are not shared across workers: keep --workers 1. No new DB tables are needed.

`Start.ps1 -Verify` now tests ingestion, analysis and chat for both pairs with live Oracle/Ollama. It can take several minutes. Its test uploads remain stored. The regular unittest suite uses real PDFs and controlled model/database fixtures; it is not a substitute for that credentialed live test.

The installed qwen3:4b identifies as Qwen3-4B-Thinking-2507. The application requests schema-constrained JSON to avoid reasoning-only, token-limited responses, then displays only the answer and validated source IDs. It does not change the installed model template. Amounts are displayed as INR. LLM wording remains model-generated; inspect the Python report and supporting passages for the exact findings.
"# IAT_Insurance_Discrepancy_Analyzer" 
