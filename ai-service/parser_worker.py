"""Private child process for handling untrusted documents."""
import json
import os
import sys


def apply_limits() -> None:
    if os.name == "posix":
        import resource
        # Hard ceilings inherited by Poppler and Tesseract. Never relax an
        # administrator's tighter soft or hard limits.
        for kind, ceiling in (
            (resource.RLIMIT_CPU, 25),
            (resource.RLIMIT_AS, 320 * 1024**2),
            (resource.RLIMIT_FSIZE, 16 * 1024**2),
            (resource.RLIMIT_NOFILE, 64),
            (resource.RLIMIT_CORE, 0),
        ):
            soft, hard = resource.getrlimit(kind)
            cap = min([ceiling] + [v for v in (soft, hard) if v != resource.RLIM_INFINITY])
            resource.setrlimit(kind, (cap, cap))


def main() -> None:
    apply_limits()
    from documents import DocumentError, chunk, extract

    analytics = sys.argv[2:] == ["--analytics"]
    if analytics:
        from spreadsheet_analytics import analyze
        import spreadsheet_pdf  # Preload trusted app code before filesystem restrictions.
    if sys.platform == "linux":
        try:
            from parser_sandbox import confine
            confine(sys.argv[1] == ".pdf" and not analytics)
        except Exception:
            sys.exit(78)  # supervisor permanently closes admission

    try:
        if analytics:
            options = sys.stdin.buffer.readline(2502)
            if len(options) > 2501 or not options.endswith(b"\n"):
                raise DocumentError("Invalid spreadsheet request.")
            options = json.loads(options)
        data = sys.stdin.buffer.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise DocumentError("Maximum document size is 10 MB")
        if analytics:
            result = {"analytics": analyze(sys.argv[1], data, options)}
        else:
            result = {"chunks": chunk(extract("upload" + sys.argv[1], data))}
    except DocumentError as exc:
        result = {"error": str(exc)}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
