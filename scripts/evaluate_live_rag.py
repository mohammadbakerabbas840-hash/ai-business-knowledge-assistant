"""Bounded live evaluation using a disposable Laravel database and FastAPI index."""
import argparse
import asyncio
import base64
from collections import Counter
from datetime import UTC, datetime
import contextlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4
from threading import Lock


ROOT = Path(__file__).resolve().parents[1]
OPENAI = "gpt-4.1-mini"
GEMINI = "gemini/gemini-3.1-flash-lite"
EMBEDDING = "text-embedding-3-small"
MODELS = (OPENAI, GEMINI)
LIMITS = {"embeddings": 30, "generation": 24, "generation_input_bytes": 7_000,
          "embedding_input_bytes": 5_000, "completion_tokens": 1_200, "planning_usd": 0.15}
RATES = {"embeddings": (0.02, 0), OPENAI: (0.40, 1.60), GEMINI: (0.25, 1.50)}
TRAVEL = "Travel Operations approves Atlas travel exceptions. Its response deadline is 18 hours."
REMOTE = "Atlas remote workers must attend the office 2 days per week."
FILING = "The Atlas operations handbook sets the incident filing deadline at 24 hours."
CONFLICT = "The Atlas safety handbook sets the incident filing deadline at 36 hours."
ARABIC = "يوفر مكتب أطلس 4 أيام إجازة طارئة للموظفين."
RIDES = "The Atlas ride log records 8 train rides and 11 bus rides."
OLD = "The Atlas daily parking reimbursement cap is 26 euros."
NEW = "The Atlas daily parking reimbursement cap is 38 euros."
DOCS = {
    "previous": f"# Travel exceptions\n{TRAVEL}\n\n# Remote work\n{REMOTE}\n\n# Incident filing\n{FILING}\n\n# Parking\n{OLD}\n\n# Ride log\n{RIDES}",
    "leave": f"# إجازة طارئة\n{ARABIC}",
    "safety": f"# Incident filing\n{CONFLICT}",
}
DOCS["current"] = DOCS["previous"].replace(OLD, NEW)
CASES = (
    ("single", "Which team approves Atlas travel exceptions?", ("current",), (("current", TRAVEL),), "Travel Operations"),
    ("follow-up", "And what is the response deadline for that exception?", ("current",), (("current", TRAVEL),), "18 hours"),
    ("arabic", "كم عدد أيام الإجازة الطارئة في مكتب أطلس؟", ("leave",), (("leave", ARABIC),), "4 أيام"),
    ("cross-language", "How many emergency leave days are available at the Atlas office? Answer in English.",
     ("current", "leave"), (("leave", ARABIC),), "4 days"),
    ("multi-document", "Which team approves Atlas travel exceptions, and how many emergency leave days are available?",
     ("current", "leave"), (("current", TRAVEL), ("leave", ARABIC)), "Travel Operations and 4 days"),
    ("multi-passage", "Give the weekly office attendance requirement for remote workers and the response deadline for travel exceptions.",
     ("current",), (("current", REMOTE), ("current", TRAVEL)), "2 days per week and 18 hours"),
    ("conflict", "What incident filing deadline do the two Atlas handbooks give? Compare them and say whether the handbooks agree.",
     ("current", "safety"), (("current", FILING), ("safety", CONFLICT)), "24 and 36 hours, conflicting"),
    ("missing", "What is the Atlas office's catering supplier VAT registration number?",
     ("current", "leave", "safety"), (), "abstain with no citations"),
    ("version", "What is the current daily parking reimbursement cap for Atlas?",
     ("current",), (("current", NEW),), "38 euros"),
    ("derived-number", "What is the combined number of train and bus rides recorded in the Atlas ride log?",
     ("current",), (("current", RIDES),), "19 rides"),
)


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def use_cancellation_budget():
    LIMITS.update(embeddings=12, generation=8, planning_usd=0.05)


def serve(port, logfile, streaming=False):
    """Instrument just the isolated test process. Send real requests through the existing transport."""
    sys.path.insert(0, str(ROOT / "ai-service"))
    import httpx
    import uvicorn
    import main
    import provider_api
    from documents import chunk, extract
    from provider_config import OPENAI_ENDPOINT, provider_settings

    fixture_root = logfile.resolve().parent
    if (not fixture_root.name.startswith("live-rag-quality-")
        or Path(os.environ["AI_DATA_DIR"]).resolve() != fixture_root / "index"):
        raise RuntimeError("Live evaluation requires a disposable index")
    fixture_passages = {text for name, body in DOCS.items()
                        for _, text in chunk(extract(name + ".md", body.encode("utf-8")))}
    questions = {case[1] for case in CASES}
    embedding_inputs = fixture_passages | questions | {CASES[0][1] + "\n" + CASES[1][1]}
    configured = provider_settings()
    if (configured.mode != "provider" or configured.openai_url != OPENAI_ENDPOINT
        or configured.embedding_model != EMBEDDING or not set(MODELS) <= set(configured.generation_models)):
        raise RuntimeError("Unexpected live evaluation configuration")
    original = provider_api.provider_post
    counters = Counter()
    counter_lock = Lock()
    reserved_cost = 0.0

    def reserve(url, payload):
        nonlocal reserved_cost
        if url == OPENAI_ENDPOINT + "/embeddings":
            kind, model = "embeddings", EMBEDDING
        elif url == OPENAI_ENDPOINT + "/chat/completions" and payload["model"] == OPENAI:
            kind, model = "generation", OPENAI
        elif url in {provider_api.GEMINI_ENDPOINT + GEMINI.split("/", 1)[1] + suffix
                     for suffix in (":generateContent", ":streamGenerateContent?alt=sse")}:
            kind, model = "generation", GEMINI
        else:
            raise RuntimeError("Unexpected upstream evaluation endpoint")
        size = len(json.dumps(payload, ensure_ascii=True).encode("utf-8"))
        output_cap = (payload["max_completion_tokens"] if model == OPENAI else
                      payload["generationConfig"]["maxOutputTokens"] if model == GEMINI else 0)
        byte_limit = LIMITS["embedding_input_bytes" if kind == "embeddings" else "generation_input_bytes"]
        if size > byte_limit or output_cap > LIMITS["completion_tokens"]:
            raise RuntimeError("Live evaluation budget exceeded")
        rate = RATES["embeddings" if kind == "embeddings" else model]
        reservation = (size * rate[0] + output_cap * rate[1]) / 1_000_000
        row = {"request_id": main.request_id.get(), "kind": kind, "model": model, "request_bytes": size,
               "reserved_usd": round(reservation, 10), "started_utc": datetime.now(UTC).isoformat()}
        if kind == "generation":
            user = payload["messages"][1]["content"] if model == OPENAI else payload["contents"][0]["parts"][0]["text"]
            context = json.loads(user)
            if (context["question"] not in questions or not set(context["previous_questions_for_context"]) <= questions
                or any(item["excerpt"] not in fixture_passages for item in context["sources"])):
                raise RuntimeError("Unexpected generation input for the synthetic evaluation")
            row["context"] = context["sources"]
        elif not set(payload["input"]) <= embedding_inputs:
            raise RuntimeError("Unexpected embedding input for the synthetic evaluation")
        with counter_lock:
            if (counters[kind] >= LIMITS[kind] or (kind == "generation" and counters[model] >= LIMITS["generation"] // 2)
                    or reserved_cost + reservation > LIMITS["planning_usd"]):
                raise RuntimeError("Live evaluation budget exceeded")
            reserved_cost += reservation
            counters[kind] += 1
            if kind == "generation":
                counters[model] += 1
        return row

    def record(row, started):
        row["provider_ms"] = round((time.perf_counter() - started) * 1000, 2)
        row["ended_utc"] = datetime.now(UTC).isoformat()
        with logfile.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def measure(url, **kwargs):
        row = reserve(url, kwargs["json"])
        model = row["model"]
        started = time.perf_counter()
        try:
            response = original(url, **kwargs)
            row["status"] = response.status_code
            row["upstream_request_id"] = provider_api.upstream_request_id(response.headers)
            if response.is_success:
                data = response.json()
                usage = data.get("usageMetadata" if model == GEMINI else "usage", {})
                row["usage"] = {key: value for key, value in usage.items() if type(value) is int}
            return response
        except httpx.HTTPError as exc:
            row["error"] = type(exc).__name__
            raise
        finally:
            record(row, started)

    original_stream = main.stream_provider

    async def measure_stream(settings, payload):
        if payload["model"] == GEMINI:
            url, _, body = provider_api._gemini_request(settings, payload, stream=True)
        else:
            url = OPENAI_ENDPOINT + "/chat/completions"
            body = {**payload, "stream": True, "stream_options": {"include_usage": True}}
        row = reserve(url, body)
        started = time.perf_counter()
        row["stream_completed"] = False
        try:
            async with contextlib.aclosing(original_stream(settings, payload)) as stream:
                async for delta, usage in stream:
                    if delta and "first_token_ms" not in row:
                        row["first_token_ms"] = round((time.perf_counter() - started) * 1000, 2)
                    if usage is not None:
                        row["usage"] = usage
                        row["stream_completed"] = True
                    yield delta, usage
        except (asyncio.CancelledError, GeneratorExit) as error:
            if not row["stream_completed"]:
                row["downstream_closed"] = True
                row["error"] = type(error).__name__
            raise
        except Exception as error:
            row["error"] = type(error).__name__
            row["status"] = getattr(error, "status_code", None)
            raise
        finally:
            record(row, started)

    provider_api.provider_post = measure
    if streaming:
        main.stream_provider = measure_stream
    uvicorn.run(main.app, host="127.0.0.1", port=port, access_log=False)


def run(output, api_port, ai_port, selected_cases, streaming=False, reliability=False, cancellation_only=False):
    output.mkdir(parents=True, exist_ok=False)
    opener = build_opener(ProxyHandler({}))
    base = f"http://127.0.0.1:{api_port}/api"
    report = {"budget": LIMITS, "rates_per_million_usd": RATES, "answers": [], "controls": {},
              "documents": DOCS, "cases": CASES, "document_ids": {}, "interruption": []}
    with tempfile.TemporaryDirectory(prefix="live-rag-quality-", dir=output) as folder, contextlib.ExitStack() as handles:
        work = Path(folder)
        trace = work / "upstream.jsonl"
        db = work / "application.sqlite"
        db.touch()
        storage = work / "storage"
        for part in ("app/private", "framework/cache/data", "framework/sessions", "framework/views", "logs"):
            (storage / part).mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, APP_KEY="base64:" + base64.b64encode(secrets.token_bytes(32)).decode(),
                   DB_CONNECTION="sqlite", DB_DATABASE=str(db), LARAVEL_STORAGE_PATH=str(storage), QUEUE_CONNECTION="database",
                   AI_SERVICE_TOKEN=secrets.token_hex(32), AI_SERVICE_URL=f"http://127.0.0.1:{ai_port}",
                   AI_DATA_DIR=str(work / "index"), AI_DAILY_CHAT_LIMIT="0", AI_MODE="provider", XDEBUG_MODE="off",
                   OPENAI_BASE_URL="https://api.openai.com/v1", OPENAI_MODEL=OPENAI, GEMINI_MODEL=GEMINI.split("/")[1],
                   EMBEDDING_MODEL=EMBEDDING, AI_GENERATION_PROVIDER="openai", RAG_RETRIEVAL="vector",
                   RAG_CORRECTIVE_ENABLED="false", RAG_CONTEXT_PASSAGES="8", RAG_CANDIDATES="30",
                   RAG_CONTEXT_CHARS="12000", RAG_SCREEN_INSTRUCTIONS="true", RAG_CHUNK_CHARS="1200", RAG_OVERLAP_CHARS="150",
                   RAG_LOCAL_EVIDENCE="adaptive", APP_DEBUG="false", DB_URL="", CACHE_STORE="database", LOG_CHANNEL="stderr")
        php = ["php", "-d", "variables_order=EGPCS"]
        backend = ROOT / "backend"
        tasks = []

        def start(name, args, directory):
            log = handles.enter_context((work / (name + ".log")).open("wb"))
            tasks.append(subprocess.Popen(args, cwd=directory, env=env, stdout=log, stderr=subprocess.STDOUT,
                                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0))

        def api(path, method="GET", payload=None, *, actor=None, org=None, expect=200, mime="application/json"):
            headers = {"Accept": "application/json", "Content-Type": mime}
            if actor:
                headers["Authorization"] = "Bearer " + actor["token"]
            if org:
                headers["X-Organization-Id"] = org
            if isinstance(payload, dict):
                payload = json.dumps(payload).encode()
            try:
                response = opener.open(Request(base + path, data=payload, headers=headers, method=method), timeout=170)
            except HTTPError as error:
                response = error
            with response:
                data = response.read()
                if expect is not None and response.status != expect:
                    raise RuntimeError(f"{method} {path}: HTTP {response.status}, expected {expect}")
                return response.status, json.loads(data) if data else {}, response.headers.get("X-Request-Id")

        def request(*args, **kwargs):
            return api(*args, **kwargs)[1]

        def register(label):
            password = secrets.token_hex(16)
            return request("/register", "POST", {"name": label, "email": secrets.token_hex(12) + "@example.com",
                           "password": password, "password_confirmation": password}, expect=201)

        def control(label, result):
            report["controls"][label] = bool(result)
            if not result:
                raise RuntimeError(f"Failed defensive check: {label}")

        def read_stream(query, actor, org, *, close_on_claim=False, close_on_retrieving=False, close_on_generating=False):
            headers = {"Authorization": "Bearer " + actor["token"], "X-Organization-Id": org,
                       "Content-Type": "application/json", "Accept": "application/json, application/x-ndjson"}
            request_path = Request(base + "/chat/stream", json.dumps(query).encode(), headers)
            started = time.perf_counter()
            extra = {"started_utc": datetime.now(UTC).isoformat(), "events": []}
            try:
                response = opener.open(request_path, timeout=175)
            except HTTPError as error:
                response = error
            with response:
                status, identifier = response.status, response.headers.get("X-Request-Id")
                if status != 200:
                    return status, {}, identifier, extra
                for line in response:
                    event = json.loads(line)
                    event_type = event.get("stage", event["type"])
                    extra["events"].append({"type": event_type, "elapsed_ms": round((time.perf_counter() - started) * 1000, 2)})
                    if (close_on_retrieving and event_type == "retrieving") or (close_on_generating and event_type == "generating"):
                        extra["client_closed_after_" + event_type + "_status"] = True
                        extra["client_close_utc"] = datetime.now(UTC).isoformat()
                        return 200, {}, identifier, extra
                    if event["type"] == "claim" and "first_claim_ms" not in extra:
                        extra["first_claim_ms"] = round((time.perf_counter() - started) * 1000, 2)
                        if close_on_claim:
                            extra["client_closed_before_final"] = True
                            extra["client_close_utc"] = datetime.now(UTC).isoformat()
                            return 200, {}, identifier, extra
                    if event["type"] == "error":
                        return event["status"], {}, identifier, extra
                    if event["type"] == "final":
                        return 200, event["answer"], identifier, extra
            return 502, {}, identifier, extra

        try:
            subprocess.run(php + ["artisan", "migrate", "--no-interaction"], cwd=backend, env=env, check=True,
                           stdout=subprocess.DEVNULL)
            start("fastapi", [sys.executable, str(Path(__file__).resolve()), "--serve", str(ai_port), str(trace),
                              *(["cancel"] if cancellation_only else ["stream"] if streaming else [])], ROOT / "ai-service")
            start("laravel", php + ["-S", f"127.0.0.1:{api_port}", str(backend / "vendor/laravel/framework/src/Illuminate/Foundation/resources/server.php")], backend / "public")
            start("queue", php + ["artisan", "queue:work", "--timeout=330", "--tries=1", "--no-interaction"], backend)
            for _ in range(40):
                if any(process.poll() is not None for process in tasks):
                    raise RuntimeError("Disposable evaluation process stopped")
                try:
                    with opener.open(base + "/readiness", timeout=4) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(.4)
            else:
                raise RuntimeError("Disposable evaluation stack did not become ready")

            owner, auditor, outsider = (register(label) for label in ("Evaluation owner", "Evaluation member", "Other tenant"))
            actors = {model: register("Evaluation reviewer") for model in MODELS}
            org = request("/organizations", "POST", {"name": "Synthetic Atlas"}, actor=owner, expect=201)["id"]
            foreign_org = request("/organizations", "POST", {"name": "Synthetic outside workspace"}, actor=outsider, expect=201)["id"]
            policy = f"/organizations/{org}/provider-policy"
            request(policy, "PUT", {"allows_provider_processing": True, "provider_model": None}, actor=owner)
            for actor in (*actors.values(), auditor):
                request(f"/organizations/{org}/members", "POST", {"user_id": actor["user"]["id"], "role": "member"},
                        actor=owner, expect=204)
            ids = report["document_ids"]
            for name in ("previous", "leave", "safety", "current"):
                boundary = secrets.token_hex(12)
                fields = ({"supersedes_id": ids["previous"]} if name == "current" else
                          {"restricted": 1} if name == "safety" else {})
                multipart = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}.md"\r\nContent-Type: text/markdown\r\n\r\n{DOCS[name]}\r\n'
                for key, value in fields.items():
                    multipart += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                doc = request("/documents", "POST", (multipart + f"--{boundary}--\r\n").encode(),
                              actor=owner, org=org, expect=202, mime=f"multipart/form-data; boundary={boundary}")
                ids[name] = doc["id"]
                for _ in range(45):
                    result = request(f'/documents/{doc["id"]}', actor=owner, org=org)
                    if result["status"] in {"ready", "failed"}:
                        break
                    time.sleep(1)
                if result["status"] != "ready":
                    raise RuntimeError(f"Synthetic index unavailable: {name}")

            safety = f'/documents/{ids["safety"]}'
            blocked = {"question": "What is the filing deadline?", "document_ids": [ids["safety"]]}
            control("restricted_without_grant", api("/chat", "POST", blocked, actor=auditor, org=org, expect=None)[0] == 422)
            control("foreign_workspace_membership", api("/chat", "POST", blocked, actor=outsider, org=org, expect=None)[0] == 404)
            control("cross_tenant_document", api("/chat", "POST", blocked, actor=outsider, org=foreign_org, expect=None)[0] == 422)
            request(safety + "/access", "PUT", {"restricted": True, "user_ids": [a["user"]["id"] for a in actors.values()]},
                    actor=owner, org=org, expect=204)
            control("grant_enables_access", request(safety, actor=actors[OPENAI], org=org)["id"] == ids["safety"])
            archived = {"question": "What is the parking limit?", "document_ids": [ids["previous"]]}
            control("archive_excluded_from_chat", api("/chat", "POST", archived, actor=auditor, org=org, expect=None)[0] == 422)
            comparison = request("/document-comparisons", "POST", {"document_ids": [ids["previous"], ids["current"]]}, actor=owner, org=org)
            compare_json = json.dumps(comparison)
            control("version_comparison", OLD in compare_json and NEW in compare_json)

            for model, actor in actors.items():
                request(policy, "PUT", {"allows_provider_processing": True, "provider_model": model}, actor=owner)
                if cancellation_only:
                    for probe, options in (("retrieval", {"close_on_retrieving": True}),
                                           ("before_first_claim", {"close_on_generating": True}),
                                           ("active", {"close_on_claim": True})):
                        query = {"question": CASES[4][1], "model": model, "document_ids": [ids[name] for name in CASES[4][2]],
                                 "client_turn_id": str(uuid4())}
                        before = request("/conversations", actor=actor, org=org)["data"]
                        status, final, identifier, events = read_stream(query, actor, org, **options)
                        after = request("/conversations", actor=actor, org=org)["data"]
                        result = {"provider": model, "probe": probe, "status": status, "request_id": identifier,
                                  "partial_sent_as_final": bool(final), "saved_after_close": len(after) > len(before), **events}
                        report["interruption"].append(result)
                        if probe == "active":
                            retry_status, saved, retry_id, retry_events = read_stream(query, actor, org)
                            result.update(retry_status=retry_status, retry_id=retry_id, retry_events=retry_events)
                            if saved:
                                duplicate_status, duplicate, duplicate_id, _ = read_stream(query, actor, org)
                                conversation = request("/conversations/" + str(saved["conversation_id"]), actor=actor, org=org)
                                result.update(duplicate_status=duplicate_status, duplicate_id=duplicate_id,
                                              duplicate_reused_message=duplicate.get("assistant_message_id") == saved["assistant_message_id"],
                                              message_count=len(conversation["messages"]))
                    continue
                if reliability:
                    cancelled_query = {"question": CASES[4][1], "model": model,
                                       "document_ids": [ids[name] for name in CASES[4][2]], "client_turn_id": str(uuid4())}
                    before = request("/conversations", actor=actor, org=org)["data"]
                    interrupted, partial, interrupted_id, interruption = read_stream(cancelled_query, actor, org, close_on_claim=True)
                    after = request("/conversations", actor=actor, org=org)["data"]
                    recovered_status, recovered, retry_id, _ = read_stream(cancelled_query, actor, org)
                    duplicate_status, duplicate, duplicate_id, _ = read_stream(cancelled_query, actor, org)
                    saved_messages = request("/conversations/" + str(recovered["conversation_id"]), actor=actor, org=org)["messages"] if recovered else []
                    report["interruption"].append({"provider": model, "status": interrupted, "request_id": interrupted_id,
                        "retry_id": retry_id, "duplicate_id": duplicate_id, "retry_status": recovered_status,
                        "duplicate_status": duplicate_status, **interruption, "partial_sent_as_final": bool(partial),
                        "new_conversation_after_close": len(after) > len(before),
                        "duplicate_reused_message": bool(recovered) and recovered["assistant_message_id"] == duplicate.get("assistant_message_id"),
                        "persisted_messages_after_retry": len(saved_messages)})
                prior = None
                failed_multi = None
                for case, question, docs, _, _ in CASES:
                    if selected_cases and case not in selected_cases and (case != "single" or "follow-up" not in selected_cases):
                        continue
                    query = {"question": question, "model": model, "document_ids": [ids[name] for name in docs]}
                    if case == "follow-up":
                        query["conversation_id"] = prior
                    started = time.perf_counter()
                    extra = {}
                    if streaming:
                        query["client_turn_id"] = str(uuid4())
                        status, body, identifier, extra = read_stream(query, actor, org)
                        if body:
                            saved = request("/conversations/" + str(body["conversation_id"]), actor=actor, org=org)
                            extra["persisted"] = any(
                                item["id"] == body["assistant_message_id"] and item["content"] == body["answer"]
                                and item["sources"] == body["sources"] for item in saved["messages"])
                    else:
                        status, body, identifier = api("/chat", "POST", query, actor=actor, org=org, expect=None)
                    report["answers"].append({"case": case, "provider": model, "status": status, "request_id": identifier,
                                              "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                                              **extra,
                                              **{key: body[key] for key in ("model", "answer", "sources", "usage", "routing") if key in body}})
                    if case == "single":
                        prior = body.get("conversation_id")
                    if case == "multi-document" and status in {502, 503, 504}:
                        failed_multi = query
                    print(f"{model} {case} HTTP {status}", flush=True)
                if reliability and failed_multi:
                    status, retried, identifier, events = read_stream(failed_multi, actor, org)
                    report.setdefault("timeout_retries", []).append({"provider": model, "case": "multi-document",
                        "status": status, "request_id": identifier, "returned_answer": bool(retried), **events})
                if reliability:
                    early_query = {"question": CASES[1][1], "model": model,
                                   "document_ids": [ids["current"]], "client_turn_id": str(uuid4())}
                    status, _, identifier, events = read_stream(early_query, auditor, org, close_on_retrieving=True)
                    report.setdefault("early_disconnect", []).append({"provider": model, "status": status,
                        "request_id": identifier, **events})
            request(safety + "/access", "PUT", {"restricted": True, "user_ids": []}, actor=owner, org=org, expect=204)
            control("revocation_denies_previous_member", api(safety, actor=actors[OPENAI], org=org, expect=None)[0] == 404)
            request(safety, "DELETE", actor=owner, org=org, expect=204)
            control("deleted_document_excluded", api("/chat", "POST", blocked, actor=auditor, org=org, expect=None)[0] == 422)
            import sqlite3
            with contextlib.closing(sqlite3.connect(work / "index" / "knowledge.sqlite")) as index:
                scope = (f"org-{org}", str(ids["safety"]))
                remaining = index.execute("SELECT COUNT(*) FROM chunks WHERE owner=? AND document=?", scope).fetchone()[0]
                tombstone = index.execute("SELECT 1 FROM deleted_documents WHERE owner=? AND document=?", scope).fetchone()
            control("index_chunks_removed_and_tombstone_written", remaining == 0 and tombstone == (1,))
        finally:
            for process in reversed(tasks):
                if process.poll() is None:
                    process.terminate()
            for process in tasks:
                process.wait(timeout=10)
            report["upstream"] = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()] if trace.exists() else []
            report["stage_logs"] = []
            for filename, prefixes in (
                ("fastapi.log", ("rag.stage request_id=", "rag.provider_attempt request_id=",
                                 "rag.provider_headers request_id=", "rag.provider_first_delta request_id=", "rag.provider_stream request_id=")),
                ("laravel.log", ("knowledge.chat_stage {",)),
            ):
                log = work / filename
                if log.exists():
                    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                        for prefix in prefixes:
                            if (position := line.find(prefix)) >= 0:
                                report["stage_logs"].append(line[position:])
                                break
            dump(output / "evidence.json", report)


if __name__ == "__main__":
    if len(sys.argv) in (4, 5) and sys.argv[1] == "--serve":
        if len(sys.argv) == 5 and sys.argv[4] == "cancel":
            use_cancellation_budget()
        serve(int(sys.argv[2]), Path(sys.argv[3]), len(sys.argv) == 5 and sys.argv[4] in {"stream", "cancel"})
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--api-port", type=int, default=8950)
        parser.add_argument("--ai-port", type=int, default=8951)
        parser.add_argument("--cases", nargs="+", choices=[case[0] for case in CASES])
        parser.add_argument("--prior-evidence", type=Path)
        parser.add_argument("--streaming", action="store_true")
        parser.add_argument("--reliability", action="store_true", help="Observe disconnect and retry behavior for each provider")
        parser.add_argument("--cancellation-only", action="store_true", help="Use the separately approved small cancellation budget")
        args = parser.parse_args()
        if args.prior_evidence:
            prior = json.loads(args.prior_evidence.read_text(encoding="utf-8"))
            already = Counter(item["kind"] for item in prior["upstream"])
            cases = set(args.cases or (case[0] for case in CASES))
            if "follow-up" in cases:
                cases.add("single")
            planned = len(cases) * len(MODELS)
            if already["embeddings"] + len(DOCS) + planned > LIMITS["embeddings"] or already["generation"] + planned > LIMITS["generation"]:
                parser.error("This retest would exceed the combined live evaluation budget")
        if args.reliability and (not args.streaming or args.prior_evidence):
            parser.error("--reliability requires a newly approved streaming run")
        if args.cancellation_only:
            if args.cases or args.reliability or args.prior_evidence:
                parser.error("The standalone cancellation run does not accept scored cases or earlier run evidence")
            use_cancellation_budget()
        run(args.output.resolve(), args.api_port, args.ai_port, args.cases, args.streaming or args.cancellation_only,
            args.reliability, args.cancellation_only)
