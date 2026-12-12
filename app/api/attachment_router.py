from uuid import uuid4

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routing import APIRouter
from app.api.schemas import AttachmentPolicyResponse, AttachmentResponse
from app.api.upload_framing import read_upload_body, require_upload_length
from app.modules.attachments.application.attachment_service import (
    ALLOWED_CONTENT_TYPES,
    AttachmentNotFoundError,
    AttachmentService,
    AttachmentTooLargeError,
    CandidateNotFoundError,
    InvalidAttachmentError,
    MalwareScannerUnavailableError,
    MalwareScanRejectedError,
    UploadAttachmentCommand,
)
from app.modules.attachments.infrastructure.filesystem_storage import build_scanner
from app.modules.attachments.infrastructure.sqlalchemy_repository import (
    SqlAlchemyAttachmentRepository,
    SqlAlchemyAuditRecorder,
    SqlAlchemyUnitOfWork,
)
from app.modules.identity.security import ActorContext, require
from app.shared.attachment_storage import build_attachment_storage
from app.shared.database import SessionDep
from app.shared.settings import Settings

router = APIRouter(
    prefix="/v1/candidate-cases/{candidate_case_id}/attachments", tags=["attachments"]
)
policy_router = APIRouter(tags=["attachments"])


@policy_router.get("/v1/attachment-policy", response_model=AttachmentPolicyResponse)
def get_attachment_policy(
    request: Request,
    actor: ActorContext = Depends(require("tenant:read")),
) -> AttachmentPolicyResponse:
    del actor
    return AttachmentPolicyResponse(
        max_bytes=request.app.state.runtime_settings.attachment_max_bytes,
        allowed_content_types=sorted(ALLOWED_CONTENT_TYPES),
    )


def _service(request: Request, session: SessionDep) -> AttachmentService:
    runtime_settings: Settings = request.app.state.runtime_settings
    return AttachmentService(
        repository=SqlAlchemyAttachmentRepository(session),
        storage=build_attachment_storage(runtime_settings),
        scanner=build_scanner(
            mode=runtime_settings.attachment_scan_mode,
            command=runtime_settings.attachment_scan_command,
            clamav_host=runtime_settings.attachment_clamav_host,
            clamav_port=runtime_settings.attachment_clamav_port,
        ),
        audit=SqlAlchemyAuditRecorder(session),
        unit_of_work=SqlAlchemyUnitOfWork(session),
        max_bytes=runtime_settings.attachment_max_bytes,
    )


@router.post(
    "",
    response_model=AttachmentResponse,
    status_code=status.HTTP_201_CREATED,
    description="Idempotency-Key is ignored for multipart uploads.",
    responses={
        411: {
            "description": "An explicit valid Content-Length without Transfer-Encoding is required"
        },
        413: {"description": "Attachment file or multipart body exceeds the upload limit"},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file", "document_type"],
                        "properties": {
                            "file": {"type": "string", "format": "binary"},
                            "document_type": {"type": "string"},
                        },
                    }
                }
            },
        }
    },
)
async def upload_attachment(
    candidate_case_id: str,
    request: Request,
    service: AttachmentService = Depends(_service),
    actor: ActorContext = Depends(require("candidate:attachment")),
) -> AttachmentResponse:
    max_bytes = request.app.state.runtime_settings.attachment_max_bytes
    cap = require_upload_length(request, max_bytes)
    await read_upload_body(request, cap)
    try:
        async with request.form(max_files=1, max_fields=1, max_part_size=65536) as form:
            file = form.get("file")
            document_type = form.get("document_type")
            if (
                any(len(form.getlist(key)) > 1 for key in form)
                or not isinstance(file, UploadFile)
                or not isinstance(document_type, str)
            ):
                raise HTTPException(422, "A file and document_type are required")
            content = await file.read(max_bytes + 1)
            if len(content) > max_bytes:
                raise HTTPException(413, "Attachment is too large")
            filename = file.filename or ""
            content_type = file.content_type or ""
    except StarletteHTTPException as error:
        if error.status_code == 400:
            raise HTTPException(422, "Invalid attachment form") from error
        raise
    try:
        attachment = await run_in_threadpool(
            service.upload,
            UploadAttachmentCommand(
                tenant_id=actor.tenant_id,
                candidate_case_id=candidate_case_id,
                document_type=document_type,
                filename=filename,
                content_type=content_type,
                content=content,
                actor_id=actor.actor_id,
                correlation_id=request.headers.get("X-Correlation-Id") or str(uuid4()),
            ),
        )
    except CandidateNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate case not found"
        ) from error
    except (InvalidAttachmentError, AttachmentTooLargeError, MalwareScanRejectedError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except MalwareScannerUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Attachment malware scanner is unavailable",
        ) from error
    return _response(attachment)


@router.get("", response_model=list[AttachmentResponse])
def list_attachments(
    candidate_case_id: str,
    service: AttachmentService = Depends(_service),
    actor: ActorContext = Depends(require("candidate:attachment")),
) -> list[AttachmentResponse]:
    try:
        attachments = service.list(candidate_case_id=candidate_case_id, tenant_id=actor.tenant_id)
    except CandidateNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate case not found"
        ) from error
    return [_response(attachment) for attachment in attachments]


@router.get("/{attachment_id}/download", response_model=None)
def download_attachment(
    candidate_case_id: str,
    attachment_id: str,
    request: Request,
    service: AttachmentService = Depends(_service),
    actor: ActorContext = Depends(require("candidate:attachment")),
) -> Response:
    try:
        attachment, download = service.download(
            attachment_id=attachment_id,
            candidate_case_id=candidate_case_id,
            tenant_id=actor.tenant_id,
            actor_id=actor.actor_id,
            correlation_id=request.headers.get("X-Correlation-Id") or str(uuid4()),
            expires_in_seconds=request.app.state.runtime_settings.attachment_download_ttl_seconds,
        )
    except AttachmentNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found"
        ) from error
    except FileNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_410_GONE, detail="Attachment content is unavailable"
        ) from error
    if download.presigned_url:
        return RedirectResponse(
            download.presigned_url, status_code=status.HTTP_307_TEMPORARY_REDIRECT
        )
    if download.local_path:
        return FileResponse(
            download.local_path, media_type=attachment.content_type, filename=attachment.filename
        )
    raise RuntimeError("Attachment storage returned no download location")


def _response(attachment: object) -> AttachmentResponse:
    return AttachmentResponse.model_validate(attachment, from_attributes=True)
