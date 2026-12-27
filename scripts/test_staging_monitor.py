import json
import subprocess

import staging_monitor as monitor


def test_snapshot_collects_counts_and_resources_without_copying_raw_logs(monkeypatch, tmp_path):
    database, ai, worker = "1" * 12, "2" * 12, "3" * 12

    def command(*args):
        if args[0] == "ps":
            return {"database": database, "ai": ai, "worker": worker}.get(args[-1].split("=")[-1], "")
        if args[0] == "inspect":
            return "exited" if args[-1] == worker else "running healthy"
        if args[0] == "logs":
            return ("sensitive synthetic prompt\nrag.provider_attempt request_id=private operation=embedding failure=ReadTimeout\n"
                    "rag.provider_stream request_id=private failure=cancelled")
        if args[0] == "stats":
            return "5.4% 12.2%\n92.1% 93.3%"
        if args[2] == "pg_isready":
            return "accepting connections"
        if args[2] == "psql":
            return "2" if monitor.COUNTS["queue_failures"] in args else "1"
        return "device 100 95 5 95% /private"

    monkeypatch.setattr(monitor, "docker", command)
    signals = monitor.snapshot("knowledge-verify-0123456789", 3000, 60)
    assert signals["worker"] == "unavailable"
    assert signals["postgresql"] == "ready"
    assert signals["queue_failures"] == 2
    assert signals["indexing_failures"] == signals["provider_failures"] == 1
    assert signals["cpu_over_90_percent"] == signals["memory_over_90_percent"] == 1
    assert signals["database_storage_over_90_percent"] == signals["ai_storage_over_90_percent"] == 1
    inbox = tmp_path / "alerts.jsonl"
    assert monitor.local_alerts(inbox, signals, {}) == 1
    assert monitor.local_alerts(inbox, signals, signals) == 0
    assert monitor.local_alerts(inbox, {**signals, "worker": "ready"}, signals) == 1
    raw = inbox.read_text(encoding="utf-8")
    assert "synthetic prompt" not in raw and "request_id" not in raw
    alert, recovery = (json.loads(line) for line in raw.splitlines())
    assert alert["faults"]["worker"] == "unavailable"
    assert recovery["recovered"] == {"worker": "ready"}


def test_docker_provider_logs_include_stderr_only_on_a_successful_command(monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 0, "", "safe event"))
    assert monitor.docker("logs", "test") == "safe event"
    assert monitor.docker("inspect", "test") == ""


def test_fpm_monitor_samples_private_storage_on_php_and_detects_stopped_pool(monkeypatch):
    php = "4" * 12
    api = "5" * 12
    state = ["running"]
    probes = []

    def command(*args):
        if args[0] == "ps":
            return {"php": php, "api": api}.get(args[-1].split("=")[-1], "")
        if args[0] == "inspect":
            return state[0] if args[-1] == php else "running healthy"
        if args[0] == "exec" and args[2] == "df":
            probes.append(args[1])
            return "device 100 95 5 95% /private"
        return None

    monkeypatch.setattr(monitor, "docker", command)
    signals = monitor.snapshot("knowledge-verify-0123456789", 3000, 60)
    assert probes == [php]
    assert signals["php"] == "ready" and signals["api_storage_over_90_percent"] == 1
    state[0] = "exited"
    signals = monitor.snapshot("knowledge-verify-0123456789", 3000, 60)
    assert signals["php"] == "unavailable" and signals["api_storage_over_90_percent"] == "unknown"
    assert probes == [php]
