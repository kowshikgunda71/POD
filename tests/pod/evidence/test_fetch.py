import pytest

from pod.evidence.fetch import UnsafeFetchError, safe_fetch_bytes


@pytest.mark.asyncio
async def test_safe_fetch_rejects_http_url():
    with pytest.raises(UnsafeFetchError, match="only https"):
        await safe_fetch_bytes("http://example.com/image.png")


@pytest.mark.asyncio
async def test_safe_fetch_rejects_private_ip():
    with pytest.raises(UnsafeFetchError, match="unsafe fetch target"):
        await safe_fetch_bytes("https://127.0.0.1/image.png")
