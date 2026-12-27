"""Sample an isolated Docker stage and deliver state-change alerts to a local inbox."""
import argparse
from datetime import UTC, datetime
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


SERVICES = ("frontend", "api", "database", "worker", "ai", "parser", "scheduler")
COUNTS = {
    "queue_failures": "SELECT count(*) FROM failed_jobs",
    "indexing_failures": "SELECT count(*) FROM documents WHERE status = 'failed'",
}
PROVIDER_FAULT = re.compile(r"\brag\.provider_(?:attempt|stream)\b[^\r\n]{0,400}\bfailure=(\w+)")
OPENER = build_opener(ProxyHandler({}))


def docker(*args: str) -> str | None:
    try:
        result = subprocess.run(["docker", *args], text=True, encoding="utf-8", errors="replace",
                                capture_output=True, timeout=12, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return (result.stdout + result.stderr).strip() if args[0] == "logs" else result.stdout.strip()


def readiness(port: int) -> str:
    try:
        with OPENER.open(f"http://127.0.0.1:{port}/api/readiness", timeout=5) as response:
            return "ready" if json.loads(response.read(512)) == {"status": "ready"} else "unavailable"
    except (URLError, OSError, ValueError):
        return "unavailable"


def resources(containers: dict[str, str], *, upload_service: str = "api") -> dict[str, str | int]:
    signals: dict[str, str | int] = {"cpu_over_90_percent": "unknown", "memory_over_90_percent": "unknown"}
    if containers:
        stats = docker("stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemPerc}}", *containers.values())
        if stats and all(re.fullmatch(r"\d+(?:\.\d+)?% \d+(?:\.\d+)?%", line) for line in stats.splitlines()):
            values = [tuple(float(value.rstrip("%")) for value in line.split()) for line in stats.splitlines()]
            signals["cpu_over_90_percent"] = sum(cpu >= 90 for cpu, _ in values)
            signals["memory_over_90_percent"] = sum(memory >= 90 for _, memory in values)
    for service, path in {"database": "/var/lib/postgresql/data", "ai": "/app/data", "api": "/app/storage/app/private"}.items():
        name = f"{service}_storage_over_90_percent"
        signals[name] = "unknown"
        if identifier := containers.get(upload_service if service == "api" else service):
            report = docker("exec", identifier, "df", "-P", path)
            if report and (usage := re.search(r"\b(\d+)%\s", report)):
                signals[name] = int(int(usage[1]) >= 90)
    return signals


def snapshot(project: str, port: int, window: int) -> dict[str, str | int]:
    signals: dict[str, str | int] = {"application": "unknown"}
    containers = {}
    for service in (*SERVICES, "php"):
        identifier = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}",
                            "--filter", f"label=com.docker.compose.service={service}")
        if service == "php" and identifier == "":
            continue  # The default stack serves PHP directly in api.
        if not identifier or not re.fullmatch(r"[a-f0-9]{12,64}", identifier):
            signals[service] = "unknown"
            continue
        state = docker("inspect", "--format", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}", identifier)
        signals[service] = ("ready" if state in {"running", "running healthy"} else "unavailable")
        if state and state.startswith("running"):
            containers[service] = identifier
    if frontend := containers.get("frontend"):
        if docker("port", frontend, "3000/tcp") == f"127.0.0.1:{port}":
            signals["application"] = readiness(port)
    database = containers.get("database")
    signals["postgresql"] = "unknown"
    for name in COUNTS:
        signals[name] = "unknown"
    if database:
        probe = docker("exec", database, "pg_isready", "-U", "knowledge", "-d", "knowledge")
        signals["postgresql"] = "ready" if probe is not None else "unavailable"
        for name, query in COUNTS.items():
            value = docker("exec", database, "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-U", "knowledge", "-d", "knowledge", "-c", query)
            signals[name] = int(value) if value and value.isascii() and value.isdecimal() else "unknown"
    ai = containers.get("ai")
    signals["provider_failures"] = "unknown"
    if ai:
        logs = docker("logs", "--since", f"{window}s", "--tail", "1000", ai)
        if logs is not None:
            signals["provider_failures"] = sum(value not in {"none", "ok", "cancelled"}
                                                for value in PROVIDER_FAULT.findall(logs))
    signals.update(resources(containers, upload_service="php" if "php" in signals else "api"))
    return signals


def local_alerts(inbox: Path, signals: dict[str, str | int], previous: dict[str, str | int]) -> int:
    change = {name: value for name, value in signals.items() if value != previous.get(name)}
    bad = {name: value for name, value in change.items() if value in {"unknown", "unavailable"} or isinstance(value, int) and value > 0}
    recovered = {name: value for name, value in change.items()
                 if name in previous and value in {"ready", 0} and previous[name] not in {"ready", 0}}
    if not (bad or recovered):
        return 0
    received = {"time": datetime.now(UTC).isoformat(), "scope": "isolated-staging", "faults": bad, "recovered": recovered}
    inbox.parent.mkdir(parents=True, exist_ok=True)
    with inbox.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(received) + "\n")
    return 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--inbox", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=1)
    parser.add_argument("--interval", type=int, default=30)
    options = parser.parse_args()
    if (not re.fullmatch(r"knowledge-verify-[a-f0-9]{10}", options.project)
            or not 1024 <= options.port <= 65535 or not 1 <= options.samples <= 120
            or not 10 <= options.interval <= 300):
        parser.error("Specify the isolated staging project and bounded port, samples and interval")
    previous = {}
    for index in range(options.samples):
        signals = snapshot(options.project, options.port, options.interval * 2)
        delivered = local_alerts(options.inbox, signals, previous)
        print(json.dumps({"signals": signals, "delivered": delivered}), flush=True)
        previous = signals
        if index + 1 < options.samples:
            time.sleep(options.interval)


if __name__ == "__main__":
    main()
