"""Real Linux filesystem, listener lifecycle and peer checks using disposable fixtures."""
import os
from pathlib import Path
import socket
import stat
import sys

import pytest

import parser_socket as ipc

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux peer credentials and flock")


@pytest.fixture
def endpoint(tmp_path, local_socket_identity):
    tmp_path.chmod(0o750)
    return tmp_path / "parser.sock"


def test_listener_secures_inode_before_listen_and_serializes_startup(endpoint):
    from parser_server import listener

    with listener(endpoint) as first:
        assert not first.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
        info = endpoint.lstat()
        assert stat.S_IMODE(info.st_mode) == 0o660
        assert (info.st_uid, info.st_gid) == (os.geteuid(), os.getegid())
        with pytest.raises(BlockingIOError), listener(endpoint):
            pytest.fail("concurrent listener displaced the owner")
        assert os.path.samestat(info, endpoint.lstat())
    assert not endpoint.exists()


def test_only_refused_owned_socket_can_be_replaced(endpoint):
    from parser_server import listener

    with socket.socket(socket.AF_UNIX) as live:
        live.bind(str(endpoint))
        endpoint.chmod(0o660)
        live.listen()
        with pytest.raises(RuntimeError), listener(endpoint):
            pytest.fail("live listener replaced")
    with listener(endpoint) as recovered:
        recovered.listen()
        assert ipc.check_socket(endpoint)
    assert not endpoint.exists()


@pytest.mark.parametrize("kind", ["file", "link", "parent_link", "bad_mode", "owner", "group", "hardlink"])
def test_unsafe_entries_preserved(endpoint, kind, monkeypatch):
    from parser_server import listener

    target = endpoint.parent / "sentinel"
    target.write_bytes(b"unchanged")
    if kind == "file":
        endpoint.write_bytes(b"unexpected")
    elif kind == "link":
        endpoint.symlink_to(target)
    elif kind == "parent_link":
        link = endpoint.parent / "alias"
        link.symlink_to(endpoint.parent, target_is_directory=True)
        endpoint = link / endpoint.name
    else:
        with socket.socket(socket.AF_UNIX) as stale:
            stale.bind(str(endpoint))
        endpoint.chmod(0o666 if kind == "bad_mode" else 0o660)
        if kind == "hardlink":
            os.link(endpoint, endpoint.parent / "other-name")
        if kind in {"owner", "group"}:
            original = Path.lstat

            def unexpected(path):
                result = original(path)
                if path == endpoint:
                    fields = list(result)
                    fields[stat.ST_UID if kind == "owner" else stat.ST_GID] += 1
                    return os.stat_result(fields)
                return result

            monkeypatch.setattr(Path, "lstat", unexpected)
    before = endpoint.lstat() if kind != "parent_link" else None
    with pytest.raises(PermissionError), listener(endpoint):
        pytest.fail("unsafe entry accepted")
    assert target.read_bytes() == b"unchanged"
    if before is not None:
        assert os.path.samestat(before, endpoint.lstat())


def test_shutdown_does_not_remove_a_replacement(endpoint):
    from parser_server import listener

    with pytest.raises(PermissionError), listener(endpoint):
        endpoint.unlink()
        endpoint.write_bytes(b"replacement")
    assert endpoint.read_bytes() == b"replacement"


def test_wrong_connected_peer_receives_no_http_bytes(endpoint, monkeypatch):
    with socket.socket(socket.AF_UNIX) as fake:
        fake.bind(str(endpoint))
        endpoint.chmod(0o660)
        fake.listen()
        fake.settimeout(1)
        # Metadata still matches, but the kernel reports an unexpected peer.
        monkeypatch.setattr(ipc, "peer", lambda _: (ipc.PARSER[0] + 1, ipc.PARSER[1]))
        client = ipc.ParserConnection(endpoint, 1)
        with pytest.raises(PermissionError):
            client.request("POST", "/v1/parse", body=b"synthetic")
        connection, _ = fake.accept()
        with connection:
            connection.settimeout(1)
            assert connection.recv(1) == b""
