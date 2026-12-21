"""The worker's only way out reaches the allowed host and nothing else."""

from __future__ import annotations

import asyncio

from a11y_engine.egress import DEFAULT_ALLOW, allowed_hosts, make_handler


async def _echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    data = await reader.read(100)
    writer.write(b"echo:" + data)
    await writer.drain()
    writer.close()


async def _ask(port: int, request: bytes, then: bytes = b"") -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(request)
    await writer.drain()
    head = await reader.readuntil(b"\r\n\r\n")
    if b" 200 " in head and then:
        writer.write(then)
        await writer.drain()
        head += await reader.read(100)
    writer.close()
    return head


def test_only_the_allowed_host_is_reached() -> None:
    async def run() -> None:
        echo = await asyncio.start_server(_echo, "127.0.0.1", 0)
        eport = echo.sockets[0].getsockname()[1]
        allow = {f"127.0.0.1:{eport}", f"localhost:{eport}"}
        proxy = await asyncio.start_server(make_handler(allow, allow_private=True), "127.0.0.1", 0)
        pport = proxy.sockets[0].getsockname()[1]
        ok = await _ask(pport, f"CONNECT 127.0.0.1:{eport} HTTP/1.1\r\n\r\n".encode(), b"hi")
        assert ok.startswith(b"HTTP/1.1 200") and ok.endswith(b"echo:hi")
        no = await _ask(pport, b"CONNECT example.org:443 HTTP/1.1\r\n\r\n")
        assert no.startswith(b"HTTP/1.1 403")
        get = await _ask(pport, b"GET http://example.org/ HTTP/1.1\r\n\r\n")
        assert get.startswith(b"HTTP/1.1 405")
        # private addresses are refused unless a test allows them
        strict = await asyncio.start_server(make_handler(allow), "127.0.0.1", 0)
        sport = strict.sockets[0].getsockname()[1]
        priv = await _ask(sport, f"CONNECT localhost:{eport} HTTP/1.1\r\n\r\n".encode())
        assert priv.startswith(b"HTTP/1.1 502")
        for s in (echo, proxy, strict):
            s.close()

    asyncio.run(run())


def test_default_allows_only_the_claude_api(monkeypatch) -> None:
    monkeypatch.delenv("A11Y_EGRESS_ALLOW", raising=False)
    assert allowed_hosts() == {DEFAULT_ALLOW} == {"api.anthropic.com:443"}
