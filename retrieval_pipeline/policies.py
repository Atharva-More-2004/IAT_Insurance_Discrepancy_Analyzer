import os
import json
from iat_common.db import OracleDB
from iat_common.models.database import IATDBConfig
from iat_rag_retrieval.models import RetrievalQueryConfig
from iat_rag_retrieval.retriever import IATRAGRetriever
from local_embeddings import LocalQwenEmbeddings


async def retrieve(upload_id, question=None):
    password = os.getenv('INSURANCE_DB_PASSWORD')
    if not password:
        raise RuntimeError('Start the server with Start.ps1 to supply database credentials.')
    vector = await LocalQwenEmbeddings().aembed_query(question) if question else None
    db = OracleDB(IATDBConfig(user='SYSTEM', password=password,
        dsn=os.getenv('INSURANCE_DB_DSN', 'localhost:1521/FREEPDB1')), auth_config=None)
    evidence = []
    try:
        for role in ('document_1', 'document_2'):
            score = '1 - VECTOR_DISTANCE(embedding, TO_VECTOR(:v,1024,FLOAT32), COSINE)' if vector else '1'
            config = RetrievalQueryConfig(
                query=f"""SELECT id AS CHUNK_ID, text AS CONTENT, metadata AS METADATA,
                    {score} AS SCORE FROM INSURANCE_DOCUMENT_CHUNKS
                    WHERE JSON_VALUE(metadata,'$.upload_id')=:pair
                    AND JSON_VALUE(metadata,'$.document_role')=:role
                    AND JSON_VALUE(metadata,'$.section_number') IS NOT NULL
                    ORDER BY SCORE DESC, id FETCH FIRST :lim ROWS ONLY""",
                params={'pair': upload_id, 'role': role, 'lim': 4 if vector else 30,
                        **({'v': json.dumps(vector)} if vector else {})},
                content_col='CONTENT', additional_metadata_cols=['METADATA'])
            results = await IATRAGRetriever(db).fetch_result_single_retrieval(config)
            for result in results:
                metadata = result.result_metadata['METADATA']
                if not isinstance(metadata, dict): metadata = json.loads(metadata)
                if metadata.get('upload_id') != upload_id or metadata.get('document_role') != role:
                    raise RuntimeError('Retrieved evidence does not match the selected pair.')
                evidence.append({'text': result.content, 'metadata': metadata})
        for role in ('document_1', 'document_2'):
            items = [x for x in evidence if x['metadata']['document_role'] == role]
            if not items or len({x['metadata']['document_id'] for x in items}) != 1:
                raise ValueError('The selected pair must contain exactly one previous and one current policy.')
        return evidence
    finally:
        await db.close(force=True)
