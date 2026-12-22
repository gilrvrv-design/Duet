"""The check after a deploy: the site runs the commit just deployed, its rig answers, and
one system-check scenario plays through on it. Standard library only, so a deploy job
runs it without installing the Hub.

    python tools/smoke.py https://duet-p8mykg-staging.fly.dev <commit>
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request

SCENARIO = "listen"  # the rig plays both parts; nobody is listened to
WAIT_S = 120  # the machine starts on the first visit and the check plays a short song


def ask(url: str, body: dict | None = None) -> dict:
    """The JSON a site answers at ``url`` (POSTed ``body`` when given)."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.load(reply)


def deployed(site: str, commit: str) -> str:
    """What is wrong with what runs at ``site`` (``GET /v1/deployed``), or "" if it runs
    ``commit`` and its rig answers."""
    running = ask(f"{site}/v1/deployed")
    if running["commit"] != commit:
        return f"runs {running['commit']}, not {commit}"
    if not running["rig"]["answers"]:
        return f"its rig does not answer: {running['rig']['detail']}"
    return ""


def checked(site: str) -> str:
    """What failed in one system-check scenario played on ``site``'s rig, or "" if it passed."""
    job = ask(f"{site}/v1/system-checks", {"scenarios": [SCENARIO]})
    follow = site + job["links"]["self"]
    deadline = time.monotonic() + WAIT_S
    while job["state"] not in ("succeeded", "failed", "cancelled"):
        if time.monotonic() > deadline:
            return f"the check did not end in {WAIT_S} s"
        time.sleep(2)
        job = ask(follow)
    if job["state"] != "succeeded":
        return f"the check {job['state']}: {job.get('error')}"
    run = job["result"]
    return "" if run["failed"] == 0 else f"{run['failed']} of {run['scenarios']} failed"


def main(site: str, commit: str) -> int:
    """0 if the site runs ``commit`` and passes the check; else 1, with what failed."""
    problem = deployed(site, commit)
    print(f"deployed: {problem or 'ok'}")
    if not problem:
        problem = checked(site)
        print(f"check: {problem or 'ok'}")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1].rstrip("/"), sys.argv[2]))
