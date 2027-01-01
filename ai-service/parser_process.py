"""Run document parsing with bounded execution and a minimal child environment."""
import json
import logging
import os
from pathlib import Path
import selectors
import signal
import subprocess
import time
from tempfile import TemporaryDirectory, TemporaryFile
import sys
from threading import BoundedSemaphore, Event, Lock

from contextlib import nullcontext
from parser_limits import MAX_RESPONSE, decode_result
from parser_invocation import ParserUnavailable, checkpoint

from documents import DocumentError
from retrieval import setting

WORKER = Path(__file__).with_name("parser_worker.py")
SLOTS = BoundedSemaphore(2)
FORWARDED_SETTINGS = (
    "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "RAG_CHUNK_CHARS", "RAG_OVERLAP_CHARS",
    "OCR_TESSERACT", "OCR_PDFTOPPM", "OCR_LANGUAGES", "TESSDATA_PREFIX",
)


def parse_document(filename: str, content: bytes) -> list[tuple[str, str]]:
    return [(location, text) for location, text in run_worker(filename, content, [])["chunks"]]


def analyze_document(filename: str, content: bytes, options: dict) -> dict:
    encoded = json.dumps(options, ensure_ascii=False).encode("utf-8")
    if len(encoded) > 2500:
        raise DocumentError("Invalid spreadsheet request.")
    return run_worker(filename, encoded + b"\n" + content, ["--analytics"], options)["analytics"]


# Set by the private server before Uvicorn starts draining open requests.
STOPPING = Event()
# No in-process reset. Only replacement of the parser container is supported.
UNHEALTHY = Event()
ADMISSION = Lock()
TERM_GRACE = 0.35
KILL_GRACE = 1.0


def fail_closed(reason="cleanup unconfirmed"):
    with ADMISSION:
        UNHEALTHY.set()
    logging.getLogger("uvicorn.error").critical("Parser %s. Replace the isolated parser container.", reason)


def admitting():
    return not (STOPPING.is_set() or UNHEALTHY.is_set())


def check_job():
    checkpoint()
    if not admitting():
        raise ParserUnavailable("Document parser is not admitting jobs.")


def adopt_orphans():
    # Linux PR_SET_CHILD_SUBREAPER. Only wait for children of our own session.
    import ctypes
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0) != 0:
        raise ParserUnavailable("Cannot supervise document parser descendants.")


def group_alive(process):
    if process.poll() is None:
        return True
    # Cancellation may interrupt exchange before Popen observes the exit.
    # Latch on the first reap, even if the request has already failed.
    if process.returncode == 78 and not UNHEALTHY.is_set():
        fail_closed("containment unavailable")
    # The worker has been reaped by Popen. Any surviving ordinary children
    # are now ours, including zombies after a simultaneous group kill.
    while True:
        try:
            pid, _ = os.waitpid(-process.pid, os.WNOHANG)
        except ChildProcessError:
            # ECHILD alone does not prove that the group is empty. Never
            # signal a surviving group we can no longer account for.
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                return False
            raise ParserUnavailable("Unaccounted parser process group.") from None
        if pid == 0:
            return True


def stop_group(process):
    for sig, grace in ((signal.SIGTERM, TERM_GRACE), (signal.SIGKILL, KILL_GRACE)):
        if not group_alive(process):
            return
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass
        until = time.monotonic() + grace
        while time.monotonic() < until:
            if not group_alive(process):
                return
            time.sleep(0.01)
    if group_alive(process):
        raise ParserUnavailable("Parser process group did not terminate.")


def remaining_time(deadline):
    check_job()
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DocumentError("Document parsing exceeded the time limit.")
    return remaining


def exchange(process, content, deadline):
    # Drain stdout while feeding stdin. Even a worker that never consumes its
    # input or exits must not make us buffer beyond the one-byte overflow probe.
    output = bytearray()
    pending = memoryview(content)
    with selectors.DefaultSelector() as io:
        for pipe in (process.stdin, process.stdout):
            os.set_blocking(pipe.fileno(), False)
        io.register(process.stdout, selectors.EVENT_READ)
        io.register(process.stdin, selectors.EVENT_WRITE)
        while io.get_map():
            for key, _ in io.select(min(.1, remaining_time(deadline))):
                if key.fileobj is process.stdin:
                    try:
                        sent = os.write(key.fd, pending[:65536])
                        pending = pending[sent:]
                    except BrokenPipeError:
                        pending = pending[:0]
                    if not pending:
                        io.unregister(key.fd)
                        process.stdin.close()
                else:
                    block = os.read(key.fd, min(65536, MAX_RESPONSE + 1 - len(output)))
                    if not block:
                        io.unregister(key.fd)
                    output.extend(block)
                    if len(output) > MAX_RESPONSE:
                        raise DocumentError("Parser output exceeds the size limit.")
    while process.poll() is None:
        try:
            process.wait(timeout=min(.1, remaining_time(deadline)))
        except subprocess.TimeoutExpired:
            continue
    return output


def execute(command, content, environment, deadline):
    # Windows supports synthetic local execution only. Anonymous pipes there
    # cannot be selected, so spool stdout privately and bound the read.
    with (TemporaryFile(dir=environment["TMPDIR"]) if os.name == "nt" else nullcontext()) as spool:
        return supervise(command, content, environment, deadline, spool)


def supervise(command, content, environment, deadline, spool):
    linux = sys.platform == "linux"
    if linux:
        adopt_orphans()
    with ADMISSION:
        check_job()
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=spool or subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=WORKER.parent, env=environment, start_new_session=linux,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    try:
        if spool is None:
            output = exchange(process, content, deadline)
        else:
            try:
                process.communicate(content, timeout=remaining_time(deadline))
            except subprocess.TimeoutExpired as exc:
                raise DocumentError("Document parsing exceeded the time limit.") from exc
            spool.seek(0)
            output = spool.read(MAX_RESPONSE + 1)
        if linux and process.returncode == 78:
            fail_closed("containment unavailable")
            raise ParserUnavailable("Document parser is unavailable.")
        remaining_time(deadline)
        if process.returncode != 0:
            raise DocumentError("Document parsing could not complete within the process limits.")
        return output
    finally:
        try:
            if linux:
                stop_group(process)
            elif process.poll() is None:
                process.kill()
                process.wait(timeout=KILL_GRACE)
        except BaseException:
            # Fail the entire parser before returning this permit, including
            # signal/wait errors where the final process state is unknown.
            fail_closed()
            raise
        finally:
            process.stdin.close()
            if process.stdout is not None:
                process.stdout.close()


def run_worker(filename: str, content: bytes, arguments: list[str], options: dict | None = None) -> dict:
    deadline = time.monotonic() + setting("PARSER_TIMEOUT_SECONDS", 35, 1, 120)
    check_job()
    admission = min(deadline, time.monotonic() + 2)
    while not SLOTS.acquire(timeout=0.05):
        check_job()
        if time.monotonic() >= admission:
            raise ParserUnavailable("Document parsing is busy. Retry shortly.")
    try:
        environment = {key: os.environ[key] for key in FORWARDED_SETTINGS if key in os.environ}
        command = [sys.executable, "-E", "-s", str(WORKER), Path(filename).suffix.lower(), *arguments]
        try:
            # The supervisor owns cleanup even if the worker cannot run its finally blocks.
            with TemporaryDirectory(prefix="parser-job-") as directory:
                environment.update(TMPDIR=directory, TMP=directory, TEMP=directory,
                                   PARSER_DEADLINE=str(deadline))
                output = execute(command, content, environment, deadline)
        except OSError as exc:
            raise ParserUnavailable("Document parser is unavailable.") from exc
        try:
            check_job()
            payload = decode_result(output, bool(arguments), options)
        except DocumentError:
            raise
        except (UnicodeError, ValueError) as exc:
            raise ParserUnavailable("Invalid document parser response.") from exc
        remaining_time(deadline)
        return payload
    finally:
        SLOTS.release()
