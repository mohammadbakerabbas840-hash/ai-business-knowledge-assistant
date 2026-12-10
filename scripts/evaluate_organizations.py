"""Exercise organization membership, indexing, retrieval and revocation via Next.js."""
import argparse
import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4


def evaluate(base_url: str) -> None:
    def request(path, method="GET", body=None, *, token=None, organization=None, expect=200, mime="application/json"):
        headers = {"Accept": "application/json", "Content-Type": mime}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if organization:
            headers["X-Organization-Id"] = organization
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        request = Request(base_url + "/api" + path, body, headers, method=method)
        try:
            with urlopen(request, timeout=30) as response:
                if response.status != expect:
                    raise RuntimeError(f"{method} {path}: expected {expect}, got {response.status}")
                return None if response.status == 204 else json.load(response)
        except HTTPError as error:
            if error.code != expect:
                raise RuntimeError(f"{method} {path}: expected {expect}, got {error.code}") from error
            return None

    def register(name):
        identity = uuid4().hex
        password = uuid4().hex
        return request("/register", "POST", {
            "name": name, "email": f"org-eval-{identity}@example.com",
            "password": password, "password_confirmation": password,
        }, expect=201)

    owner = register("Synthetic owner")
    member = register("Synthetic member")
    outsider = register("Synthetic outsider")
    organization = request("/organizations", "POST", {"name": "Synthetic organization"}, token=owner["token"], expect=201)["id"]
    scope = {"token": owner["token"], "organization": organization}
    membership = f"/organizations/{organization}/members"
    entry = f'{membership}/{member["user"]["id"]}'
    member_scope = {"token": member["token"], "organization": organization}
    document_path = None
    try:
        invitation = request(f"/organizations/{organization}/invitations", "POST",
                             {"user_id": member["user"]["id"], "role": "member"}, token=owner["token"], expect=201)
        request("/workspace-invitations/accept", "POST", {"token": invitation["token"]}, token=outsider["token"], expect=404)
        request("/workspace-invitations/accept", "POST", {"token": invitation["token"]}, token=member["token"])
        request("/workspace-invitations/accept", "POST", {"token": invitation["token"]}, token=member["token"], expect=404)
        base = request("/knowledge-bases", "POST", {"name": "Reviewed policy", "requires_approval": True}, **scope, expect=201)
        boundary = uuid4().hex
        upload = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="policy.txt"\r\n'
                  f'Content-Type: text/plain\r\n\r\nParking allowance is 70 euros.\r\n--{boundary}\r\n'
                  f'Content-Disposition: form-data; name="knowledge_base_id"\r\n\r\n{base["id"]}\r\n--{boundary}--\r\n').encode()
        content_type = f"multipart/form-data; boundary={boundary}"
        document = request("/documents", "POST", upload, **scope, expect=202, mime=content_type)
        document_path = f'/documents/{document["id"]}'
        request(document_path, token=owner["token"], expect=404)
        request(document_path, token=outsider["token"], organization=organization, expect=404)
        request(document_path, **member_scope, expect=404)
        request("/documents", "POST", upload, **member_scope, expect=403, mime=content_type)
        deadline = time.monotonic() + 30
        while document["status"] in {"pending", "processing"} and time.monotonic() < deadline:
            time.sleep(0.5)
            document = request(document_path, **scope)
        if document["status"] != "ready":
            raise RuntimeError(f'Indexing ended in {document["status"]}')
        request(document_path, **member_scope, expect=404)
        request(document_path + "/publish", "POST", **scope)
        question = {"question": "What is the parking allowance?", "document_ids": [document["id"]]}
        access_path = document_path + "/access"
        request(access_path, "PUT", {"restricted": True, "user_ids": []}, **scope, expect=204)
        request(document_path, **member_scope, expect=404)
        request("/chat", "POST", question, **member_scope, expect=422)
        request(access_path, "PUT", {"restricted": True, "user_ids": [member["user"]["id"]]}, **scope, expect=204)
        answer = request("/chat", "POST", question, **member_scope)
        if "70 euros" not in answer["answer"] or not any(
            item["document_id"] == str(document["id"]) for item in answer["sources"]
        ):
            raise RuntimeError("Member received an answer without the expected evidence")
        conversation = f'/conversations/{answer["conversation_id"]}'
        request(conversation, **member_scope)
        request(conversation, **scope, expect=404)
        share = conversation + f'/shares/{owner["user"]["id"]}'
        request(share, "PUT", **member_scope, expect=204)
        shared_path = f'/shared-conversations/{answer["conversation_id"]}'
        shared = request(shared_path, **scope)
        if shared["messages"][-1]["sources"] != answer["sources"]:
            raise RuntimeError("The authorized snapshot did not preserve its source citations")
        request(shared_path, token=outsider["token"], organization=organization, expect=404)
        request(share, "DELETE", **member_scope, expect=204)
        request(shared_path, **scope, expect=404)
        comments = document_path + "/comments"
        root = request(comments, "POST", {"body": "Please review this policy."}, **scope, expect=201)["id"]
        request(comments, "POST", {"body": "Reviewed against the source.", "parent_id": root}, **member_scope, expect=201)
        replies = request(comments + f"?parent_id={root}", **scope)["comments"]["data"]
        if len(replies) != 1 or replies[0]["body"] != "Reviewed against the source.":
            raise RuntimeError("The authorized discussion did not preserve the reply")
        request(conversation + f'/messages/{answer["assistant_message_id"]}/feedback', "PUT", {
            "rating": "helpful", "suggested_question": question["question"], "expected_answer": "70 euros.",
        }, **member_scope)
        reviewed = request("/feedback", **scope)["data"][0]
        request(f'/feedback/{reviewed["id"]}', "PATCH", {"status": "accepted"}, **scope)
        candidates = request("/feedback/evaluation-candidates", **scope)["data"]
        if not any(item["id"] == reviewed["id"] for item in candidates):
            raise RuntimeError("Reviewed feedback did not appear in evaluation candidates")
        request(f"/organizations/{organization}/limits", "PUT", {"daily_chat_limit": 1}, token=owner["token"])
        request("/chat", "POST", {"question": "Hello", "document_ids": []}, **member_scope, expect=429)
        analytics = request("/analytics", **scope)
        if analytics["requests"] != 1 or analytics["feedback"][0]["rating"] != "helpful":
            raise RuntimeError("Workspace usage did not match recorded activity")
        request(access_path, "PUT", {"restricted": True, "user_ids": []}, **scope, expect=204)
        request(comments, **member_scope, expect=404)
        request(conversation, **member_scope, expect=404)
        request("/chat", "POST", question, **member_scope, expect=422)
        request(entry, "DELETE", token=owner["token"], expect=204)
        request(conversation, **member_scope, expect=404)
        request("/chat", "POST", question, **member_scope, expect=404)
        print("Organization end-to-end checks passed: invitations, approval, restricted grants, sharing, discussions, feedback review, quota, usage, and revocation.")
    finally:
        if document_path:
            document = request(document_path, **scope)
            if document["status"] in {"ready", "failed"}:
                request(document_path, "DELETE", **scope, expect=204)
        for account in (owner, member, outsider):
            request("/logout", "POST", token=account["token"], expect=204)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    options = parser.parse_args()
    evaluate(options.url.rstrip("/"))
