"""Adversarial boundary checks on disposable Linux workers and synthetic files."""
import os
from pathlib import Path
import subprocess
import sys
from threading import Event

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux parser confinement")


CHILD = r"""
import errno, fcntl, os, signal, socket, sys
from pathlib import Path
from parser_sandbox import confine

def denied(operation):
    try:
        operation()
    except OSError as exc:
        assert exc.errno in (errno.EPERM, errno.EACCES), exc
    else:
        raise AssertionError("unexpected permission")

native = sys.argv[1] == "ocr"
other = Path(sys.argv[2])
supervisor = os.getppid()
confine(native)
Path("result").write_bytes(b"own")
assert Path("result").read_bytes() == b"own"
print("ready", flush=True)
assert input() == "verify"
denied(lambda: other.read_bytes())
denied(lambda: other.write_bytes(b"overwrite"))
denied(lambda: other.unlink())
denied(lambda: other.chmod(0o600))
denied(lambda: os.listdir(other.parent))
denied(lambda: os.open(f"/proc/{supervisor}/status", os.O_RDONLY))
denied(lambda: socket.socket(socket.AF_UNIX))
denied(lambda: socket.socket(socket.AF_INET))
denied(lambda: fcntl.fcntl(1, fcntl.F_SETOWN, supervisor))
denied(lambda: os.kill(supervisor, signal.SIGCONT))
denied(lambda: os.setpgid(0, 0))
if hasattr(os, "unshare"):
    denied(lambda: os.unshare(os.CLONE_NEWUSER))
if not native:
    denied(os.fork)
else:
    pid = os.fork()
    if not pid:
        denied(os.setsid)  # not already a session leader
        denied(lambda: os.setpgid(0, 0))
        denied(lambda: os.kill(supervisor, signal.SIGCONT))
        denied(lambda: other.read_bytes())
        denied(lambda: socket.socket(socket.AF_UNIX))
        os._exit(0)
    assert os.waitpid(pid, 0) == (pid, 0)
assert Path("result").read_bytes() == b"own"
print("isolated")
"""


def test_same_uid_workers_and_native_descendants_separated(tmp_path):
    work = [tmp_path / name for name in ("native", "regular")]
    for directory in work:
        directory.mkdir(mode=0o700)
    jobs = []
    try:
        for i, kind in enumerate(("ocr", "ordinary")):
            jobs.append(subprocess.Popen(
                [sys.executable, "-E", "-s", "-c", CHILD, kind, str(work[1-i] / "result")],
                env={"TMPDIR": str(work[i]), "OCR_TESSERACT": "/usr/bin/tesseract",
                     "OCR_PDFTOPPM": "/usr/bin/pdftoppm"},
                cwd=Path(__file__).parent, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                start_new_session=True))
        # Both directories contain live same-UID job files before either probe runs.
        for job in jobs:
            assert job.stdout.readline().strip() == "ready"
        for job in jobs:
            assert job.communicate("verify\n", timeout=5)[0].strip() == "isolated"
            assert job.returncode == 0
        assert all((directory / "result").read_bytes() == b"own" for directory in work)
    finally:
        for job in jobs:
            if job.poll() is None:
                job.kill()
            job.wait(timeout=2)
            job.stdin.close()
            job.stdout.close()


def test_invalid_native_target_refuses_listener_and_latches_worker(monkeypatch, tmp_path):
    import parser_process
    import parser_server
    from parser_invocation import ParserUnavailable

    monkeypatch.setenv("OCR_TESSERACT", "/unapproved/tesseract")
    monkeypatch.setattr(parser_process, "UNHEALTHY", Event())
    path = tmp_path / "parser.sock"
    with pytest.raises(subprocess.CalledProcessError):
        parser_server.serve(path)
    assert not path.exists()
    with pytest.raises(ParserUnavailable):
        parser_process.parse_document("fixture.pdf", b"synthetic")
    assert not parser_process.admitting()
    monkeypatch.delenv("OCR_TESSERACT")
    with pytest.raises(ParserUnavailable):
        parser_process.parse_document("fixture.txt", b"still denied")


@pytest.mark.parametrize("overlap", ["cancel", "deadline", "reap"])
def test_containment_exit_always_closes_admission(monkeypatch, tmp_path, overlap):
    """Coordinate on a real worker exit, independently of the HTTP task's fate."""
    import parser_process as supervisor
    from documents import DocumentError
    from parser_invocation import Invocation, ParserUnavailable, current

    monkeypatch.setattr(supervisor, "UNHEALTHY", Event())
    job = Invocation()
    worker = tmp_path / "refuse.py"
    worker.write_text("raise SystemExit(78)\n", encoding="ascii")
    monkeypatch.setattr(supervisor, "WORKER", worker)

    def overlap_exit(process, content, deadline):
        if overlap == "reap":
            # The child has exited but Popen first learns the status in stop_group.
            status = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOWAIT)
            assert status.si_status == 78 and process.returncode is None
            job.cancel()
            job.check()
        assert process.wait(timeout=2) == 78
        if overlap == "cancel":
            job.cancel()
        return b""

    monkeypatch.setattr(supervisor, "exchange", overlap_exit)
    token = current.set(job)
    try:
        with pytest.raises((ParserUnavailable, DocumentError)):
            supervisor.execute([sys.executable, str(worker)], b"", {"TMPDIR": str(tmp_path)},
                               0 if overlap == "deadline" else float("inf"))
    finally:
        current.reset(token)
    assert supervisor.UNHEALTHY.is_set()
    assert not supervisor.admitting()
    with pytest.raises(ParserUnavailable, match="not admitting"):
        supervisor.parse_document("next.txt", b"synthetic")


@pytest.mark.parametrize("unsupported", ["architecture", "abi", "landlock-denied", "seccomp-library", "seccomp-load"])
def test_incompatible_platform_never_binds(tmp_path, unsupported):
    # Only the disposable probe child sees the simulated platform failure.
    probe = tmp_path / "parser_sandbox.py"
    probe.write_text("""
import ctypes, os, platform, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd()))
import parser_sandbox
scenario = sys.argv[1]
original = ctypes.CDLL
def library(name, **kwargs):
    if name and scenario == "seccomp-library":
        raise OSError("missing library")
    lib = original(name, **kwargs)
    if name is None and scenario in ("abi", "landlock-denied"):
        lib.syscall = lambda *_: 5 if scenario == "abi" else -1
    if name and scenario == "seccomp-load":
        lib.seccomp_load = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(lambda *_: -1)
    return lib
if scenario == "architecture":
    platform.machine = lambda: "unsupported"
ctypes.CDLL = library
parser_sandbox.confine(True)
""", encoding="ascii")
    import parser_server
    from unittest.mock import patch

    run = subprocess.run

    def run_probe(command, **kwargs):
        assert Path(command[-1]).name == "parser_sandbox.py"
        return run([*command[:-1], str(probe), unsupported], cwd=Path(__file__).parent,
                   stderr=subprocess.PIPE, **kwargs)

    path = tmp_path / "listener.sock"
    with patch.object(parser_server.subprocess, "run", run_probe), \
            patch.object(parser_server, "listener", side_effect=AssertionError("bound unsafe listener")), \
            pytest.raises(subprocess.CalledProcessError) as caught:
        parser_server.serve(path)
    assert not path.exists()
    expected = {"architecture": b"Unsupported parser security platform", "abi": b"Landlock ABI 6",
                "landlock-denied": b"Worker containment unavailable", "seccomp-library": b"missing library",
                "seccomp-load": b"Cannot activate parser syscall policy"}
    assert expected[unsupported] in caught.value.stderr
