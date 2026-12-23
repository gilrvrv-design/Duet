"""The check after a deploy: the site runs the commit just deployed, its rig answers, and
one system-check scenario plays through on it, its server not restarted meanwhile.
Standard library only, so a deploy job runs it without installing the Hub.

    python tools/smoke.py https://duet-p8mykg-staging.fly.dev <commit>
"""

from __future__ import annotations

import http.client
import json
import sys
import time
import urllib.request
from collections.abc import Callable

SCENARIO = "listen"  # the rig plays both parts; nobody is listened to
WAIT_S = 120  # the new machine starts after the deploy; the check plays a short song
AGAIN_S = 3
# A request that got no whole answer: refused, timed out, cut (urllib's errors are
# OSErrors; a reply cut while it is read is http.client's).
DROPPED = (OSError, http.client.HTTPException)


def ask(url: str, body: dict | None = None) -> dict:
    """The JSON a site answers at ``url`` (POSTed ``body`` when given)."""
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data, {"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.load(reply)


def deployed(site: str, commit: str) -> str:
    """What is wrong with what runs at ``site``, or "" once it runs ``commit`` and its rig
    answers: asked again for ``WAIT_S``, while the new machine starts (it does not answer
    yet, or the old one still does)."""
    deadline = time.monotonic() + WAIT_S
    while True:
        try:
            problem = running_wrong(ask(f"{site}/v1/deployed"), commit)
        except DROPPED as e:  # not answering yet
            problem = f"does not answer: {e}"
        if not problem or time.monotonic() > deadline:
            return problem
        time.sleep(AGAIN_S)


def running_wrong(running: dict, commit: str) -> str:
    """What is wrong with what a site says runs (``GET /v1/deployed``), or "" if it is
    ``commit`` with a rig that answers."""
    if running["commit"] != commit:
        return f"runs {running['commit']}, not {commit}"
    if not running["rig"]["answers"]:
        return f"its rig does not answer: {running['rig']['detail']}"
    return ""


def checked(site: str) -> str:
    """What failed in one system-check scenario played on ``site``'s rig, or "" if it
    passed; or that the site's server restarted meanwhile, whatever the check found. A
    request whose connection drops (the site just switched machines) is sent again: the
    start until it is answered, then the same job's state."""
    deadline = time.monotonic() + WAIT_S
    try:
        before = started(site, deadline)
        job = again(lambda: ask(f"{site}/v1/system-checks", {"scenarios": [SCENARIO]}), deadline)
        follow = site + job["links"]["self"]
        while job["state"] not in ("succeeded", "failed", "cancelled"):
            if time.monotonic() > deadline:
                return f"the check did not end in {WAIT_S} s"
            time.sleep(2)
            job = again(lambda: ask(follow), deadline)
        after = started(site, deadline)
    except DROPPED as e:
        return f"does not answer: {e}"
    # A restart stops the rig under the check, and the job, kept on the site's volume, is
    # then answered by the next server: its failure would read as the rig's.
    if after != before:
        return (
            f"the site restarted during the check (its server started at {before}, then "
            f"at {after}): another deploy replaced it, or it stopped and was started again"
        )
    if job["state"] != "succeeded":
        return f"the check {job['state']}: {job.get('error')}"
    run = job["result"]
    if run["passed"] == run["scenarios"]:
        return ""
    return f"{run['passed']} of {run['scenarios']} passed: " + "; ".join(
        map(failure, run["results"])
    )


def started(site: str, deadline: float) -> str:
    """When the server at ``site`` started (``GET /v1/deployed``)."""
    return again(lambda: ask(f"{site}/v1/deployed"), deadline)["started"]


def failure(result: dict) -> str:
    """A scenario that did not pass, in words: its verdict and the checks it failed."""
    failed = [f"{c['what']} ({c['detail']})" for c in result["checks"] if not c["ok"]]
    return f"{result['verdict']}: {', '.join(failed) or result['detail']}"


def again(request: Callable[[], dict], deadline: float) -> dict:
    """What ``request`` answers, sent again while its connection drops, until ``deadline``
    (monotonic): then the drop is raised."""
    while True:
        try:
            return request()
        except DROPPED:
            if time.monotonic() > deadline:
                raise
        time.sleep(AGAIN_S)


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
