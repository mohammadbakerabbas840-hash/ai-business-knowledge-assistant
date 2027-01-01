"""Cancellation for one HTTP invocation, propagated through the thread pool."""
import asyncio
from contextlib import contextmanager, suppress
from contextvars import ContextVar
import socket
from threading import Event, Lock
from typing import Callable

from starlette.concurrency import run_in_threadpool


class ParserUnavailable(RuntimeError):
    pass


class Invocation:
    def __init__(self):
        self.stopped = Event()
        self.lock = Lock()
        self.connection: socket.socket | None = None
        self.check_owner: Callable[[], None] | None = None

    def cancel(self):
        self.stopped.set()
        with self.lock:
            if self.connection is not None:
                # close() alone need not interrupt another thread blocked in recv().
                with suppress(OSError):
                    self.connection.shutdown(socket.SHUT_RDWR)

    def check(self):
        if self.stopped.is_set():
            raise ParserUnavailable("Parser invocation cancelled.")

    @contextmanager
    def connected(self, connection: socket.socket):
        with self.lock:
            self.check()
            self.connection = connection
        try:
            yield
        finally:
            with self.lock:
                self.connection = None


current: ContextVar[Invocation | None] = ContextVar("parser_invocation", default=None)


def checkpoint():
    job = current.get()
    if job is not None:
        job.check()


# Strong references survive cancellation of ASGI handlers, including repeated
# cancellation while a worker thread is still terminating its process group.
_inflight: set[asyncio.Task] = set()


def _finished(task):
    _inflight.discard(task)
    if not task.cancelled():
        task.exception()  # Observe late failures even if the request is gone.


async def drain():
    if _inflight:
        await asyncio.wait(tuple(_inflight))


async def run_connected(request, function, *args):
    """After the body is consumed, watch this caller only, never an upload's browser."""
    job = Invocation()
    reset = current.set(job)

    async def watch():
        try:
            while True:
                if (await request.receive())["type"] == "http.disconnect":
                    break
        finally:
            job.cancel()

    monitor = asyncio.create_task(watch())
    work = asyncio.create_task(run_in_threadpool(function, *args))
    _inflight.add(work)
    work.add_done_callback(_finished)
    try:
        return await asyncio.shield(work)
    finally:
        job.cancel()
        current.reset(reset)
        monitor.cancel()
        with suppress(asyncio.CancelledError):
            await monitor
        if not work.done():
            # Give the thread its TERM/KILL/reap window. The private server
            # independently drains unfinished tasks against its global deadline.
            await asyncio.wait({work}, timeout=1.7)
