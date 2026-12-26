"""A request body or upload over its limit is a 413, whether its length was declared, missing or wrong."""

from __future__ import annotations

import asyncio
import io
from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Request, UploadFile
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

from src.safe_files.safe_body import CHUNK_BYTES, limited_body, limited_json, limited_upload
from tests.api.security._security_contract import assert_oversized_body_refused

LIMIT = CHUNK_BYTES + 100


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()

    @app.post("/body")
    async def body(request: Request) -> int:
        return len(await limited_body(request, LIMIT))

    @app.post("/json")
    async def parsed(request: Request) -> object:
        try:
            return await limited_json(request, 20)
        except ValueError:
            return "not JSON"

    @app.post("/upload")
    async def upload(file: UploadFile) -> int:
        return len(await limited_upload(file, LIMIT))

    return TestClient(app)


def _request(chunks: list[bytes], headers: dict[str, str]) -> tuple[Request, list[bytes]]:
    """A request that hands out `chunks`, and the list of those not asked for yet."""
    waiting = list(chunks)

    async def receive() -> dict[str, object]:
        chunk = waiting.pop(0)
        return {"type": "http.request", "body": chunk, "more_body": bool(waiting)}

    raw = [(k.encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "method": "POST", "headers": raw}, receive), waiting


def test_an_oversized_body_is_refused_declared_and_streamed(client: TestClient) -> None:
    assert_oversized_body_refused(lambda content: client.post("/body", content=content).status_code, limit=LIMIT)


def test_a_body_at_the_limit_is_read_whole(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        yield b"x" * CHUNK_BYTES
        yield b"x" * 100

    assert client.post("/body", content=b"x" * LIMIT).json() == LIMIT
    assert client.post("/body", content=chunks()).json() == LIMIT


def test_a_declared_length_is_refused_before_a_byte_is_read() -> None:
    request, waiting = _request([b"x"], {"content-length": "11"})
    with pytest.raises(HTTPException) as refused:
        asyncio.run(limited_body(request, 10))
    assert refused.value.status_code == 413 and waiting == [b"x"]


@pytest.mark.parametrize("declared", ["1", "-5", "many"])
def test_a_wrong_declared_length_does_not_raise_the_limit(declared: str) -> None:
    request, waiting = _request([b"x" * 8, b"x" * 8, b"x" * 8], {"content-length": declared})
    with pytest.raises(HTTPException) as refused:
        asyncio.run(limited_body(request, 10))
    assert refused.value.status_code == 413 and len(waiting) == 1, "reading stops at the limit"


def test_json_is_parsed_and_a_bad_body_is_a_value_error(client: TestClient) -> None:
    assert client.post("/json", content=b'{"a": [1]}').json() == {"a": [1]}
    assert client.post("/json", content=b"{").json() == "not JSON"
    assert client.post("/json", content=b"\xff\xfe\xfa").json() == "not JSON"
    assert client.post("/json", content=b'"' + b"x" * 30 + b'"').status_code == 413


def test_an_oversized_upload_is_refused_declared_and_streamed(client: TestClient) -> None:
    def post(size: int, streamed: bool) -> int:
        built = client.build_request("POST", "/upload", files={"file": ("a.bin", b"x" * size)})
        whole = built.read()
        content = iter([whole]) if streamed else whole
        return client.post("/upload", content=content, headers={"content-type": built.headers["content-type"]}).status_code

    for streamed in (False, True):
        assert post(LIMIT, streamed) == 200
        assert post(LIMIT + 1, streamed) == 413


def test_an_upload_of_unknown_size_is_counted_as_it_is_read() -> None:
    source = io.BytesIO(b"x" * (LIMIT * 3))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(limited_upload(UploadFile(source, size=None), LIMIT))
    assert refused.value.status_code == 413 and source.tell() == LIMIT + 1
    assert asyncio.run(limited_upload(UploadFile(io.BytesIO(b"x" * LIMIT)), LIMIT)) == b"x" * LIMIT


def test_a_body_can_be_read_again_after_a_limited_read() -> None:
    async def read_twice() -> None:
        request, _ = _request([b'{"a": ', b"1}"], {})
        assert await limited_json(request, 20) == {"a": 1}
        assert await limited_json(request, 20) == {"a": 1}
        assert await request.body() == b'{"a": 1}'

    asyncio.run(read_twice())


@pytest.mark.parametrize("first", [limited_body, None])
def test_a_later_read_keeps_to_its_own_smaller_limit(first: object) -> None:
    async def read_twice() -> None:
        request, _ = _request([b"x" * 8], {})
        await (limited_body(request, 10) if first else request.body())
        with pytest.raises(HTTPException) as refused:
            await limited_body(request, 4)
        assert refused.value.status_code == 413

    asyncio.run(read_twice())
