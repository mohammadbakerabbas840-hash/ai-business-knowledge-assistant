"""Verify original bytes and retrieval after recreating an isolated Compose smoke stack."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.request import Request, urlopen
from uuid import uuid4


def wait_for_readiness(request):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if request("/readiness")["status"] == "ready":
                return
        except OSError:
            # A recreated frontend can reset an accepted socket before it is ready.
            pass
        time.sleep(1)
    raise SystemExit("Frontend readiness did not recover after recreation.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", type=Path, help="Use the same environment file as the smoke stack.")
    parser.add_argument("--override", type=Path, help="Use the same loopback override as the smoke stack.")
    args = parser.parse_args()
    if not re.fullmatch(r"knowledge-smoke(?:-[a-z0-9-]+)?", args.project):
        parser.error("Use an isolated knowledge-smoke Compose project.")
    root = Path(__file__).resolve().parents[1]
    compose = ["docker", "compose", "-f", str(root / "compose.yaml"), "-p", args.project]
    if args.override is not None:
        compose.extend(["-f", str(args.override)])
    if args.env_file is not None:
        compose.extend(["--env-file", str(args.env_file)])
    mode = subprocess.check_output(
        [*compose, "exec", "-T", "ai", "printenv", "AI_MODE"], text=True, timeout=15,
    ).strip()
    if mode != "local":
        raise SystemExit("Persistence qualification requires local AI mode.")
    binding = subprocess.check_output([*compose, "port", "frontend", "3000"], text=True, timeout=15).strip()
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", binding):
        raise SystemExit("The synthetic Compose frontend must be listening on loopback.")
    base = "http://" + binding + "/api"
    token = ""

    def request(path, method="GET", body=None, content_type="application/json", binary=False):
        headers = {"Accept": "application/json", "Content-Type": content_type}
        if token:
            headers["Authorization"] = "Bearer " + token
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        with urlopen(Request(base + path, data=body, headers=headers, method=method), timeout=10) as response:
            return response.read() if binary else json.load(response)

    nonce = uuid4().hex
    token = request("/register", "POST", {"name": "Persistence fixture", "email": f"{nonce}@example.test",
                   "password": nonce, "password_confirmation": nonce})["token"]
    contents = (root / "samples" / "company-policy.txt").read_bytes()
    body = (f'--{nonce}\r\nContent-Disposition: form-data; name="file"; filename="persistence.txt"\r\n'
            'Content-Type: text/plain\r\n\r\n').encode() + contents + f"\r\n--{nonce}--\r\n".encode()
    doc = request("/documents", "POST", body, f"multipart/form-data; boundary={nonce}")
    path = f'/documents/{doc["id"]}'
    deadline = time.monotonic() + 90
    while doc["status"] in {"pending", "processing"} and time.monotonic() < deadline:
        time.sleep(1)
        doc = request(path)
    if doc["status"] != "ready":
        raise SystemExit("The synthetic original failed to index before recreation.")
    subprocess.run([*compose, "up", "-d", "--wait", "--wait-timeout", "120", "--force-recreate", "--no-deps",
                    "ai", "api", "worker", "frontend"], check=True, timeout=160)
    wait_for_readiness(request)
    original = request(path + "/download", binary=True)
    if hashlib.sha256(original).digest() != hashlib.sha256(contents).digest():
        raise SystemExit("Original download failed the SHA-256 comparison after recreation.")
    answer = request("/chat", "POST", {"question": "How many days of annual leave do employees receive?",
                                      "document_ids": [doc["id"]]})
    if not answer["sources"] or str(answer["sources"][0]["document_id"]) != str(doc["id"]):
        raise SystemExit("Index retrieval failed after recreation.")
    print("Post-recreation original SHA-256 and authorized citation passed.")


if __name__ == "__main__":
    main()
