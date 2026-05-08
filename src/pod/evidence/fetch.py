import ipaddress
import socket
from urllib.parse import urlparse

import httpx


class UnsafeFetchError(RuntimeError):
    pass


def _validate_public_host(hostname: str) -> None:
    try:
        ip = ipaddress.ip_address(hostname)
        addresses = [ip]
    except ValueError:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except socket.gaierror as exc:
            raise UnsafeFetchError(f"could not resolve host: {hostname}") from exc
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]

    for address in addresses:
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_reserved
            or address.is_unspecified
        ):
            raise UnsafeFetchError(f"unsafe fetch target: {hostname}")


async def safe_fetch_bytes(
    url: str,
    *,
    max_bytes: int = 10_000_000,
    allowed_content_types: tuple[str, ...] = (),
) -> tuple[bytes, str]:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise UnsafeFetchError("only https URLs with a hostname are fetchable")

    _validate_public_host(parsed.hostname)

    async with httpx.AsyncClient(
        timeout=30.0,
        follow_redirects=False,
    ) as client:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            content_type = (
                response.headers.get("content-type", "").split(";")[0].lower()
            )
            if allowed_content_types and content_type not in allowed_content_types:
                raise UnsafeFetchError(f"unexpected content type: {content_type}")

            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise UnsafeFetchError("response exceeded fetch byte cap")
                chunks.append(chunk)

    return b"".join(chunks), content_type
