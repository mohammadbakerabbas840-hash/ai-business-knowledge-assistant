"""One bounded, reconstructed ClamAV request per connection, pinned to one slot."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path
import re
import signal
import struct
import time


ROUTE = Path("/etc/scan-route/active")
MAX_BYTES = 12 * 1024 * 1024
MAX_CONNECTIONS = 16
PORT = 3310


def selected_slot():
    with ROUTE.open("rb") as stream:
        match = re.fullmatch(rb"(blue|green) ([1-9][0-9]{0,9}) ([1-9][0-9]{9})\n?", stream.read(64))
    if not match:
        raise ValueError("Invalid slot metadata")
    return "scan-" + match[1].decode(), int(match[2]), int(match[3])


async def exchange(host, command, source=None):
    reader, writer = await asyncio.open_connection(host, PORT, limit=1024)
    try:
        writer.write(command)
        if source is not None:
            remaining = MAX_BYTES
            for _ in range(4097):
                length = struct.unpack("!I", await source.readexactly(4))[0]
                if length > min(65536, remaining):
                    raise ValueError("Invalid frame length")
                remaining -= length
                data = await source.readexactly(length)
                writer.write(struct.pack("!I", length) + data)
                await writer.drain()
                if not length:
                    break
            else:
                raise ValueError("Too many frames")
        return await reader.readuntil(b"\0")
    finally:
        writer.close()


async def relay(reader, writer):
    if await reader.readexactly(1) != b"z":
        return
    command = b"z" + await reader.readuntil(b"\0")
    if command not in (b"zPING\0", b"zVERSION\0", b"zINSTREAM\0"):
        return
    host, serial, stamp = selected_slot()
    version = await exchange(host, b"zVERSION\0")
    match = re.fullmatch(rb"ClamAV [^/\x00]+/([0-9]+)/([^\x00]+)\x00", version)
    if not match or int(match[1]) != serial:
        return
    signed = datetime.strptime(match[2].decode("ascii"), "%a %b %d %H:%M:%S %Y")
    if signed.replace(tzinfo=timezone.utc).timestamp() != stamp or not 0 <= int(time.time()) - stamp <= 86400:
        return
    if command == b"zPING\0":
        result = await exchange(host, b"zPING\0")
    elif command == b"zINSTREAM\0":
        result = await exchange(host, b"zINSTREAM\0", reader)
    else:
        result = version
    writer.write(result)
    await writer.drain()


async def serve():
    stopping = asyncio.Event()
    clients = set()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stopping.set)

    async def connection(reader, writer):
        task = asyncio.current_task()
        try:
            if stopping.is_set() or len(clients) >= MAX_CONNECTIONS:
                return
            clients.add(task)
            async with asyncio.timeout(14):
                await relay(reader, writer)
        except (ValueError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            # A close without a valid clamd response is a failure for the AI client.
            pass
        finally:
            clients.discard(task)
            writer.close()

    async with await asyncio.start_server(connection, "0.0.0.0", PORT, limit=256, backlog=16):
        await stopping.wait()
    if clients:
        await asyncio.gather(*clients)


if __name__ == "__main__":
    asyncio.run(serve())
