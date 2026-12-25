"""Authenticated container readiness check; never print service credentials."""
import json
import os

import httpx

from malware import screening_contract

RELEASE_PROTOCOL = "2"


def ready(client: httpx.Client) -> bool:
    contract = screening_contract()
    token = os.getenv("AI_SERVICE_TOKEN")
    if not token:
        return False
    try:
        response = client.get("http://127.0.0.1:8001/ready", headers={
            "X-Service-Token": token,
            "X-Knowledge-Protocol": RELEASE_PROTOCOL,
            "X-Quarantine-Contract": json.dumps(contract, separators=(",", ":")),
        })
        return (response.status_code == 200
                and response.headers.get("X-Knowledge-Protocol") == RELEASE_PROTOCOL
                and response.json() == {"status": "ready", "quarantine": contract})
    except (httpx.HTTPError, ValueError):
        return False


if __name__ == "__main__":
    with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as probe:
        raise SystemExit(0 if ready(probe) else 1)
