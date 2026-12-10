"""Run a small acceptance evaluation against a running Business Knowledge Assistant."""
import argparse
import json
import time
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
CASES = [
    ("How many days of annual leave do employees receive?", "20", "Annual leave"),
    ("How many days may employees work remotely?", "two", "Remote work"),
    ("كم عدد أيام الإجازة السنوية؟", "20", "الإجازة السنوية"),
    ("Who invented the telescope?", None, None),
]


def evaluate(base_url, input_price, output_price):
    token = ""

    def request(path, method="GET", body=None, content_type="application/json", binary=False):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        headers = {"Accept": "application/json", "Content-Type": content_type}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            with urlopen(Request(base_url + "/api" + path, body, headers, method=method), timeout=170) as response:
                if response.status == 204:
                    return None
                return response.read() if binary else json.load(response)
        except HTTPError as error:
            try:
                detail = json.load(error).get("message", error.reason)
            except (ValueError, AttributeError):
                detail = error.reason
            raise RuntimeError(f"{method} {path} returned {error.code}: {detail}") from error

    identity = uuid4().hex
    email = f"evaluation-{identity}@example.com"
    password = uuid4().hex
    token = request("/register", "POST", {
        "name": "Sample evaluation", "email": email, "password": password, "password_confirmation": password,
    })["token"]
    request("/logout", "POST")
    token = ""
    token = request("/login", "POST", {"email": email, "password": password})["token"]
    sample = (ROOT / "samples" / "company-policy.txt").read_bytes()
    paths = []

    def upload(filename, text, supersedes=None):
        boundary = uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                'Content-Type: text/plain\r\n\r\n').encode() + text
        if supersedes is not None:
            body += (f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="supersedes_id"\r\n\r\n'
                     f'{supersedes}').encode()
        body += f"\r\n--{boundary}--\r\n".encode()
        document = request("/documents", "POST", body, f"multipart/form-data; boundary={boundary}")
        path = f'/documents/{document["id"]}'
        paths.append(path)
        deadline = time.monotonic() + 90
        while document["status"] in {"pending", "processing"} and time.monotonic() < deadline:
            time.sleep(2)
            document = request(path)
        if document["status"] != "ready":
            raise RuntimeError(f'Indexing ended in {document["status"]}: {document["error"]}')
        return document

    try:
        document = upload("company-policy.txt", sample)
        results = []
        cited_source = None
        for question, expected, evidence in CASES:
            result = request("/chat", "POST", {"question": question, "document_ids": [document["id"]]})
            sources = result["sources"]
            if cited_source is None and sources:
                cited_source = sources[0]
            message = request(f'/conversations/{result["conversation_id"]}')["messages"][-1]
            saved = message["content"] == result["answer"] and message["sources"] == sources
            if expected is None:
                passed = not sources
            else:
                variants = {"two": ("two", "2")}.get(expected, (expected,))
                passed = (any(value in result["answer"].casefold() for value in variants)
                          and any(evidence in source["excerpt"] and source["document_id"] == str(document["id"])
                                  for source in sources))
            usage = result.get("usage") or {}
            cost = None
            if {"prompt_tokens", "completion_tokens"} <= usage.keys() and input_price is not None and output_price is not None:
                cost = (usage["prompt_tokens"] * input_price + usage["completion_tokens"] * output_price) / 1_000_000
            results.append({"question": question, "pass": passed and saved, "model": result["model"],
                            "latency_ms": result["latency_ms"], "generation_tokens": usage.get("total_tokens"),
                            "estimated_generation_cost_usd": cost})
        if cited_source:
            preview = request(f'/documents/{document["id"]}/preview', "POST", {
                "location": cited_source["location"], "excerpt": cited_source["excerpt"],
            })
            cited_passage = any(item["position"] == preview["matched_position"]
                                and item["location"] == cited_source["location"]
                                and cited_source["excerpt"] in item["text"]
                                for item in preview["passages"])
        else:
            cited_passage = False
        results.append({"question": "Open a cited passage in the document preview.", "pass": cited_passage})
        calculation = "Calculate 12 + 4"
        routed = request("/chat", "POST", {"question": calculation, "document_ids": []})
        conversation_id = routed["conversation_id"]
        query = "/conversations?" + urlencode({"q": calculation})
        found = any(row["id"] == conversation_id for row in request(query)["data"])
        request(f"/conversations/{conversation_id}", "DELETE")
        removed = all(row["id"] != conversation_id for row in request(query)["data"])
        results.append({"question": calculation, "pass": routed["answer"] == "16" and not routed["sources"]
                        and routed["routing"]["intent"] == "numerical" and found and removed,
                        "model": routed["model"], "latency_ms": routed["latency_ms"],
                        "generation_tokens": 0, "estimated_generation_cost_usd": 0})
        long_name = "ع" * 140 + ".txt"
        multilingual_file = upload(long_name, b"Annual leave is 21 days.")
        expected_name = "ع" * 125 + ".txt"
        multilingual_answer = request("/chat", "POST", {"question": CASES[0][0], "document_ids": [multilingual_file["id"]]})
        results.append({"question": "Upload and cite a document with a long Arabic filename.", "pass":
                        multilingual_file["name"] == expected_name and any(
                            source["name"] == expected_name and "21 days" in source["excerpt"]
                            for source in multilingual_answer["sources"])})
        revised = upload("company-policy-revised.txt", sample.replace(b"20 paid days", b"25 paid days"), supersedes=document["id"])
        versions = request(f'/documents/{document["id"]}/versions')["data"]
        promoted = ([row["id"] for row in versions] == [revised["id"], document["id"]]
                    and versions[0]["superseded_at"] is None and bool(versions[1]["superseded_at"]))
        report = request("/document-comparisons", "POST", {"document_ids": [document["id"], revised["id"]]})
        changes = report["comparisons"][0]["changes"]
        results.append({"question": "Publish and compare the original and revised sample policies.", "pass":
                        promoted and report["baseline_id"] == str(document["id"]) and any(
                            item["kind"] == "modified"
                            and any("20 paid days" in passage["text"] for passage in item["before"])
                            and any("25 paid days" in passage["text"] for passage in item["after"])
                            for item in changes),
                        "generation_tokens": 0, "estimated_generation_cost_usd": 0})
        draft = request("/reports", "POST", {"template": "policy", "document_ids": [revised["id"]]})
        draft_path = f'/reports/{draft["id"]}'
        try:
            request(draft_path, "PUT", {"title": "Reviewed policy draft", "body": draft["body"]})
            file = request(draft_path + "/docx", binary=True)
            matches = request("/search", "POST", {"query": "Reviewed policy draft"})
            with ZipFile(BytesIO(file)) as docx:
                xml = docx.read("word/document.xml")
            results.append({"question": "Generate, edit and export a cited policy report.", "pass":
                            b"Reviewed policy draft" in xml and b"User-edited draft." in xml
                            and b"company-policy-revised.txt" in xml and b"25 paid days" in xml
                            and any(match["id"] == draft["id"] for match in matches["reports"])})
        finally:
            request(draft_path, "DELETE")
        print(json.dumps({"passed": sum(item["pass"] for item in results), "total": len(results), "results": results}, indent=2))
        return all(item["pass"] for item in results)
    finally:
        try:
            for path in reversed(paths):
                if request(path)["status"] in {"ready", "failed"}:
                    request(path, "DELETE")
        finally:
            request("/logout", "POST")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--input-price", type=float, help="USD per million generation input tokens")
    parser.add_argument("--output-price", type=float, help="USD per million generation output tokens")
    options = parser.parse_args()
    raise SystemExit(0 if evaluate(options.url.rstrip("/"), options.input_price, options.output_price) else 1)
