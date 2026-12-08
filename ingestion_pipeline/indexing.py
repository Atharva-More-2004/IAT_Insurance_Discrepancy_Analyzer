"""Native IAT Oracle indexing with local embeddings, against the existing table."""
import os
import json
import math

from iat_rag_ingestion.components.indexers.base import BaseIndexer
from iat_rag_ingestion.components.indexers.oracle_indexer import OracleVectorIndexer
from iat_rag_ingestion.config.config_manager import DatabaseConfig, IndexingConfig
from iat_rag_ingestion.core.db_connection_manager import OracleDBConnectionManager
from local_embeddings import LocalQwenEmbeddings
from ingestion_pipeline.chunking import build_chunks

LABEL = "insurance_database"
TABLE = "INSURANCE_DOCUMENT_CHUNKS"


def decode_metadata(value):
    if hasattr(value, "read"):
        value = value.read()
    if isinstance(value, (str, bytes, bytearray)):
        value = json.loads(value)
    if not isinstance(value, dict):
        raise TypeError("Expected Oracle JSON metadata as an object or serialized JSON.")
    return value


class LocalOracleIndexer(OracleVectorIndexer):
    def __init__(self, database):
        BaseIndexer.__init__(self)
        self.config = IndexingConfig(embeddings={}, vector_store=LABEL, vector_precision="float32")
        self.db_config = database
        self.db_table_name = TABLE
        self.embeddings = LocalQwenEmbeddings()
        self.lexical_config = None
        self.stats = {"total_chunks": 0, "indexed_chunks": 0, "failed_chunks": 0}

    async def _embed_documents_with_auth_retry(self, texts):
        return await self.embeddings.aembed_documents(texts)


async def ingest_documents(documents):
    password = os.getenv("INSURANCE_DB_PASSWORD")
    if not password:
        raise RuntimeError("Set INSURANCE_DB_PASSWORD in the server terminal, or start with Start.ps1.")
    database = DatabaseConfig(user="SYSTEM", password=password,
        dsn=os.getenv("INSURANCE_DB_DSN", "localhost:1521/FREEPDB1"),
        embeddings_table_name=TABLE, secret_store=None)
    manager = await OracleDBConnectionManager.get_instance(LABEL, database, None)
    upload_id = documents[0]["upload_id"]
    chunks = [chunk for document in documents for chunk in build_chunks(document)]
    write_started = False
    try:
        identity = await manager.dql(LABEL, "SELECT USER AS U, SYS_CONTEXT('USERENV','CON_NAME') AS P FROM dual", {})
        if identity.iloc[0]["U"] != "SYSTEM" or identity.iloc[0]["P"] != "FREEPDB1":
            raise RuntimeError("Expected SYSTEM in FREEPDB1; no documents were written.")
        # Check the existing destination. Do not create or alter tables at runtime.
        await manager.dql(LABEL, f"SELECT id, text, preserved_original_text, embedding, metadata, created_at FROM {TABLE} WHERE 1=0", {})
        write_started = True
        stats = await LocalOracleIndexer(database).index(chunks)
        if stats["failed"] or stats["successful"] != len(chunks):
            raise RuntimeError("IAT indexing did not store every chunk.")
        stored = await manager.dql(LABEL,
            f"SELECT text, metadata, embedding FROM {TABLE} WHERE JSON_VALUE(metadata, '$.upload_id') = :upload_id",
            {"upload_id": upload_id})
        expected = {c.chunk_id: c for c in chunks}
        if len(stored) != len(chunks):
            raise RuntimeError("Stored chunk count differs from the submitted pair.")
        seen = set()
        for _, row in stored.iterrows():
            metadata = decode_metadata(row["METADATA"])
            key = metadata["chunk_id"]
            vector = row["EMBEDDING"]
            if key in seen or key not in expected or row["TEXT"] != expected[key].text:
                raise RuntimeError("Stored text or chunk identity verification failed.")
            if metadata != expected[key].metadata:
                raise RuntimeError("Stored metadata verification failed.")
            if len(vector) != 1024 or not any(vector) or not all(math.isfinite(float(v)) for v in vector):
                raise RuntimeError("Stored vector verification failed.")
            seen.add(key)
        for document in documents:
            document["chunk_count"] = sum(c.id == document["document_id"] for c in chunks)
        return {"table": "SYSTEM." + TABLE, "stored_chunks": len(chunks),
                "embedding_dimensions": 1024, "verified": True}
    except Exception:
        if write_started:
            # Native SDK writes commit batches. Remove only this new upload's rows
            # on failure, preserving all earlier uploads and workshop records.
            try:
                cleaned = await manager.dml_many(LABEL,
                    f"DELETE FROM {TABLE} WHERE JSON_VALUE(metadata, '$.upload_id') = :upload_id",
                    [{"upload_id": upload_id}])
                if not cleaned:
                    raise RuntimeError("Cleanup returned failure.")
            except Exception as cleanup_error:
                raise RuntimeError(f"Ingestion failed and cleanup failed. Inspect upload {upload_id} before retrying.") from cleanup_error
        raise
    finally:
        await manager.close_pool()
        OracleDBConnectionManager._instances.pop(LABEL, None)
