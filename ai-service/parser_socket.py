"""Linux identity and transport contract shared by the two private images."""
from http.client import HTTPConnection, HTTPException
from contextlib import contextmanager, nullcontext, suppress
from threading import Timer
import select
import time
import os
from pathlib import Path
import socket
import stat
import struct
import sys

import httpx

from parser_invocation import current
from parser_limits import MAX_ERROR, MAX_HEALTH, MAX_RESPONSE, decode_error, decode_object

# Protocol 3 requires B4 supervision plus bounded resources and strict response validation.
HEALTH = {"status": "ok", "protocol": "3", "containment": "landlock-seccomp-v1"}
PARSE_PATH = "/v3/contained/parse"

PARSER = (12001, 12001)
API = (12002, 12002)
SOCKET_GID = 12003
PATH = Path("/run/knowledge-parser/parser.sock")


def check_directory(directory: Path) -> os.stat_result:
    if sys.platform != "linux" or not directory.is_absolute() or directory.resolve(strict=True) != directory:
        raise PermissionError("Invalid parser socket directory")
    info = directory.lstat()
    if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (PARSER[0], SOCKET_GID)
            or stat.S_IMODE(info.st_mode) != 0o750):
        raise PermissionError("Unsafe parser socket directory")
    return info


def check_socket(path: Path) -> os.stat_result:
    info = path.lstat()
    if (not stat.S_ISSOCK(info.st_mode) or info.st_nlink != 1
            or (info.st_uid, info.st_gid) != (PARSER[0], SOCKET_GID) or stat.S_IMODE(info.st_mode) != 0o660):
        raise PermissionError("Unsafe parser socket")
    return info


def peer(connection: socket.socket) -> tuple[int, int]:
    # Linux struct ucred uses a signed pid and unsigned uid/gid. PIDs may be zero across PID namespaces.
    credentials = struct.Struct("iII")
    _, uid, gid = credentials.unpack(connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, credentials.size))
    return uid, gid


class ParserConnection(HTTPConnection):
    def __init__(self, path: Path, timeout: float):
        super().__init__("parser", timeout=timeout)
        self.path = path

    def connect(self) -> None:
        check_directory(self.path.parent)
        before = check_socket(self.path)
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(self.timeout)
            connection.connect(str(self.path))
            if peer(connection) != PARSER or not os.path.samestat(before, check_socket(self.path)):
                raise PermissionError("Parser peer changed")
        except BaseException:
            connection.close()
            raise
        self.sock = connection
        self.identity = before
        # Never transparently reconnect to a different peer after negotiation.
        self.auto_open = False


@contextmanager
def exchange_deadline(sock: socket.socket, deadline: float):
    # Inactivity timeouts alone restart for every partial header/body read.
    # Interrupt the descriptor even inside http.client's buffered reads.
    def interrupt():
        with suppress(OSError):
            sock.shutdown(socket.SHUT_RDWR)

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError()
    watchdog = Timer(remaining, interrupt)
    watchdog.daemon = True
    watchdog.start()
    try:
        yield
        if time.monotonic() >= deadline:
            raise TimeoutError()
    finally:
        watchdog.cancel()
        watchdog.join()


def read_body(response, maximum: int) -> bytes:
    # Both protocol-3 routes send a single uncompressed, length-delimited
    # JSON response. Do not let httpx implicitly decompress arbitrary data.
    lengths = response.headers.get_all("Content-Length", [])
    if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit()
            or response.getheader("Transfer-Encoding") is not None
            or response.getheader("Content-Encoding") is not None
            or response.length is None or response.length > maximum):
        raise HTTPException("Invalid parser response framing or size")
    return response.read()


class ParserTransport(httpx.BaseTransport):
    """A single health exchange and at most one upload on that exact stream."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.verified: ParserConnection | None = None

    def close(self):
        if self.verified is not None:
            self.verified.close()
            self.verified = None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        timeout = request.extensions["timeout"]
        deadline = time.monotonic() + timeout["read"]
        probe_request = request.method == "GET" and request.url.path == "/health"
        if probe_request:
            self.close()
            connection = ParserConnection(self.path, min(timeout["connect"], timeout["read"]))
        elif request.method == "POST" and request.url.path == PARSE_PATH and self.verified is not None:
            connection, self.verified = self.verified, None
        else:
            raise httpx.TransportError("Private parser negotiation required")
        try:
            if probe_request:
                connection.connect()
            else:
                check_directory(self.path.parent)
                if (connection.sock is None or peer(connection.sock) != PARSER
                        or not os.path.samestat(connection.identity, check_socket(self.path))):
                    raise PermissionError("Private parser changed")
            job = current.get()
            with (job.connected(connection.sock) if job else nullcontext(),
                  exchange_deadline(connection.sock, deadline)):
                connection.sock.settimeout(timeout["write"])
                connection.request(request.method, request.url.raw_path.decode("ascii"),
                                   body=request.read(), headers=dict(request.headers))
                # The parser returns one response after the worker exits. While waiting,
                # close this connection if another generation has taken the lease.
                if job and job.check_owner and request.method == "POST":
                    while not select.select([connection.sock], [], [], min(1, max(0, deadline - time.monotonic())))[0]:
                        job.check()
                        if time.monotonic() >= deadline:
                            raise TimeoutError()
                        job.check_owner()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                connection.sock.settimeout(remaining)
                with connection.getresponse() as response:
                    if response.status != 200:
                        body = read_body(response, MAX_ERROR)
                        decode_error(body)
                    else:
                        body = read_body(response, MAX_HEALTH if probe_request else MAX_RESPONSE)
                    result = httpx.Response(response.status, headers=response.getheaders(), content=body)
                    if probe_request and response.status == 200:
                        if response.will_close or connection.sock is None or decode_object(body, MAX_HEALTH, 1, 16) != HEALTH:
                            raise httpx.TransportError("Incompatible private parser")
                        self.verified = connection
                    return result
        except (HTTPException, OSError, RuntimeError, ValueError) as exc:
            raise httpx.TransportError("Private parser connection failed") from exc
        finally:
            if connection is not self.verified:
                connection.close()


def probe() -> None:
    connection = ParserConnection(PATH, 2)
    try:
        deadline = time.monotonic() + 2
        connection.connect()
        with exchange_deadline(connection.sock, deadline):
            connection.request("GET", "/health")
            with connection.getresponse() as response:
                if response.status != 200 or decode_object(read_body(response, MAX_HEALTH), MAX_HEALTH, 1, 16) != HEALTH:
                    raise RuntimeError("Private parser is not ready")
    finally:
        connection.close()
