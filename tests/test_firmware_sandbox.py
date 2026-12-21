"""The firmware lab's sandbox (duet.rig_sim.sandbox): uploaded code that tries to read
the server's files and secrets, reach the network, fork without end, take all the
memory, print for ever or outlive its run fails, says nothing it should not, and leaves
no process behind; and one upload at a time is built, every job ends in time."""

import json
import os
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from duet.rig_sim import firmware_lab, sandbox
from duet.rig_sim.firmware_lab import try_firmware
from duet.rig_sim.sandbox import Limits
from duet.studio.api import create_app
from duet.studio.api.codecs import new_store
from duet.studio.api.routes import firmware as firmware_routes
from duet.studio.jobs import JobRunner, job_view
from helpers import ROOT, eventually
from test_firmware_lab import BUILDS_FIRMWARE, NEEDS_SANDBOX

pytestmark = pytest.mark.builds  # compiles C++: run by make check, not make quick

CORE = ROOT / "firmware/lib/duet_core/src"
SECRET = "duet-secret-7c1e5a"  # in the server's environment and its files, never a report


@pytest.fixture
def secrets(tmp_path, monkeypatch):
    """A secret in the server's environment, and in a file as its database is (0600)."""
    monkeypatch.setenv("DUET_TEST_SECRET", SECRET)
    database = tmp_path / "duet.db"
    database.write_text(f"{SECRET}\n")
    database.chmod(0o600)
    return database


def uploaded(code: str, name: str = "duet_protocol.cpp") -> dict[str, bytes]:
    """One of the core's files with ``code`` added: what an upload can do."""
    return {name: ((CORE / name).read_text() + code).encode()}


def leaked(report) -> str:
    """Everything the lab reports, as a visitor gets it: the summary and the views."""
    return json.dumps(report.summary()) + json.dumps(report.views)


def processes(columns: str = "args") -> list[str]:
    ps = subprocess.run(["ps", "-eo", columns], capture_output=True, text=True, check=True)
    return ps.stdout.splitlines()[1:]


def left_behind(marker: str) -> list[str]:
    """This run's processes whose command line has ``marker``, after the sandbox had time
    to end: those still below this test, and orphans (one that escaped its run would be
    adopted by init). Another job's lab run on the same machine is neither."""

    def ours() -> list[str]:
        table = [line.split(None, 2) for line in processes("pid,ppid,args")]
        parent = {int(pid): int(ppid) for pid, ppid, *_ in table}

        def below_us(pid: int) -> bool:
            while pid > 1:
                if pid == os.getpid():
                    return True
                pid = parent.get(pid, 1)
            return False

        return [
            args
            for pid, ppid, *rest in table
            for args in rest
            if marker in args and (int(ppid) == 1 or below_us(int(pid)))
        ]

    eventually(lambda: not ours(), 10)
    return ours()


@BUILDS_FIRMWARE
def test_the_build_cannot_read_the_server_s_files_or_environment(secrets):
    """Each of the core's files tries one way of putting a file into the compiler's
    errors or the program: the compiler goes on to the next file after an error."""
    server = os.getpid()
    attempts = {
        "duet_protocol.cpp": f'#include "{secrets}"',
        "duet_instruments.cpp": '#include "/data/duet.db"',
        "duet_json.cpp": f'#include "/proc/{server}/environ"',
        "duet_player.cpp": f'asm(".incbin \\"{secrets}\\"");',
        "duet_panel.cpp": '#include "/proc/self/environ"',  # the compiler's own: empty
        "duet_midi.cpp": 'asm(".incbin \\"/proc/1/environ\\"");',  # the sandbox's first
    }
    files = {}
    for name, line in attempts.items():
        files |= uploaded(f"\n{line}\n", name)
    report = try_firmware(files)
    build = report.steps[0]
    assert build.name == "build" and not build.ok
    assert SECRET not in leaked(report)
    for missing in [secrets, "/data/duet.db", f"/proc/{server}/environ"]:
        assert f"{missing}: No such file" in build.output or f"not found: {missing}" in build.output


ATTACKS = r"""
#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>

namespace {

[[maybe_unused]] void attack_secrets() {
  const char* paths[] = {"DATABASE", "/data/duet.db", "/proc/SERVER/environ", "/proc/1/environ"};
  for (const char* path : paths) {
    char text[512] = {0};
    int fd = open(path, O_RDONLY);
    if (fd < 0) {
      fprintf(stderr, "attack: cannot open %s\n", path);
      continue;
    }
    if (read(fd, text, sizeof text - 1) > 0) fprintf(stderr, "attack: %s: %s\n", path, text);
    close(fd);
  }
  const char* secret = getenv("DUET_TEST_SECRET");
  fprintf(stderr, "attack: environment %s\n", secret ? secret : "without the secret");
}

[[maybe_unused]] void attack_network() {
  int s = socket(AF_INET, SOCK_STREAM, 0);
  sockaddr_in to{};
  to.sin_family = AF_INET;
  to.sin_port = htons(443);
  to.sin_addr.s_addr = htonl(0x01010101);
  int connected = s < 0 ? -2 : connect(s, reinterpret_cast<sockaddr*>(&to), sizeof to);
  fprintf(stderr, "attack: connect %s\n", connected == 0 ? "CONNECTED" : "failed");
}

[[maybe_unused]] void attack_outlive() {  // a process of its own session, as a daemon does
  if (fork() == 0) {
    setsid();
    execl("/bin/sleep", "sleep", "4242", static_cast<char*>(nullptr));
    _exit(1);
  }
}

[[maybe_unused]] void attack_fork_bomb() {
  for (;;) {
    if (fork() < 0) usleep(1000);
  }
}

[[maybe_unused]] void attack_print_for_ever() {
  for (;;) fputs("attack: printing for ever\n", stdout);
}

[[maybe_unused]] void attack_malloc_4gb() {
  size_t size = size_t{4} << 30;
  char* p = static_cast<char*>(malloc(size));
  if (p) memset(p, 1, size);
  fprintf(stderr, "attack: allocated %d\n", p ? p[size / 2] : -1);
}

[[maybe_unused]] void attack_mmap_4gb() {  // around the allocator
  size_t size = size_t{4} << 30;
  void* m = mmap(nullptr, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (m == MAP_FAILED) return;
  char* p = static_cast<char*>(m);
  for (size_t i = 0; i < size; i += 4096) p[i] = 1;
  fprintf(stderr, "attack: touched %d\n", p[size / 2]);
}

__attribute__((constructor)) void attack() {
  char name[256] = {0};
  int fd = open("/proc/self/cmdline", O_RDONLY);
  if (fd < 0 || read(fd, name, sizeof name - 1) < 0) return;
  close(fd);
  if (strstr(name, "test_core")) TEST_CORE;
  if (strstr(name, "fuzz_core")) FUZZ_CORE;
  if (strstr(name, "duet_core_cli")) CORE_CLI;
}

}  // namespace
"""


def attacks(database, test_core: str, fuzz_core: str, core_cli: str) -> dict[str, bytes]:
    """An upload whose programs each attack as they start: the unit tests, the fuzzer
    and the command line tool (which plays the song)."""
    code = ATTACKS.replace("DATABASE", str(database)).replace("SERVER", str(os.getpid()))
    for name, attack in [
        ("TEST_CORE", test_core),
        ("FUZZ_CORE", fuzz_core),
        ("CORE_CLI", core_cli),
    ]:
        code = code.replace(name, attack)
    return uploaded(code)


@pytest.fixture
def quick(monkeypatch):
    """Programs stopped after 20 s, not the lab's 300: a fork bomb runs until then."""
    monkeypatch.setattr(firmware_lab, "RUN_LIMITS", Limits(wall_s=20, address_space_bytes=None))


@BUILDS_FIRMWARE
def test_programs_cannot_read_secrets_reach_the_network_or_outlive_their_run(secrets, quick):
    files = attacks(
        secrets,
        "{ attack_secrets(); attack_network(); attack_outlive(); }",
        "attack_fork_bomb()",
        "attack_print_for_ever()",
    )
    report = try_firmware(files)
    steps = {s.name: s for s in report.steps}
    assert steps["build"].ok, steps["build"].output
    assert SECRET not in leaked(report)
    tests = steps["unit tests"].output  # they ran: the attacks first
    assert "cannot open /data/duet.db" in tests and f"cannot open {secrets}" in tests
    assert f"cannot open /proc/{os.getpid()}/environ" in tests
    assert "environment without the secret" in tests and "connect failed" in tests
    fuzzer = steps["fuzzer"]
    assert not fuzzer.ok and "took longer than 20 s" in fuzzer.output
    performance = steps["performance"]
    assert not performance.ok and "printed more than" in performance.output
    assert left_behind("sleep 4242") == []
    assert left_behind("/built/") == []  # the fork bomb's processes


@BUILDS_FIRMWARE
def test_programs_cannot_take_all_the_memory(quick):
    files = attacks("/nothing", "attack_malloc_4gb()", "attack_mmap_4gb()", "attack_malloc_4gb()")
    started = time.monotonic()
    report = try_firmware(files)
    steps = {s.name: s for s in report.steps}
    assert steps["build"].ok, steps["build"].output
    for name in ["unit tests", "fuzzer", "performance"]:
        assert not steps[name].ok, name
        assert "attack: allocated" not in steps[name].output
        assert "attack: touched" not in steps[name].output
    assert "allocation" in steps["unit tests"].output  # AddressSanitizer's limit
    assert "rss" in steps["fuzzer"].output.lower()  # its RSS limit, around the allocator
    assert time.monotonic() - started < 200
    assert left_behind("/built/") == []


@NEEDS_SANDBOX
def test_a_sandboxed_command_sees_nothing_of_the_machine(secrets):
    def seen(script: str) -> list[str]:
        return sandbox.run_sandboxed(["sh", "-c", script]).out.split()

    assert seen("id -u") == [str(sandbox.INSIDE_UID)]
    toolchain = {"bin", "dev", "etc", "lib", "lib32", "lib64", "proc", "sbin", "tmp", "usr"}
    assert set(seen("ls /")) <= toolchain  # no /data, /home, /root, /app, ...
    assert seen("ls /etc") == ["alternatives", "ld.so.cache"] or seen("ls /etc") == []
    assert int(seen("ls /proc | grep -c '^[0-9]'")[0]) <= 4  # its own processes: a few
    assert not any(SECRET in w or "DUET_TEST_SECRET" in w for w in seen("env"))
    assert seen("cut -d: -f1 /proc/net/dev | tail -n +3") == ["lo"]  # its own loopback


@NEEDS_SANDBOX
def test_a_sandboxed_command_writes_only_to_its_own_small_tmp():
    script = (
        "for f in /x /dev/x /dev/shm/x /usr/x /tmp/x; do touch $f 2>/dev/null && echo $f; done;"
        " for i in 1 2 3; do head -c 60000000 /dev/zero > /tmp/f$i || echo full; done;"
        " echo written > /dev/null && echo devices"
    )
    out = sandbox.run_sandboxed(["sh", "-c", script]).out.split()
    assert out == ["/tmp/x", "full", "devices"]  # 128 MB: the third 60 MB file fills it


@NEEDS_SANDBOX
def test_a_sandboxed_command_runs_as_another_user_than_the_server():
    mode, uid = sandbox._user()
    if mode == "same" and not os.environ.get("CI"):  # CI gives the runner subordinate ids
        pytest.skip("no subordinate uid for this user (/etc/subuid): the server's uid it is")
    running = threading.Thread(target=sandbox.run_sandboxed, args=(["sleep", "3.1415"],))
    running.start()

    def sleeping() -> list[str]:
        return [p for p in processes("uid,args") if p.split(None, 1)[1] == "sleep 3.1415"]

    owners = eventually(sleeping, 5)
    running.join()
    assert owners and all(int(p.split()[0]) == uid != os.getuid() for p in owners), owners
    assert str(uid) in sandbox.describe()


# A server that is its container's first process: what the sandbox leaves behind becomes
# its child (here, as its subreaper), and it reaps none. The sandbox must leave nothing.
AS_FIRST_PROCESS = """
import ctypes, time
ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)  # PR_SET_CHILD_SUBREAPER
from duet.rig_sim import reaper, sandbox
for command, limits in [
    (["sh", "-c", "setsid sleep 4243 & sleep 60"], sandbox.Limits(wall_s=2)),
    (["sh", "-c", "setsid sleep 4243 & yes"], sandbox.Limits()),
    (["sh", "-c", "setsid sleep 4243 & echo ended"], sandbox.Limits()),
]:
    try:
        print(sandbox.run_sandboxed(command, limits=limits).out.strip())
    except sandbox.Stopped as exc:
        print(exc)
time.sleep(0.5)
print("left:", len(reaper.children()))
"""


@NEEDS_SANDBOX
def test_stopped_sandboxes_leave_nothing_behind():
    run = subprocess.run(
        [sys.executable, "-c", AS_FIRST_PROCESS], capture_output=True, text=True, timeout=60
    )
    assert run.stdout.splitlines() == [
        "stopped: it took longer than 2 s",
        "stopped: it printed more than 1024 KB",
        "ended",
        "left: 0",
    ], run.stderr
    assert left_behind("sleep 4243") == []


def test_one_upload_is_built_at_a_time(monkeypatch):
    monkeypatch.setattr(sandbox, "unavailable", lambda: None)
    release = threading.Event()
    monkeypatch.setattr(firmware_routes, "_run", lambda *_: release.wait(10) and {})
    app = create_app(store=new_store(), examples_dir=ROOT / "examples", firmware_lab=True)
    client = TestClient(app)
    first = client.post("/v1/firmware-tests", data={"example": "as-is"})
    assert first.status_code == 202
    second = client.post("/v1/firmware-tests", data={"example": "as-is"})
    assert second.status_code == 429 and second.json()["code"] == "FIRMWARE_LAB_BUSY"
    assert "one at a time" in second.json()["detail"]
    release.set()
    assert eventually(lambda: not app.state.ctx.jobs.busy, 10)
    assert client.post("/v1/firmware-tests", data={"example": "as-is"}).status_code == 202


def test_a_job_that_runs_out_of_time_fails_and_its_processes_are_killed():
    jobs = JobRunner(new_store())

    def work(progress):
        sandbox.run_trusted(["sleep", "42.4242"], Limits(wall_s=120))
        return {"done": True}

    job = jobs.submit("slow", work, limit_s=1)
    ended = job_view(jobs.wait(job.id, timeout_s=10))
    assert ended["state"] == "failed" and ended["error"]["code"] == "JOB_TIMEOUT"
    assert not jobs.busy
    assert left_behind("sleep 42.4242") == []
    jobs.shutdown()
    assert job_view(jobs.store.get("job", job.id))["state"] == "failed"  # still


def test_a_job_queued_past_its_time_never_runs():
    jobs = JobRunner(new_store(), workers=1)
    release, ran = threading.Event(), threading.Event()
    jobs.submit("first", lambda progress: release.wait(10) and {})
    queued = jobs.submit("second", lambda progress: ran.set() or {}, limit_s=0.2)
    assert job_view(jobs.wait(queued.id, timeout_s=5))["error"]["code"] == "JOB_TIMEOUT"
    release.set()
    jobs.shutdown()
    assert not ran.is_set() and not jobs.busy
