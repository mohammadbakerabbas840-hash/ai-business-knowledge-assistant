"""Require a compatible three-service release with the requested source revision."""
import argparse
import json
import re
import sys
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Frontend origin")
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{7,40}", args.revision):
        parser.error("Expected a lowercase Git revision.")
    try:
        request = Request(args.url.rstrip("/") + "/api/release", headers={"Accept": "application/json"})
        with build_opener(NoRedirect).open(request, timeout=8) as response:
            payload = json.loads(response.read(4096))
        services = payload["services"]
        compatible = payload["status"] == "compatible" and set(services) == {"next", "laravel", "fastapi"}
        protocol = services["next"]["protocol"]
        if compatible and re.fullmatch(r"[1-9][0-9]{0,3}", protocol) and all(
            service["revision"] == args.revision and service["protocol"] == protocol
            for service in services.values()
        ):
            print(f"Compatible Next.js, Laravel and FastAPI revision {args.revision}.")
            return 0
    except (OSError, ValueError, KeyError, TypeError):
        pass
    print("Release gate failed. Check frontend, Laravel and FastAPI revisions and protocol compatibility.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
