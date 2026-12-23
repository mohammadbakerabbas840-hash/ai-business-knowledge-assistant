import hashlib
import multiprocessing
import time

from fastapi import HTTPException
import pytest

import main


def index(generation, content):
    data = content.encode()
    return main.index_document("1", "2", generation, "policy.txt", data, hashlib.sha256(data).hexdigest(),
                               f'["test", "{generation}"]', time.monotonic())


def blocked_worker(channel):
    def pause(_filename, _data):
        channel.send("claimed")
        if not channel.poll(30):
            raise TimeoutError("Test did not release indexing")
        channel.recv()
        return [("page 1", "Old synthetic policy")]

    main.parse_upload = pause
    try:
        channel.send(index(1, "Old synthetic policy"))
    except HTTPException as error:
        channel.send(error.status_code)
    finally:
        channel.close()


@pytest.mark.parametrize("change", ["expire", "terminate", "replace", "delete", "revoke"])
def test_index_claim_is_fenced_across_separate_processes(monkeypatch, tmp_path, change):
    monkeypatch.setenv("AI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AI_MODE", "local")
    monkeypatch.setattr(main, "parse_upload", lambda _name, data: [("page 1", data.decode())])
    assert index(0, "Previous policy") == {"chunks": 1}
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    worker = context.Process(target=blocked_worker, args=(child,))
    worker.start()
    child.close()
    try:
        assert parent.poll(25) and parent.recv() == "claimed"
        with pytest.raises(HTTPException, match="Document indexing is in progress"):
            index(1, "Should not be parsed")
        db = main.database()
        try:
            assert [row[0] for row in db.execute("SELECT content FROM chunks")] == ["Previous policy"]
            assert db.execute(f"SELECT COUNT(*) FROM chunks WHERE {main.published_chunk()}").fetchone()[0] == 0
            if change == "terminate":
                worker.terminate()
                worker.join(10)
                assert not worker.is_alive()
            if change in {"expire", "terminate"}:
                with db:
                    db.execute("UPDATE index_leases SET expires_at=unixepoch()-1")
                assert index(1, "Recovered policy") == {"chunks": 1}
            elif change == "revoke":
                digest = hashlib.sha256(b"Old synthetic policy").hexdigest()
                main.revoke_screening("1", "2", digest, 1, 0)
                assert db.execute("SELECT COUNT(*) FROM index_leases").fetchone()[0] == 0
                with pytest.raises(HTTPException, match="screening was revoked"):
                    index(2, "Old synthetic policy")
            elif change == "replace":
                assert index(2, "Replacement policy") == {"chunks": 1}
            else:
                main.remove("1", "2")
                with pytest.raises(HTTPException, match="Document was deleted"):
                    index(2, "Deleted policy")
            if change != "terminate":
                parent.send("continue")
                assert parent.poll(15) and parent.recv() == 409
                worker.join(10)
                assert worker.exitcode == 0
            expected = {"revoke": "Previous policy", "expire": "Recovered policy", "terminate": "Recovered policy", "replace": "Replacement policy"}
            contents = [row[0] for row in db.execute("SELECT content FROM chunks")]
            assert contents == ([expected[change]] if change in expected else [])
            assert db.execute("SELECT COUNT(*) FROM index_leases").fetchone()[0] == 0
        finally:
            db.close()
    finally:
        parent.close()
        if worker.is_alive():
            worker.terminate()
        worker.join(10)
