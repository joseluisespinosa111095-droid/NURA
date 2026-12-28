"""Report gaps between automatic health runs, independently of the HTTP result."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.request import Request, urlopen

MAX_GAP = timedelta(minutes=90)


def last_start(runs, current_id):
    starts = []
    for run in runs:
        if run["event"] != "schedule" or run["id"] == current_id:
            continue
        # A rerun of a past check must not reset the automatic clock.
        if run["status"] != "completed" or run["conclusion"] not in ("success", "failure"):
            continue
        stamp = run["created_at"] if run["run_attempt"] > 1 else run["run_started_at"]
        starts.append(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    return max(starts, default=None)


def check(runs, current_id, now):
    previous = last_start(runs, current_id)
    if previous is None or previous > now:
        print("::error::No valid previous scheduled health run found. Check Actions history.")
        return 1
    gap = now - previous
    print(f"Previous automatic run {previous.isoformat()}, gap {gap.total_seconds()/60:.1f} min.")
    if gap >= MAX_GAP:
        print("::error::Health schedule gap of at least 90 minutes. Check Actions scheduling.")
        return 1
    return 0


def main():
    try:
        repo = os.environ["GITHUB_REPOSITORY"]
        request = Request(
            f"https://api.github.com/repos/{repo}/actions/workflows/health.yml/runs?event=schedule&per_page=20",
            headers={"Authorization": "Bearer " + os.environ["GH_TOKEN"],
                     "Accept": "application/vnd.github+json"},
        )
        with urlopen(request, timeout=10) as response:
            runs = json.load(response)["workflow_runs"]
        return check(runs, int(os.environ["GITHUB_RUN_ID"]), datetime.now(timezone.utc))
    except (OSError, HTTPException, KeyError, TypeError, ValueError, AttributeError):
        print("::error::Unable to verify the health schedule. Check Actions API access.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
