from http.client import RemoteDisconnected
from urllib.error import URLError

import check_persistence


def test_readiness_recovers_when_recreated_frontend_closes_the_socket(monkeypatch):
    responses = iter((RemoteDisconnected(), URLError("not ready"), {"status": "ready"}))
    pauses = []

    def request(path):
        assert path == "/readiness"
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(check_persistence.time, "sleep", pauses.append)
    check_persistence.wait_for_readiness(request)
    assert pauses == [1, 1]
