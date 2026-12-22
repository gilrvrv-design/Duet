"""Running code nobody vouched for: the firmware lab's builds and programs
(``firmware_lab``), with bubblewrap (``bwrap``).

A sandboxed command sees the toolchain (``/usr``, read-only), its own ``/proc`` and
``/dev``, a size-limited ``/tmp`` (its home and scratch space), and only the host paths
its ``View`` binds; nothing else of the machine: not the server's database, the
checkout, other jobs' files or the server's processes. It runs

- as a user that is not the server's: a subordinate uid of the server's user
  (``/etc/subuid``, mapped by ``newuidmap``), or ``SANDBOX_UID`` when the server is root;
  only on a machine with neither is it the server's own uid, kept apart by the
  namespaces alone (``describe`` says which);
- in its own user, pid, ipc, uts and network namespaces: no network but its own
  loopback, no process of the server's to see or signal, no new user namespace;
- with an empty environment but ``PATH``, ``HOME``, ``TMPDIR``, ``LANG`` and the
  sanitizers' options;
- within ``Limits``: CPU and wall time, file size, open files, processes, the size of
  ``/tmp``, memory (the address space; for programs built with AddressSanitizer, which
  reserves terabytes of address space, its allocator's and RSS limits instead), and how
  much it may print. Its processes are the first the kernel kills when memory runs out.

When it stops, or is stopped, every process it started is killed with it, those that
left its session included: they are in its pid namespace, which ends with its first
process. ``run_trusted`` runs code that is the checkout's own, unsandboxed, with the same
time and output bounds.
"""

from __future__ import annotations

import contextlib
import contextvars
import functools
import os
import pwd
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

MB = 2**20
SANDBOX_UID = 100_000  # the sandbox's user when the server runs as root
INSIDE_UID = 1000  # what the sandboxed command sees as its own uid
TOOLCHAIN = ["/usr", "/etc/alternatives", "/etc/ld.so.cache"]  # read-only, if present
ROOT_LINKS = ["bin", "lib", "lib32", "lib64", "sbin"]  # /usr-merged: symlinks into /usr
KILL_WAIT_S = 10
AFTER_EXIT_S = 2  # its outputs read this long after it ended, then whatever holds them is killed


@dataclass(frozen=True)
class Limits:
    """What one sandboxed command may use."""

    wall_s: float = 300
    cpu_s: int = 300
    file_bytes: int = 64 * MB  # each file written
    scratch_bytes: int = 128 * MB  # /tmp, all of it (a tmpfs: it is memory)
    open_files: int = 256
    processes: int = 64  # threads included
    address_space_bytes: int | None = 768 * MB  # None: built with AddressSanitizer
    sanitizer_memory_mb: int = 384  # its allocator's and RSS limits, then
    output_bytes: int = 1 * MB  # of standard output, and of standard error


@dataclass(frozen=True)
class View:
    """The host paths a sandboxed command sees, at the paths it sees them by."""

    read: Mapping[str, Path] = field(default_factory=dict)
    write: Mapping[str, Path] = field(default_factory=dict)


class Stopped(Exception):
    """The command was stopped: it took too long or printed too much (the message says
    which); every process it started was killed."""


NO_VIEW = View()  # nothing of the checkout shown
DEFAULT_LIMITS = Limits()


class Unavailable(Exception):
    """This machine cannot sandbox: the message says why."""


@dataclass
class Result:
    status: int
    out: str
    err: str


class Processes:
    """The processes started on behalf of something (a background job, studio.jobs), so
    that they can all be stopped at once: those running are killed, and none starts
    after."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running: set[subprocess.Popen] = set()
        self.stopped = False

    def add(self, process: subprocess.Popen) -> None:
        with self._lock:
            self._running.add(process)
            stopped = self.stopped
        if stopped:
            _kill_tree(process)

    def discard(self, process: subprocess.Popen) -> None:
        with self._lock:
            self._running.discard(process)

    def stop(self) -> None:
        with self._lock:
            self.stopped = True
            running = list(self._running)
        for process in running:
            _kill_tree(process)


# Whose processes this thread starts: None outside a background job.
OWNER: contextvars.ContextVar[Processes | None] = contextvars.ContextVar(
    "duet_processes", default=None
)


def run_sandboxed(
    command: Sequence[str],
    view: View = NO_VIEW,
    limits: Limits = DEFAULT_LIMITS,
    *,
    cwd: str = "/tmp",
    stdin: bytes = b"",
) -> Result:
    """``command`` (paths as the sandbox sees them) run in the sandbox. Raises
    ``Unavailable`` if this machine cannot sandbox, ``Stopped`` if it was stopped."""
    why = unavailable()
    if why:
        raise Unavailable(why)
    return _bounded(_wrapped(command, view, limits, cwd), limits, stdin)


def run_trusted(
    command: Sequence[str], limits: Limits = DEFAULT_LIMITS, *, cwd: Path | None = None, stdin=b""
) -> Result:
    """The checkout's own code, unsandboxed: the same bounds on time and output, a minimal
    environment."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8"}
    return _bounded(list(command), limits, stdin, env=env, cwd=cwd)


@functools.cache
def unavailable() -> str | None:
    """Why this machine cannot sandbox (no bubblewrap, no user namespaces), or None.
    Found by trying, once."""
    if not shutil.which("bwrap"):
        return "bubblewrap (bwrap) is not installed"
    try:
        result = _bounded(
            _wrapped(["true"], View(), Limits(), "/tmp"), Limits(wall_s=30), b""
        )  # fmt: skip
    except (OSError, Stopped) as exc:
        return f"the sandbox did not start: {exc}"
    if result.status != 0:
        return f"the sandbox did not start: {(result.err or result.out).strip()[-500:]}"
    return None


def describe() -> str:
    """Who sandboxed code runs as, in words."""
    mode, uid = _user()
    if mode == "root":
        return f"bubblewrap, as uid {uid} (the site runs as root)"
    if mode == "subuid":
        return f"bubblewrap, as uid {uid} (a subordinate uid of the site's {os.getuid()})"
    return f"bubblewrap, as the site's own uid {uid} (no subordinate uid in /etc/subuid)"


def _user() -> tuple[str, int]:
    """How the sandbox gets a user that is not the server's: ``root`` (setpriv to
    SANDBOX_UID), ``subuid`` (a subordinate uid, mapped by newuidmap), or ``same``."""
    if os.geteuid() == 0:
        return "root", SANDBOX_UID
    ids = _subordinate("/etc/subuid"), _subordinate("/etc/subgid")
    if all(ids) and shutil.which("newuidmap") and shutil.which("newgidmap"):
        return "subuid", ids[0]
    return "same", os.getuid()


def _subordinate(path: str) -> int | None:
    """The first id of the server's user's subordinate range, if it has one."""
    uid = os.getuid()
    try:
        names = {str(uid), pwd.getpwuid(uid).pw_name}
        lines = Path(path).read_text().splitlines()
    except (OSError, KeyError):
        return None
    for line in lines:
        parts = line.strip().split(":")
        if len(parts) == 3 and parts[0] in names and parts[1].isdigit() and int(parts[2]) > 0:
            return int(parts[1])
    return None


def _as_sandbox_user() -> list[str]:
    mode, uid = _user()
    drop = ["setpriv", "--clear-groups", "--no-new-privs"]
    if mode == "root":
        return [*drop, f"--reuid={uid}", f"--regid={uid}", "--"]
    if mode == "subuid":
        gid = _subordinate("/etc/subgid")
        # A user namespace where the server is root (0) and its subordinate id is 1;
        # setpriv then becomes 1: the subordinate id, as the kernel sees it.
        return [
            "unshare", "--user", "--map-user=0", "--map-group=0",
            f"--map-users={uid},1,1", f"--map-groups={gid},1,1", "--",
            *drop, "--reuid=1", "--regid=1", "--",
        ]  # fmt: skip
    return []


def _wrapped(command: Sequence[str], view: View, limits: Limits, cwd: str) -> list[str]:
    """``command`` as the sandbox runs it: reaped, as the sandbox's user, in bubblewrap
    seeing ``view`` from ``cwd``, within ``limits``."""
    bwrap = _bubblewrap(view, limits, cwd)
    return [*REAPER, *_as_sandbox_user(), *bwrap, *_limited(limits), "--", *command]


def _bubblewrap(view: View, limits: Limits, cwd: str) -> list[str]:
    """bubblewrap's command line: its own namespaces and user, an environment of its own,
    and only what ``_filesystem`` shows, read-only but /tmp and ``view.write``."""
    bwrap = [
        "bwrap",
        "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-net", "--unshare-uts",
        "--unshare-cgroup-try", "--disable-userns", "--uid", str(INSIDE_UID),
        "--gid", str(INSIDE_UID), "--hostname", "lab", "--cap-drop", "ALL",
        "--die-with-parent", "--new-session", "--clearenv",
    ]  # fmt: skip
    for name, value in _environment(limits).items():
        bwrap += ["--setenv", name, value]
    bwrap += _filesystem(view, limits)
    # bubblewrap's own / and /dev are tmpfs as large as half the memory: read-only, so
    # that /tmp, of its size, is the only place to write to (and view.write's).
    return [*bwrap, "--remount-ro", "/dev", "--remount-ro", "/", "--chdir", cwd, "--"]


def _environment(limits: Limits) -> dict[str, str]:
    """The sandboxed command's whole environment: a path, a home and the sanitizers'
    limits."""
    return {
        "PATH": "/usr/bin:/bin",
        "HOME": "/tmp",
        "TMPDIR": "/tmp",
        "LANG": "C.UTF-8",
        "ASAN_OPTIONS": ":".join(
            [
                f"malloc_limit_mb={limits.sanitizer_memory_mb}",
                f"max_allocation_size_mb={limits.sanitizer_memory_mb}",
                f"hard_rss_limit_mb={limits.sanitizer_memory_mb}",
                "detect_leaks=0",  # LeakSanitizer stops the world with ptrace
            ]
        ),
    }


def _filesystem(view: View, limits: Limits) -> list[str]:
    """What the sandbox sees, as bubblewrap's binds: the toolchain, its own /proc and
    /dev, a /tmp of ``limits.scratch_bytes``, and ``view``."""
    binds = []
    for path in TOOLCHAIN:
        binds += ["--ro-bind-try", path, path]
    binds += _root_links()
    binds += ["--proc", "/proc", "--dev", "/dev"]
    binds += ["--size", str(limits.scratch_bytes), "--tmpfs", "/tmp"]
    for inside, host in view.read.items():
        binds += ["--ro-bind", str(host), inside]
    for inside, host in view.write.items():
        binds += ["--bind", str(host), inside]
    return binds


def _root_links() -> list[str]:
    """The machine's /bin, /lib and the like as the sandbox sees them: the same link into
    /usr where the machine's is one (/usr-merged), else the directory, read-only."""
    binds = []
    for name in ROOT_LINKS:
        host = Path("/") / name
        if host.is_symlink():
            binds += ["--symlink", os.readlink(host), f"/{name}"]
        elif host.is_dir():
            binds += ["--ro-bind", str(host), f"/{name}"]
    return binds


def _limited(limits: Limits) -> list[str]:
    """What bounds the command inside the sandbox: the first to be killed when memory
    runs out, and ``limits``' resource limits."""
    limited = [
        "choom", "-n", "1000", "--",  # first to go when memory runs out
        "prlimit", f"--cpu={limits.cpu_s}", f"--fsize={limits.file_bytes}",
        f"--nofile={limits.open_files}", f"--nproc={limits.processes}", "--core=0",
        "--memlock=0",
    ]  # fmt: skip
    if limits.address_space_bytes:
        limited.append(f"--as={limits.address_space_bytes}")
    return limited


# Runs its arguments, and reaps whatever they leave behind (reaper.py).
REAPER = [sys.executable, "-I", str(Path(__file__).with_name("reaper.py"))]


def _bounded(
    argv: list[str],
    limits: Limits,
    stdin: bytes,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> Result:
    """Run ``argv`` in its own session, reading at most ``limits.output_bytes`` of each
    of its outputs, for at most ``limits.wall_s``; then, or once it ends, its process
    group is killed. Never blocks longer."""
    owner = OWNER.get()
    if owner is not None and owner.stopped:
        raise Stopped("stopped: its job was stopped")
    deadline = time.monotonic() + limits.wall_s
    with tempfile.TemporaryFile() as feed:  # a file, not a pipe: nothing to block on
        feed.write(stdin)
        feed.seek(0)
        process = subprocess.Popen(
            argv,
            stdin=feed,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(env) if env is not None else {"PATH": "/usr/bin:/bin"},
            cwd=cwd,
            start_new_session=True,
        )
    if owner is not None:
        owner.add(process)
    try:
        out, err, stopped = _read(process, deadline, limits.output_bytes)
        if stopped is None:
            try:
                process.wait(timeout=max(deadline - time.monotonic(), 0.01))
            except subprocess.TimeoutExpired:
                stopped = "time"
    finally:
        _kill_tree(process)
        if owner is not None:
            owner.discard(process)
    if owner is not None and owner.stopped:
        raise Stopped("stopped: its job was stopped")
    if stopped == "time":
        raise Stopped(f"stopped: it took longer than {limits.wall_s:g} s")
    if stopped == "output":
        raise Stopped(f"stopped: it printed more than {limits.output_bytes // 1024} KB")
    return Result(process.returncode, _text(out), _text(err))


def _read(
    process: subprocess.Popen, deadline: float, most: int
) -> tuple[bytearray, bytearray, str | None]:
    outputs = {process.stdout: bytearray(), process.stderr: bytearray()}
    with selectors.DefaultSelector() as ready:
        for pipe in outputs:
            os.set_blocking(pipe.fileno(), False)
            ready.register(pipe, selectors.EVENT_READ)
        while ready.get_map():
            if process.poll() is not None:  # what is left holding its outputs: a process
                deadline = min(deadline, time.monotonic() + AFTER_EXIT_S)  # it left behind
            left = deadline - time.monotonic()
            if left <= 0:
                return *outputs.values(), None if process.poll() is not None else "time"
            for key, _ in ready.select(min(left, 0.2)):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    ready.unregister(key.fileobj)
                    continue
                kept = outputs[key.fileobj]
                kept += chunk
                if len(kept) > most:
                    del kept[most:]
                    return *outputs.values(), "output"
    return *outputs.values(), None


def _kill_tree(process: subprocess.Popen) -> None:
    """Kill ``process`` and its process group (the sandbox's launchers, whose death ends
    the sandbox's pid namespace and everything in it). A reaper (REAPER) is spared until
    it has reaped the rest, so that nothing is left for the machine's first process."""
    if process.poll() is None and list(process.args[: len(REAPER)]) == REAPER:
        for pid in _group(process.pid):
            if pid != process.pid:
                with contextlib.suppress(OSError):
                    os.kill(pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(timeout=KILL_WAIT_S)  # it ends once all are reaped
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)  # whatever is left, the reaper too
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=KILL_WAIT_S)
    for pipe in (process.stdout, process.stderr):
        if pipe and not pipe.closed:
            pipe.close()


def _group(pgid: int) -> list[int]:
    """The processes of process group ``pgid``."""
    members = []
    for name in os.listdir("/proc"):
        try:
            fields = Path(f"/proc/{name}/stat").read_text().rsplit(")", 1)[1].split()
            if int(fields[2]) == pgid:  # state, ppid, pgrp
                members.append(int(name))
        except (OSError, ValueError, IndexError):
            continue
    return members


def _text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")
