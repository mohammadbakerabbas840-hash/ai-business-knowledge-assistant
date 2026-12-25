"""Bind a private Unix listener before handing it to Uvicorn. Linux only."""
import asyncio
from contextlib import ExitStack, contextmanager
import fcntl
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from weakref import WeakSet

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from retrieval import setting

import parser_socket as ipc
from parser_invocation import drain
from parser_process import STOPPING, fail_closed

SHUTDOWN_SECONDS = 2.5
MAX_CONNECTIONS = 8


class BoundedProtocol(H11Protocol):
    """Cover incomplete headers and blocked response drains outside ASGI."""

    def connection_made(self, transport):
        super().connection_made(transport)
        budget = setting("PARSER_TIMEOUT_SECONDS", 35, 1, 120) + 5
        self.expiry = self.loop.call_later(budget, transport.abort)

    def connection_lost(self, exc):
        self.expiry.cancel()
        super().connection_lost(exc)


class PrivateListener(socket.socket):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only the event loop calls accept. Reserve before asyncio schedules
        # connection_made, including a burst of clients without any headers.
        self.clients = WeakSet()

    def accept(self):
        connection, address = super().accept()
        try:
            # The parser itself runs its container health check. Group membership alone is insufficient.
            if (ipc.peer(connection) in (ipc.API, ipc.PARSER)
                    and sum(client.fileno() >= 0 for client in self.clients) < MAX_CONNECTIONS):
                self.clients.add(connection)
                return connection, address
        except OSError:
            pass
        connection.close()
        # End this asyncio accept batch without handing the client to the HTTP protocol.
        raise BlockingIOError("Parser admission denied")


def remove_stale(path: Path) -> None:
    try:
        old = ipc.check_socket(path)
    except FileNotFoundError:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        try:
            probe.connect(str(path))
        except ConnectionRefusedError:
            if os.path.samestat(old, ipc.check_socket(path)):
                path.unlink()
                return
    raise RuntimeError("Parser socket is already in use or changed")


@contextmanager
def listener(path: Path):
    if (os.geteuid(), os.getegid()) != ipc.PARSER or ipc.SOCKET_GID not in (os.getegid(), *os.getgroups()):
        raise PermissionError("Unexpected parser identity")
    directory = ipc.check_directory(path.parent)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(directory, os.fstat(fd)):
            raise PermissionError("Parser socket directory changed")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        remove_stale(path)
        with PrivateListener(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            mask = os.umask(0o177)
            try:
                server.bind(str(path))
            finally:
                os.umask(mask)
            # Pin the just-bound inode. Never chmod/chown a link or a replacement pathname.
            node = os.open(path.name, os.O_PATH | os.O_NOFOLLOW, dir_fd=fd)
            try:
                info = os.fstat(node)
                if (not stat.S_ISSOCK(info.st_mode) or info.st_nlink != 1
                        or (info.st_uid, info.st_gid) != ipc.PARSER):
                    raise PermissionError("Unexpected bound socket identity")
                pinned = f"/proc/self/fd/{node}"
                os.chown(pinned, -1, ipc.SOCKET_GID)
                os.chmod(pinned, 0o660)
                if not os.path.samestat(info, ipc.check_socket(path)):
                    raise PermissionError("Parser socket replaced")
            finally:
                os.close(node)
            # asyncio calls listen only after all ownership and mode checks succeeded.
            try:
                yield server
            finally:
                try:
                    if os.path.samestat(info, ipc.check_socket(path)):
                        path.unlink()
                except FileNotFoundError:
                    pass
    finally:
        os.close(fd)


class ParserServer(uvicorn.Server):
    def __init__(self, config, resources):
        super().__init__(config)
        self.resources = resources

    async def shutdown(self, sockets=None):
        # Lifespan teardown is too late: Uvicorn waits for active requests first.
        STOPPING.set()
        try:
            async with asyncio.timeout(SHUTDOWN_SECONDS):
                # Idle and partial bodies cannot keep shutdown waiting for the
                # caller. Closing the transport also wakes disconnect monitors.
                for connection in tuple(self.server_state.connections):
                    connection.transport.close()
                await super().shutdown(sockets=sockets)
                await drain()
        except TimeoutError:
            # Only this dedicated parser process uses this server. Avoid
            # hanging in interpreter thread joins after the drain deadline.
            try:
                fail_closed()
                self.resources.close()
            finally:
                os._exit(1)
        finally:
            # Uvicorn re-raises SIGTERM before run() returns. Remove only the
            # verified listener inode while its directory lock is still held.
            self.resources.close()


def verify_containment():
    # Probe in a child. The supervisor must remain able to reap every job.
    with TemporaryDirectory(prefix="parser-probe-") as directory:
        env = {k: os.environ[k] for k in ("OCR_TESSERACT", "OCR_PDFTOPPM") if k in os.environ}
        subprocess.run([sys.executable, "-E", "-s", str(Path(__file__).with_name("parser_sandbox.py"))],
                       env=dict(env, TMPDIR=directory), stdin=subprocess.DEVNULL, check=True, timeout=3)


def serve(path: Path = ipc.PATH):
    verify_containment()
    config = uvicorn.Config("parser_api:app", loop="asyncio", http=BoundedProtocol, limit_concurrency=MAX_CONNECTIONS,
                            timeout_graceful_shutdown=1.8, access_log=False)
    with ExitStack() as resources:
        server = resources.enter_context(listener(path))
        ParserServer(config, resources).run(sockets=[server])


if __name__ == "__main__":
    serve()
