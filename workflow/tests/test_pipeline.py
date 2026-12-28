import json
import tempfile
import time
import unittest
from pathlib import Path

from bodycam_workflow.cli import classify_research, run_isolated_batch
from bodycam_workflow.constants import STATUS_EMAIL_READY, STATUS_PORTAL_REQUIRED


class PipelineTests(unittest.TestCase):
    def test_local_configuration_enables_pipelining_and_registration(self):
        config = json.loads(Path("config/requester.json").read_text(encoding="utf-8"))
        self.assertEqual(config["batch_mode"], "pipelined")
        self.assertGreaterEqual(config["research_concurrency"], 2)
        self.assertTrue(config["portal_account_creation_preapproved"])
        self.assertNotIn("login", config["portal_stop_exceptions"])

    def test_verified_records_email_routes_without_portal(self):
        status, _ = classify_research(
            {
                "status": "READY",
                "confidence_level": "High",
                "official_source_links": ["https://agency.gov/records"],
                "police_department_records_email": "records@agency.gov",
                "public_records_portal_url": "https://agency.gov/portal",
            },
            contacts_verified=True,
        )
        self.assertEqual(status, STATUS_EMAIL_READY)

    def test_verified_portal_routes_when_records_email_missing(self):
        status, _ = classify_research(
            {
                "status": "READY",
                "confidence_level": "High",
                "official_source_links": ["https://agency.gov/records"],
                "public_records_portal_url": "https://agency.gov/portal",
            },
            contacts_verified=True,
        )
        self.assertEqual(status, STATUS_PORTAL_REQUIRED)

    def test_twenty_links_are_isolated_retried_and_checkpointed(self):
        items = [
            (n, f"https://youtu.be/video{n:05d}", f"video{n:05d}", f"https://www.youtube.com/watch?v=video{n:05d}")
            for n in range(1, 21)
        ]
        calls = {item[2]: 0 for item in items}

        def processor(item):
            video_id = item[2]
            calls[video_id] += 1
            if video_id == "video00003":
                raise RuntimeError("reCAPTCHA required")
            if video_id == "video00007" and calls[video_id] < 3:
                raise TimeoutError("browser page load timed out")
            if video_id == "video00011":
                raise RuntimeError("Gemini transport error")
            return "EMAIL_SENT"

        with tempfile.TemporaryDirectory() as directory:
            checkpoint = Path(directory) / "report.json"
            results = run_isolated_batch(items, processor, attempts=3, checkpoint_path=checkpoint)
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))

        self.assertEqual(len(results), 20)
        self.assertEqual(sum(r.status == "EMAIL_SENT" for r in results), 18)
        self.assertEqual(sum(r.error_type == "CAPTCHA" for r in results), 1)
        self.assertEqual(sum(r.status == "FAILED" for r in results), 1)
        self.assertEqual(calls["video00003"], 1)
        self.assertEqual(calls["video00007"], 3)
        self.assertEqual(calls["video00011"], 3)
        self.assertEqual(len(saved["results"]), 20)

    def test_watchdog_captures_exact_step_and_continues(self):
        items = [
            (1, "https://youtu.be/stalled0001", "stalled0001", "https://www.youtube.com/watch?v=stalled0001"),
            (2, "https://youtu.be/working0002", "working0002", "https://www.youtube.com/watch?v=working0002"),
        ]

        def processor(item, progress):
            if item[2] == "stalled0001":
                progress.update("gemini_wait", "waiting for Gemini response")
                time.sleep(0.15)
            progress.update("email_submit", "sending verified request")
            return "EMAIL_SENT"

        with tempfile.TemporaryDirectory() as directory:
            watchdog = Path(directory) / "watchdog.jsonl"
            results = run_isolated_batch(
                items,
                processor,
                attempts=3,
                watchdog_seconds=0.05,
                watchdog_path=watchdog,
            )
            events = [json.loads(line) for line in watchdog.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(results[0].status, "FAILED")
        self.assertEqual(results[0].error_type, "WORKFLOW_STALL")
        self.assertEqual(results[1].status, "EMAIL_SENT")
        self.assertEqual(events[0]["step"], "gemini_wait")
        self.assertIn("waiting for Gemini response", events[0]["detail"])


if __name__ == "__main__":
    unittest.main()
