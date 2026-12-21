"""A one-way door out for the worker: an HTTPS proxy that reaches only the Claude API.

The worker reads untrusted files and has no internet by design. Picture descriptions from
Claude need one host, so the `egress` service (compose profile `claude`) runs this proxy on the
internal network and a network with a way out; the worker's `HTTPS_PROXY` points at it. It
accepts only `CONNECT` to the hosts in `A11Y_EGRESS_ALLOW` (default `api.anthropic.com:443`),
only to public addresses, and passes the encrypted bytes through without reading them.

    python -m a11y_engine.egress --port 3128
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import os
import socket

DEFAULT_ALLOW = "api.anthropic.com:443"
MAX_HEAD = 8192
CONNECT_TIMEOUT = 10.0
IDLE_TIMEOUT = 300.0


def allowed_hosts() -> set[str]:
    raw = os.environ.get("A11Y_EGRESS_ALLOW", DEFAULT_ALLOW)
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def _public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast


async def _resolve(host: str, port: int, allow_private: bool) -> str | None:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return None
    for *_, sockaddr in infos:
        address = str(sockaddr[0])
        if allow_private or _public(address):
            return address
    return None


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await asyncio.wait_for(reader.read(65536), IDLE_TIMEOUT)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    except (TimeoutError, ConnectionError, OSError):
        pass
    finally:
        writer.close()


async def _reply(writer: asyncio.StreamWriter, status: str) -> None:
    writer.write(f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
    await writer.drain()
    writer.close()


def make_handler(allow: set[str], allow_private: bool = False):  # type: ignore[no-untyped-def]
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), CONNECT_TIMEOUT)
        except (TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError):
            writer.close()
            return
        line = head.split(b"\r\n", 1)[0].decode("latin-1")
        parts = line.split()
        if len(parts) != 3 or parts[0] != "CONNECT":
            await _reply(writer, "405 Method Not Allowed")
            return
        target = parts[1].lower()
        host, _, port_text = target.rpartition(":")
        if target not in allow or not port_text.isdigit():
            print(f"refused {target}", flush=True)
            await _reply(writer, "403 Forbidden")
            return
        address = await _resolve(host, int(port_text), allow_private)
        if address is None:
            await _reply(writer, "502 Bad Gateway")
            return
        try:
            up_reader, up_writer = await asyncio.wait_for(
                asyncio.open_connection(address, int(port_text)), CONNECT_TIMEOUT
            )
        except (TimeoutError, OSError):
            await _reply(writer, "502 Bad Gateway")
            return
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    return handle


async def serve(host: str, port: int, allow: set[str], allow_private: bool = False) -> None:
    server = await asyncio.start_server(
        make_handler(allow, allow_private), host, port, limit=MAX_HEAD
    )
    print(f"egress proxy on {host}:{port}, allowing {', '.join(sorted(allow))}", flush=True)
    async with server:
        await server.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")  # noqa: S104 - inside the compose networks only
    ap.add_argument("--port", type=int, default=3128)
    args = ap.parse_args()
    asyncio.run(serve(args.host, args.port, allowed_hosts()))


if __name__ == "__main__":
    main()
