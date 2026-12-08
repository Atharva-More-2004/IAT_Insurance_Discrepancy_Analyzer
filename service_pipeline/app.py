"""Multipart PDF upload -> IAT Service router -> IAT Ingestion PDFParser."""
import asyncio
from pathlib import Path
from uuid import uuid4

from fastapi import File, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ConfigDict
from iat_service.iat_app import IATApp
from iat_service.router import IATRouter
from iat_service.models import IATAppRouters, IATResponse, IATRouterArgs, IATServiceConfig

from ingestion_pipeline.pdf_parser import parse_pdf
from ingestion_pipeline.indexing import ingest_documents
from agent_pipeline.service import verified_uploads, router_configs


MAX_FILE_BYTES = 20 * 1024 * 1024


class UploadResponse(IATResponse):
    model_config = ConfigDict(alias_generator=None, populate_by_name=True)
    status: str
    upload_id: str
    documents: list[dict]
    ingestion: dict


async def read_pdf(upload: UploadFile) -> tuple[bytes, str]:
    name = (upload.filename or "document.pdf").replace("\\", "/").rsplit("/", 1)[-1]
    if not name.lower().endswith(".pdf"):
        raise HTTPException(415, "Upload PDF files only.")
    data = await upload.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, f"{name}: maximum file size is 20 MB.")
    if not data or b"%PDF-" not in data[:1024]:
        raise HTTPException(415, f"{name}: this file does not appear to be a PDF.")
    return data, name


class UploadService:
    def __init__(self):
        self.lock = asyncio.Lock()

    async def parse_pair(self, first: UploadFile, second: UploadFile) -> UploadResponse:
        try:
            first_data, first_name = await read_pdf(first)
            second_data, second_name = await read_pdf(second)
            upload_id = "upload-" + uuid4().hex
            documents = []
            async with self.lock:
                for data, name, role in ((first_data, first_name, "document_1"),
                                         (second_data, second_name, "document_2")):
                    try:
                        result = await asyncio.to_thread(parse_pdf, data, name, upload_id, role)
                    except ValueError as error:
                        raise HTTPException(422, f"{name}: {error}") from error
                    except Exception as error:
                        raise HTTPException(500, f"{name}: PDF extraction failed. Check the server logs.") from error
                    documents.append(result)
                try:
                    ingestion = await ingest_documents(documents)
                except Exception as error:
                    self_error = str(error)
                    if "INSURANCE_DB_PASSWORD" in self_error:
                        raise HTTPException(503, self_error) from error
                    raise HTTPException(503, "Ingestion failed. Check Oracle, Ollama and the server logs.") from error
            verified_uploads.add(upload_id)
            return UploadResponse(status="INGESTED", upload_id=upload_id, documents=documents, ingestion=ingestion)
        finally:
            await first.close()
            await second.close()


class UploadRouter(IATRouter):
    async def __call__(
        self, document_1: UploadFile = File(...), document_2: UploadFile = File(...),
    ) -> UploadResponse:
        return await self.additional_kwargs["upload_service"].parse_pair(document_1, document_2)


service = UploadService()
config = IATServiceConfig(routers={
    "upload": IATAppRouters(
        label="upload", router_class=UploadRouter,
        router_args=IATRouterArgs(path="/api/documents", methods=["POST"], response_model=UploadResponse),
        additional_kwargs={"upload_service": service},
    ),
})
config.routers.update(router_configs())
iat_application = IATApp(config=config, router_args=list(config.routers.values()),
                         middlewares=[], shutdown_hooks={}, health_checks_calls={})
app = iat_application.app
app.title = "Insurance Document Workspace"
app.version = "0.1.0"


@app.get("/", include_in_schema=False)
async def home():
    return RedirectResponse("/ui/")


app.mount("/ui", StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend", html=True), name="ui")
