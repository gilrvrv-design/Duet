"""python -I reaper.py COMMAND...: run COMMAND, reap every process it leaves behind, and
exit with its status (``sandbox``'s launcher, a script of its own: it imports nothing).

bubblewrap leaves its namespace's first process to whoever reaps orphans: the machine's
first process, which in a container may be the server, which never reaps them. This
script is their reaper instead (PR_SET_CHILD_SUBREAPER). Once COMMAND has ended, what it
left still running gets a moment, then is killed (``unshare``'s helper, say, waits for
ever when ``unshare`` was refused).
"""

import contextlib
import ctypes
import os
import signal
import sys
import time

PR_SET_CHILD_SUBREAPER = 36
GRACE_S = 1.0


def children() -> list[int]:
    """The processes whose parent is this one."""
    mine = []
    for name in os.listdir("/proc"):
        try:
            with open(f"/proc/{name}/stat") as stat:
                if int(stat.read().rsplit(")", 1)[1].split()[1]) == os.getpid():
                    mine.append(int(name))
        except (OSError, ValueError, IndexError):
            continue
    return mine


def main(command: list[str]) -> int:
    ctypes.CDLL(None).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    child = os.fork()
    if child == 0:
        try:
            os.execvp(command[0], command)
        finally:
            os._exit(127)
    status, killed_at = None, None
    while True:
        try:
            pid, waited = os.waitpid(-1, 0 if status is None else os.WNOHANG)
        except ChildProcessError:
            break
        if pid == child:
            status, killed_at = os.waitstatus_to_exitcode(waited), time.monotonic() + GRACE_S
        elif pid == 0:  # COMMAND has ended; others have not
            if time.monotonic() > killed_at:
                for left in children():
                    with contextlib.suppress(OSError):
                        os.kill(left, signal.SIGKILL)
            time.sleep(0.02)
    return status if status >= 0 else 128 - status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
