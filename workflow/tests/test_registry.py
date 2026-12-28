import tempfile
import unittest
from pathlib import Path

from bodycam_workflow.registry import (
    database,
    record_event,
    search_cases,
    upsert_case,
)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = Path(self.tempdir.name) / "registry.sqlite3"

    def tearDown(self):
        self.tempdir.cleanup()

    def test_searches_by_incident_description(self):
        with database(self.database) as connection:
            upsert_case(
                connection,
                {
                    "youtube_video_id": "xKG4uQ3lz9E",
                    "video_title": "When a Predator Is Killed by His Own Daughter",
                    "people": "Summer Coughran",
                    "victim": "Kirk Cochran",
                    "agency": "Albuquerque Police Department",
                    "incident_summary": "A daughter reported shooting her father.",
                    "status": "PORTAL_SUBMITTED",
                },
            )
        results = search_cases("daughter shot father", path=self.database)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["youtube_video_id"], "xKG4uQ3lz9E")

    def test_searches_by_youtube_url(self):
        with database(self.database) as connection:
            upsert_case(
                connection,
                {
                    "youtube_video_id": "dQw4w9WgXcQ",
                    "video_title": "Example",
                },
            )
        results = search_cases(
            "https://youtu.be/dQw4w9WgXcQ?si=test", path=self.database
        )
        self.assertEqual(results[0]["case_key"], "BC-dQw4w9WgXcQ")

    def test_records_status_history(self):
        with database(self.database) as connection:
            upsert_case(
                connection,
                {
                    "youtube_video_id": "dQw4w9WgXcQ",
                    "video_title": "Example",
                },
            )
        result = record_event(
            "dQw4w9WgXcQ",
            "response",
            "Records arrived.",
            status="RECORDS_RECEIVED",
            path=self.database,
        )
        self.assertEqual(result["status"], "RECORDS_RECEIVED")
        self.assertEqual(result["activities"][0]["summary"], "Records arrived.")


if __name__ == "__main__":
    unittest.main()
