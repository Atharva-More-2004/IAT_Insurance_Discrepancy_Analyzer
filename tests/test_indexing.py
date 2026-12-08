import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pandas as pd
from ingestion_pipeline import indexing


class IndexingTests(unittest.IsolatedAsyncioTestCase):
    def test_metadata_formats(self):
        value = {"chunk_id": "test"}
        for input_value in (value, json.dumps(value), json.dumps(value).encode(), io.StringIO(json.dumps(value))):
            self.assertEqual(indexing.decode_metadata(input_value), value)
        with self.assertRaises(TypeError):
            indexing.decode_metadata([])

    async def run_ingestion(self, serialized=False, fail=False, cleanup_ok=True):
        chunk = SimpleNamespace(chunk_id="chunk-test", id="doc-test", text="Premium table",
                                metadata={"chunk_id": "chunk-test", "upload_id": "upload-test"})
        row = {"TEXT": chunk.text,
               "METADATA": json.dumps(chunk.metadata) if serialized else chunk.metadata,
               "EMBEDDING": [0.1] * (3 if fail else 1024)}
        manager = SimpleNamespace(
            dql=AsyncMock(side_effect=[pd.DataFrame([{"U": "SYSTEM", "P": "FREEPDB1"}]),
                                      pd.DataFrame(), pd.DataFrame([row])]),
            dml_many=AsyncMock(return_value=cleanup_ok), close_pool=AsyncMock())
        documents = [{"upload_id": "upload-test", "document_id": "doc-test"}]
        with patch.dict("os.environ", {"INSURANCE_DB_PASSWORD": "test-only"}), \
             patch.object(indexing.OracleDBConnectionManager, "get_instance", AsyncMock(return_value=manager)), \
             patch.object(indexing, "build_chunks", return_value=[chunk]), \
             patch.object(indexing, "LocalOracleIndexer") as indexer:
            indexer.return_value.index = AsyncMock(return_value={"successful": 1, "failed": 0})
            if fail:
                with self.assertRaisesRegex(RuntimeError, "cleanup failed" if not cleanup_ok else "vector verification"):
                    await indexing.ingest_documents(documents)
                manager.dml_many.assert_awaited_once_with(
                    indexing.LABEL,
                    "DELETE FROM INSURANCE_DOCUMENT_CHUNKS WHERE JSON_VALUE(metadata, '$.upload_id') = :upload_id",
                    [{"upload_id": "upload-test"}])
            else:
                result = await indexing.ingest_documents(documents)
                self.assertTrue(result["verified"])
                self.assertEqual(documents[0]["chunk_count"], 1)
                manager.dml_many.assert_not_awaited()
            manager.close_pool.assert_awaited_once()

    async def test_dictionary_metadata_readback(self):
        await self.run_ingestion()

    async def test_serialized_metadata_readback(self):
        await self.run_ingestion(serialized=True)

    async def test_failed_verification_cleans_only_current_upload(self):
        await self.run_ingestion(fail=True)

    async def test_cleanup_failure_identifies_upload(self):
        await self.run_ingestion(fail=True, cleanup_ok=False)
