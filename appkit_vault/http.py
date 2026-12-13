"""Request helpers shared by the REST API, the login routes and the UI."""

from typing import Annotated
from urllib.parse import parse_qsl

from fastapi import Depends, Request

MAX_BODY = 64 * 1024


class BodyTooLargeError(Exception):
    pass


async def read_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise BodyTooLargeError
    return bytes(body)


async def read_form(request: Request) -> dict[str, str]:
    """An urlencoded form; the vault accepts no file uploads."""
    content_type = request.headers.get("content-type", "")
    if not content_type.startswith("application/x-www-form-urlencoded"):
        return {}
    body = await read_body(request)
    return dict(parse_qsl(body.decode(errors="replace"), keep_blank_values=True))


def bearer_token(request: Request) -> str:
    """The token of an `Authorization: Bearer` header, or an empty string."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


Body = Annotated[bytes, Depends(read_body)]
Form = Annotated[dict[str, str], Depends(read_form)]
