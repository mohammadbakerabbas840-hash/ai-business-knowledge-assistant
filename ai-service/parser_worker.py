"""Private child process for handling untrusted documents."""
import json
import os
import sys


def apply_limits() -> None:
    if os.name == "posix":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (25, 25))
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (32 * 1024 * 1024, 32 * 1024 * 1024))


def main() -> None:
    apply_limits()
    from documents import DocumentError, chunk, extract

    try:
        analytics = sys.argv[2:] == ["--analytics"]
        if analytics:
            options = sys.stdin.buffer.readline(2502)
            if len(options) > 2501 or not options.endswith(b"\n"):
                raise DocumentError("Invalid spreadsheet request.")
            options = json.loads(options)
        data = sys.stdin.buffer.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise DocumentError("Maximum document size is 10 MB")
        if analytics:
            from spreadsheet_analytics import analyze

            result = {"analytics": analyze(sys.argv[1], data, options)}
        else:
            result = {"chunks": chunk(extract("upload" + sys.argv[1], data))}
    except DocumentError as exc:
        result = {"error": str(exc)}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
