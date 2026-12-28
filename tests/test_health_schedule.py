import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import check_health_schedule as schedule

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def run_record(minutes, **changes):
    stamp = (NOW - timedelta(minutes=minutes)).isoformat()
    return dict(dict(event="schedule", id=4, status="completed", conclusion="success",
                     run_attempt=1, run_started_at=stamp, created_at=stamp), **changes)


class ScheduleTest(unittest.TestCase):
    def test_gap_boundary_and_recovery(self):
        for minutes, result in [(30, 0), (89.99, 0), (90, 1), (180, 1)]:
            with self.subTest(minutes=minutes):
                self.assertEqual(schedule.check([run_record(minutes)], 7, NOW), result)
        # A completed run counts even if the service was down or its cadence check failed.
        self.assertEqual(schedule.check([run_record(30, conclusion="failure"), run_record(180)], 7, NOW), 0)

    def test_recent_manual_self_cancelled_pending_and_rerun_do_not_hide_gap(self):
        recent = [run_record(1, event="workflow_dispatch"), run_record(1, id=7),
                  run_record(1, status="queued"), run_record(1, conclusion="cancelled"),
                  run_record(200, run_attempt=2, run_started_at=NOW.isoformat())]
        self.assertEqual(schedule.check(recent, 7, NOW), 1)

    def test_missing_or_future_history_is_not_healthy(self):
        for runs in ([], [run_record(-1)]):
            self.assertEqual(schedule.check(runs, 7, NOW), 1)

    @patch.dict("os.environ", GITHUB_REPOSITORY="org/repo", GITHUB_RUN_ID="7", GH_TOKEN="synthetic")
    def test_api_error_does_not_print_credentials_or_response(self):
        for error in (TimeoutError("synthetic"), io.BytesIO(b"synthetic"), io.BytesIO(json.dumps({}).encode())):
            output = io.StringIO()
            with patch.object(schedule, "urlopen", side_effect=[error]), redirect_stdout(output):
                self.assertEqual(schedule.main(), 1)
            self.assertNotIn("synthetic", output.getvalue())
