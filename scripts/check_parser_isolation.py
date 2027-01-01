"""Exercise the live Linux socket boundary of a disposable local Compose stack."""
import argparse
import base64
import json
from pathlib import Path
import re
import subprocess


def docker(*args, code=None):
    return subprocess.run(["docker", *args], input=code, capture_output=True, text=True, encoding="utf-8",
                          check=True, timeout=30).stdout.strip()


def container(project, service):
    found = docker("ps", "-q", "--filter", f"label=com.docker.compose.project={project}",
                   "--filter", f"label=com.docker.compose.service={service}").splitlines()
    if len(found) != 1:
        raise SystemExit(f"Expected one running {service}")
    return found[0]


def run(project):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]+", project):
        raise SystemExit("Expected an isolated Compose project name")
    if not __debug__:
        raise SystemExit("Isolation checks require assertions enabled")
    parser = container(project, "parser")
    api = container(project, "ai")
    root = "/run/knowledge-parser"

    def inspect(cid, field):
        return json.loads(docker("inspect", "--format", "{{json ."+field+"}}", cid))

    mounts = inspect(parser, "Mounts")
    assert len(mounts) == 1 and mounts[0]["Destination"] == root and mounts[0]["Type"] == "volume"
    volume = mounts[0]["Name"]
    assert mounts[0]["RW"] and volume.startswith(project + "_")
    api_mounts = [item for item in inspect(api, "Mounts") if item["Destination"] == root]
    assert len(api_mounts) == 1 and not api_mounts[0]["RW"] and api_mounts[0]["Name"] == volume
    assert inspect(parser, "HostConfig.Init") is True
    assert inspect(parser, "HostConfig.NanoCpus") == 2_000_000_000
    assert inspect(parser, "HostConfig.PidsLimit") == 80
    assert inspect(parser, "HostConfig.Memory") == 1024 ** 3
    assert inspect(parser, "HostConfig.NetworkMode") == "none"
    assert not inspect(parser, "HostConfig.Privileged")
    assert inspect(parser, "HostConfig.ReadonlyRootfs")
    assert inspect(parser, "HostConfig.CapDrop") == ["ALL"]

    def execute(cid, code):
        try:
            return docker("exec", "-i", cid, "python", "-B", "-", code=code)
        except subprocess.CalledProcessError as error:
            # Do not emit exception payloads or the service environment.
            raise SystemExit("Isolation probe failed on "+cid+": "+str(
                re.findall(r'File "<stdin>", line (\d+)', error.stderr))) from None

    print(execute(parser, r"""
import errno, os, socket, tempfile
from pathlib import Path
from parser_socket import PATH, check_directory, check_socket, probe
assert os.geteuid() == os.getegid() == 12001 and 12003 in os.getgroups()
status = dict(line.split(":", 1) for line in Path("/proc/1/status").read_text().splitlines() if ":" in line)
assert int(status["Uid"].split()[1]) == int(status["Gid"].split()[1]) == 12001
assert int(status["NoNewPrivs"]) == 1
assert all(int(status[field], 16) == 0 for field in ("CapEff", "CapPrm", "CapBnd", "CapAmb"))
keys = {key.split(b"=", 1)[0].decode() for key in Path("/proc/1/environ").read_bytes().split(b"\0") if key}
assert keys <= {"HOSTNAME","HOME","PATH","LANG","GPG_KEY","PYTHON_VERSION","PYTHON_SHA256",
                "PYTHONDONTWRITEBYTECODE","OCR_PDFTOPPM","OCR_TESSERACT","OCR_LANGUAGES"}
assert not any(Path(p).exists() for p in ["/var/run/docker.sock","/app/main.py","/app/provider_api.py",
                                         "/app/provider_config.py","/app/data","/app/.env","/app/secrets.toml"])
assert socket.if_nameindex() == [(1,"lo")]
assert os.statvfs("/").f_flag & os.ST_RDONLY
try:
    with tempfile.TemporaryFile(dir="/app"):
        raise AssertionError("root write succeeded")
except OSError as error:
    assert error.errno in (errno.EROFS,errno.EACCES)
info = os.statvfs("/tmp")
assert 0 < info.f_blocks * info.f_frsize <= 96 * 1024**2
flags = os.ST_NOEXEC | os.ST_NOSUID | os.ST_NODEV
assert info.f_flag & flags == flags
ipc = os.statvfs(PATH.parent)
assert ipc.f_flag & flags == flags and 0 < ipc.f_blocks * ipc.f_frsize <= 1024**2
assert 0 < ipc.f_files <= 64
with tempfile.TemporaryFile(dir="/tmp") as scratch:
    scratch.write(b"synthetic")
check_directory(PATH.parent)
check_socket(PATH)
probe()
print("Parser 12001:12001, directory 0750, socket 0660 group 12003, no extra mounts or secrets, loopback only, read-only root, restricted tmpfs")
"""))
    print(execute(api, r"""
import os
from parser_socket import PATH
from parser_gateway import parse_upload
assert os.geteuid() == os.getegid() == 12002 and 12003 in os.getgroups()
assert os.statvfs(PATH.parent).f_flag & os.ST_RDONLY
assert parse_upload("fixture.txt", b"Synthetic socket test") == [("document", "Synthetic socket test")]
print("API 12002:12002, shared group 12003, read-only socket mount, authorized parse")
"""))
    fixture = (Path(__file__).resolve().parents[1] / "ai-service/ocr_fixture.py").read_text(encoding="utf-8")
    for lang in ("eng", "ara"):
        # Use the very same raster bytes on both paths. Multilingual and
        # single-language Tesseract can produce different transcriptions.
        generated = execute(api, fixture + f"""
import base64, json
from parser_gateway import parse_upload
from tempfile import TemporaryDirectory
from pathlib import Path
with TemporaryDirectory() as folder:
    data, expected = scanned_page(Path(folder), "{lang}")
    print(json.dumps([base64.b64encode(data).decode(), expected, parse_upload("scan.pdf", data)]))
""")
        encoded, expected, remote = json.loads(generated)
        base64.b64decode(encoded, validate=True)
        reference = execute(parser, f"""
import base64, json, os
from parser_process import parse_document
data = base64.b64decode({encoded!r})
direct = parse_document("scan.pdf", data)
os.environ["OCR_LANGUAGES"] = "{lang}"
print(json.dumps([direct, parse_document("scan.pdf", data)]))
""")
        direct, single = json.loads(reference)
        assert single[0][0] == "page 1 (OCR)" and expected in single[0][1]
        assert remote == direct and remote[0][0] == "page 1 (OCR)"
        phrase = expected if lang == "eng" else "السيارات سبعون يورو"
        assert phrase in remote[0][1]
        print(lang, "socket matches direct OCR; single-language phrase verified;",
              "default phrase matched" if expected in remote[0][1] else "default phrase differs")
    for group in ("12004", "12003"):
        # An unrelated principal must fail even with a misassigned socket group.
        result = docker("run", "--rm", "--pull", "never", "-i", "--network", "none", "--read-only",
                        "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                        "--user", "12004:"+group, "-v", volume+":"+root+":ro", "--entrypoint", "python",
                        inspect(parser, "Image"), "-B", "-", code=r"""
import socket
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(2)
    try:
        s.connect("/run/knowledge-parser/parser.sock")
    except PermissionError:
        print("filesystem denial")
    else:
        try:
            s.sendall(b"GET /health HTTP/1.1\r\nHost: parser\r\n\r\n")
            assert s.recv(256) == b""
        except (ConnectionResetError, BrokenPipeError):
            pass
        print("peer denial")
""")
        assert result == ("filesystem denial" if group == "12004" else "peer denial")
        print("12004:"+group, result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--project", required=True)
    run(cli.parse_args().project)
