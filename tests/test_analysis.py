import asyncio
from pathlib import Path
import unittest
from unittest.mock import AsyncMock,patch
import httpx
from ingestion_pipeline.pdf_parser import parse_pdf
from ingestion_pipeline.chunking import build_chunks
from agent_pipeline.calculator import calculate
from agent_pipeline import service
from service_pipeline.app import app


def evidence_for(pair):
    evidence=[]
    for index,year in enumerate(pair,1):
        path=Path.home()/'Downloads'/f'XYZ_Health_Insurance_Renewal_{year}.pdf'
        document=parse_pdf(path.read_bytes(),path.name,'test-pair',f'document_{index}')
        evidence.extend({'text':c.text,'metadata':c.metadata} for c in build_chunks(document))
    return evidence


class AnalysisTests(unittest.IsolatedAsyncioTestCase):
    def test_calculator_and_sources(self):
        for pair,outcome,difference in [((2023,2024),'Increase justified','8590.40'),
                                        ((2025,2026),'Further investigation required','3540.00')]:
            report=calculate(evidence_for(pair))
            self.assertEqual(report['outcome'],outcome)
            self.assertEqual(report['difference'],difference)
            self.assertEqual(len(report['sources']),18)
            self.assertEqual(len({s['id'] for s in report['sources']}),18)
        reversed_evidence=evidence_for((2024,2023))
        with self.assertRaisesRegex(ValueError,'precede'):
            calculate(reversed_evidence)

    async def test_session_gate_and_chat_pair_binding(self):
        evidence=evidence_for((2023,2024))
        service.verified_uploads.add('test-pair')
        with patch.object(service,'retrieve',AsyncMock(return_value=evidence)) as retrieve, \
             patch.object(service,'explain',AsyncMock(return_value='Verified explanation [document_2-S8].')):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                denied=await client.post('/api/analysis',json={'upload_id':'unverified'})
                self.assertEqual(denied.status_code,404)
                first=await client.post('/api/analysis',json={'upload_id':'test-pair'})
                self.assertEqual(first.status_code,200)
                key=first.json()['analysis_id']
                await asyncio.gather(*list(service.tasks))
                status=await client.get('/api/analysis/'+key)
                self.assertEqual(status.json()['status'],'COMPLETE')
                repeated=await client.post('/api/analysis',json={'upload_id':'test-pair'})
                self.assertEqual(repeated.json()['analysis_id'],key)
                for question in ('Why?','What changed?','Explain the discount.'):
                    reply=await client.post('/api/chat',json={'analysis_id':key,'message':question})
                    self.assertEqual(reply.status_code,200)
                    self.assertEqual(retrieve.await_args.args[0],'test-pair')
                self.assertEqual(len(service.sessions[key]['history']),2)
                blank=await client.post('/api/chat',json={'analysis_id':key,'message':' '})
                self.assertEqual(blank.status_code,422)
                unknown=await client.post('/api/chat',json={'analysis_id':'other','message':'Why?'})
                self.assertEqual(unknown.status_code,409)
