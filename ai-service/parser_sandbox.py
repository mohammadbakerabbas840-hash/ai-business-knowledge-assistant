"""Unprivileged, inherited Linux restrictions for a single parser invocation.

Install only in a fresh single-threaded worker, before reading any job bytes.
The supervisor must retain its ability to signal and reap the worker.
"""
import ctypes as c
import errno
import os
from pathlib import Path
import platform
import sys
import sysconfig

# Linux UAPI numbers shared by native x86-64 and AArch64.
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
READ_FILE, READ_DIR, EXECUTE, WRITE_FILE = 4, 8, 1, 2
READ = READ_FILE | READ_DIR
# Regular files/directories only. No device, socket, FIFO or symlink creation.
SCRATCH = READ | WRITE_FILE | (1 << 4) | (1 << 5) | (1 << 7) | (1 << 8) | (1 << 14)


class Ruleset(c.Structure):
    _fields_ = [("filesystem", c.c_uint64), ("network", c.c_uint64), ("scopes", c.c_uint64)]


class PathRule(c.Structure):
    _layout_ = "ms"
    _pack_ = 1
    _fields_ = [("access", c.c_uint64), ("parent", c.c_int32)]


class Comparison(c.Structure):
    _fields_ = [("argument", c.c_uint), ("operation", c.c_int),
                ("value", c.c_uint64), ("mask", c.c_uint64)]


def checked(result):
    if result < 0:
        raise OSError(c.get_errno(), "Worker containment unavailable")
    return result


def filesystem(libc, scratch, tools):
    # Handle all filesystem rights through ABI 6, TCP bind/connect and both
    # abstract Unix sockets and signals outside this job's Landlock domain.
    if checked(libc.syscall(CREATE_RULESET, 0, 0, 1)) < 6:
        raise RuntimeError("Landlock ABI 6 or newer required")
    attributes = Ruleset((1 << 16) - 1, 3, 3)
    rules = checked(libc.syscall(CREATE_RULESET, c.byref(attributes), c.sizeof(attributes), 0))

    def permit(path, rights):
        fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        try:
            rule = PathRule(rights, fd)
            checked(libc.syscall(ADD_RULE, rules, 1, c.byref(rule), 0))
        finally:
            os.close(fd)

    try:
        permit(scratch, SCRATCH)
        permit("/dev/null", READ_FILE | WRITE_FILE)
        # No permission for /proc, /run, sibling scratch or the app directory.
        for path in {sysconfig.get_path("stdlib"), sysconfig.get_path("platstdlib"),
                     sysconfig.get_path("purelib"), sysconfig.get_path("platlib"),
                     "/usr/lib", "/usr/share/fonts", "/usr/share/tesseract-ocr",
                     "/usr/share/poppler", "/usr/share/locale", "/usr/share/zoneinfo",
                     "/etc/fonts", "/var/cache/fontconfig"}:
            if os.path.isdir(path):
                permit(path, READ)
        for path in ("/etc/ld.so.cache", "/etc/localtime"):
            if os.path.isfile(path):
                permit(path, READ_FILE)
        for tool in tools:
            permit(tool, READ_FILE | EXECUTE)
        if tools:
            loader = ("/lib64/ld-linux-x86-64.so.2" if platform.machine() == "x86_64"
                      else "/lib/ld-linux-aarch64.so.1")
            permit(loader, READ_FILE | EXECUTE)
        checked(libc.syscall(RESTRICT_SELF, rules, 0))
    finally:
        os.close(rules)


# Default denial also covers future syscalls, socket creation/connection,
# io_uring, namespace changes, process-group changes, tracing, pidfds, IPC
# and metadata mutation (chmod/chown are not covered by Landlock).
COMMON = """
read readv pread64 preadv write writev pwrite64 close close_range lseek
open openat access faccessat faccessat2 stat lstat fstat newfstatat statx
statfs fstatfs getdents64 readlink readlinkat getcwd chdir fchdir
unlink unlinkat rmdir mkdir mkdirat rename renameat renameat2 ftruncate
fsync fdatasync dup dup2 dup3 pipe pipe2 umask
brk mmap mprotect munmap mremap madvise futex set_tid_address
set_robust_list rseq arch_prctl getrandom
rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack restart_syscall
getpid getppid gettid getpgrp getpgid getsid getuid geteuid getgid getegid
getgroups uname sysinfo getrusage times gettimeofday clock_gettime
clock_getres clock_nanosleep nanosleep time sched_yield sched_getaffinity
getcpu poll ppoll select pselect6 epoll_create1 epoll_ctl epoll_wait epoll_pwait
exit exit_group
""".split()


def syscalls(lib, native):
    import fcntl
    import termios

    allow, deny = 0x7fff0000, 0x00050000
    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Comparison)]
    lib.seccomp_load.argtypes = lib.seccomp_release.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None
    ctx = lib.seccomp_init(deny | errno.EPERM)
    if not ctx:
        raise RuntimeError("Cannot initialize syscall restrictions")

    def rule(name, action=allow, equals=None, argument=0):
        nr = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
        if nr < 0:  # architecture-specific or absent: default denial remains
            return
        cmp = Comparison(argument, 4, equals, 0) if equals is not None else None  # SCMP_CMP_EQ
        if lib.seccomp_rule_add_array(ctx, action, nr, int(cmp is not None), c.byref(cmp) if cmp else None):
            raise RuntimeError("Cannot install parser syscall rule")

    try:
        for name in COMMON:
            rule(name)
        # Python file openers set close-on-exec. No generic ioctl, F_SETOWN
        # (asynchronous signals), pipe enlargement or advisory file leases.
        rule("ioctl", equals=termios.FIOCLEX, argument=1)
        for op in (fcntl.F_DUPFD, fcntl.F_DUPFD_CLOEXEC, fcntl.F_GETFD, fcntl.F_SETFD,
                   fcntl.F_GETFL, fcntl.F_SETFL):
            rule("fcntl", equals=op, argument=1)
        rule("prlimit64", equals=0)  # local process only, bounded by inherited hard limits
        if native:
            # Only OCR jobs need descendants. Landlock restricts exec targets
            # and confines signals to this domain. clone3's pointed-to flags
            # cannot be inspected by seccomp, so require libc's clone fallback.
            for name in ("fork", "vfork", "execve", "wait4", "waitid", "kill", "tgkill"):
                rule(name)
            rule("clone3", deny | errno.ENOSYS)
            for flags in (0x11, 0x1200011, 0x4111, 0x3d0f00):  # fork, libc fork, vfork, pthread
                rule("clone", equals=flags)
        if lib.seccomp_load(ctx):
            raise RuntimeError("Cannot activate parser syscall policy")
    finally:
        lib.seccomp_release(ctx)


def confine(ocr: bool):
    if sys.platform != "linux" or platform.machine() not in {"x86_64", "aarch64"} or c.sizeof(c.c_void_p) != 8:
        raise RuntimeError("Unsupported parser security platform")
    scratch = Path(os.environ["TMPDIR"])
    if (not scratch.is_absolute() or scratch.resolve(strict=True) != scratch
            or scratch.stat().st_uid != os.geteuid() or scratch.stat().st_mode & 0o077):
        raise PermissionError("Invalid parser scratch directory")
    tools = []
    if ocr:
        for key, name in (("OCR_TESSERACT", "tesseract"), ("OCR_PDFTOPPM", "pdftoppm")):
            tool = os.environ.get(key)
            if tool:
                if tool != "/usr/bin/" + name:
                    raise PermissionError("Unexpected OCR executable")
                tools.append(tool)
    os.chdir(scratch)
    os.umask(0o077)
    libc = c.CDLL(None, use_errno=True)
    seccomp = c.CDLL("libseccomp.so.2")
    checked(libc.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
    filesystem(libc, scratch, tools)
    syscalls(seccomp, bool(tools))


if __name__ == "__main__":
    # Startup probe runs in a disposable child before the listener is bound.
    confine(True)
