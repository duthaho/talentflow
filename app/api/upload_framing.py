"""Bound multipart bodies before parsing can spool untrusted files."""

from fastapi import HTTPException, Request

MULTIPART_OVERHEAD_BYTES = 65536


def require_upload_length(request: Request, max_bytes: int) -> int:
    """Validate framing without touching the receive channel; return the body cap."""
    cap = max_bytes + MULTIPART_OVERHEAD_BYTES
    length = request.headers.get("content-length", "")
    if (
        request.headers.get("transfer-encoding") is not None
        or not length.isascii()
        or not length.isdigit()
    ):
        raise HTTPException(411, "An explicit Content-Length is required")
    if len(length) > 20 or int(length) > cap:
        raise HTTPException(413, "Upload is too large")
    return cap


async def read_upload_body(request: Request, cap: int) -> None:
    """Count actual bytes too; never cache an over-limit chunk or start parsing it."""
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > cap:
            raise HTTPException(413, "Upload is too large")
        body.extend(chunk)
    # Starlette's form parser replays the bounded cache through Request.stream().
    request._body = bytes(body)
