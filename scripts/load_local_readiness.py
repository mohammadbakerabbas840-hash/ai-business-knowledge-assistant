"""Measure read-only readiness requests against a disposable loopback stack."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import math
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def probe(base_url: str, count: int, concurrency: int) -> dict:
    parts = urlsplit(base_url)
    try:
        is_loopback = ipaddress.ip_address(parts.hostname or "").is_loopback
    except ValueError:
        is_loopback = False
    if not is_loopback or parts.scheme != "http" or parts.username or parts.password or parts.path not in {"", "/"} or parts.query or parts.fragment:
        raise ValueError("Use a direct loopback URL such as http://127.0.0.1:3000")
    if not 1 <= concurrency <= 8 or not concurrency <= count <= 25:
        raise ValueError("Use 1–25 requests and 1–8 concurrent workers")
    endpoint = base_url.rstrip("/") + "/api/readiness"

    def request(_):
        before = perf_counter()
        opener = build_opener(ProxyHandler({}), NoRedirects())
        try:
            with opener.open(Request(endpoint, headers={"Accept": "application/json"}), timeout=8) as response:
                status = response.status
                response.read(1024)
        except HTTPError as error:
            status = error.code
            error.close()
        except (URLError, TimeoutError):
            status = 0
        return status, (perf_counter() - before) * 1000

    started = perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        results = list(executor.map(request, range(count)))
    elapsed = perf_counter() - started
    timings = sorted(item[1] for item in results)
    return {
        "route": "/api/readiness", "requests": count, "concurrency": concurrency,
        "status_counts": {str(status): sum(item[0] == status for item in results)
                          for status in sorted({item[0] for item in results})},
        "throughput_per_second": round(count / elapsed, 2),
        "p50_ms": round(timings[math.ceil(count * .50) - 1], 2),
        "p95_ms": round(timings[math.ceil(count * .95) - 1], 2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:3000")
    parser.add_argument("--count", type=int, default=24)
    parser.add_argument("--concurrency", type=int, default=4)
    options = parser.parse_args()
    measured = probe(options.url, options.count, options.concurrency)
    print(json.dumps(measured, indent=2))
    raise SystemExit(0 if measured["status_counts"] == {"200": options.count} else 1)
