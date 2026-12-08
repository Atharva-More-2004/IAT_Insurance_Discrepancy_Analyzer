"""Live upload-to-Oracle check; inserts two independently identified pairs."""
import asyncio
from pathlib import Path
import httpx
from service_pipeline.app import app


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=600) as client:
        for pair in ((2023, 2024), (2025, 2026)):
            files = {}
            for index, year in enumerate(pair, 1):
                path = Path.home() / "Downloads" / f"XYZ_Health_Insurance_Renewal_{year}.pdf"
                files[f"document_{index}"] = (path.name, path.read_bytes(), "application/pdf")
            response = await client.post("/api/documents", files=files)
            if response.status_code != 200:
                raise RuntimeError(f"Pair {pair}: HTTP {response.status_code}: {response.text}")
            result = response.json()
            assert result["status"] == "INGESTED" and result["ingestion"]["verified"]
            assert all(d["table_count"] == 8 and len(d["sections"]) == 9 for d in result["documents"])
            assert result["ingestion"]["stored_chunks"] == sum(d["chunk_count"] for d in result["documents"])
            print("PASS", pair, result["upload_id"], result["ingestion"], flush=True)
            started=await client.post('/api/analysis',json={'upload_id':result['upload_id']})
            started.raise_for_status()
            job=started.json()
            previous_stage=None
            for _ in range(300):
                if job['stage']!=previous_stage:
                    print('ANALYSIS',pair,job['stage'],flush=True);previous_stage=job['stage']
                if job['status']!='RUNNING':break
                await asyncio.sleep(1)
                response=await client.get('/api/analysis/'+job['analysis_id'])
                response.raise_for_status();job=response.json()
            assert job['status']=='COMPLETE',job
            expected='Increase justified' if pair[0]==2023 else 'Further investigation required'
            assert job['report']['outcome']==expected,job['report']['outcome']
            print('PASS analysis:',pair,expected,flush=True)
            chat=await client.post('/api/chat',json={'analysis_id':job['analysis_id'],
                'message':'Why did the medical loading change, and what evidence supports your finding?'})
            chat.raise_for_status()
            assert chat.json()['answer'] and chat.json()['analysis_id']==job['analysis_id']
            print('PASS pair-scoped follow-up chat:',pair,flush=True)


if __name__ == "__main__":
    asyncio.run(main())
