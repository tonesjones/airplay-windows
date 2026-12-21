"""Find a TV's AirPlay port by asking it directly, for when it stops announcing itself.

After a session ends, the Samsung UNU710D can stay silent over mDNS for minutes while it still
answers on its AirPlay port. That port changes on every TV reboot, so scan the whole range.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Iterator
from itertools import chain

INFO_REQUEST = b"GET /info RTSP/1.0\r\nCSeq: 1\r\n\r\n"


async def _is_airplay(ip: str, port: int, timeout: float) -> bool:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout)
    except (OSError, TimeoutError):
        return False
    try:
        writer.write(INFO_REQUEST)
        await writer.drain()
        head = await asyncio.wait_for(reader.read(512), 1.5)
        return b"AirTunes" in head
    except (OSError, TimeoutError):
        return False
    finally:
        writer.close()


async def _scan(ip: str, ports: Iterable[int], batch: int, timeout: float) -> int | None:
    remaining = iter(ports)

    async def worker() -> int | None:
        for port in remaining:
            if await _is_airplay(ip, port, timeout):
                return port
        return None

    tasks = [asyncio.create_task(worker()) for _ in range(batch)]
    try:
        for next_done in asyncio.as_completed(tasks):
            if port := await next_done:
                return port
        return None
    finally:
        for task in tasks:
            task.cancel()


def likely_first() -> Iterator[int]:
    """Every port a TV could use, starting with the range the Samsung has always picked from."""
    return chain(range(32768, 61000), range(1024, 32768), range(61000, 65536))


def find_port(
    ip: str,
    last_port: int = 0,
    ports: Iterable[int] | None = None,
    batch: int = 1000,
    timeout: float = 0.5,
) -> int | None:
    """Return a port on ip that answers like an AirPlay receiver, stopping at the first, or None.

    last_port is tried on its own first: unless the TV restarted, it's still the right one.
    """

    async def search() -> int | None:
        if last_port and await _is_airplay(ip, last_port, 2.0):
            return last_port
        return await _scan(ip, likely_first() if ports is None else ports, batch, timeout)

    return asyncio.run(search())
