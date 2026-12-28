import unittest

from bodycam_workflow.youtube import extract_video_id, normalize_youtube_url


class YoutubeParsingTests(unittest.TestCase):
    def test_extracts_watch_url_video_id(self):
        self.assertEqual(extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=12"), "dQw4w9WgXcQ")

    def test_extracts_short_url_video_id(self):
        self.assertEqual(extract_video_id("https://youtu.be/dQw4w9WgXcQ?si=abc"), "dQw4w9WgXcQ")

    def test_extracts_shorts_url_video_id(self):
        self.assertEqual(extract_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ"), "dQw4w9WgXcQ")

    def test_normalizes_to_canonical_watch_url(self):
        self.assertEqual(
            normalize_youtube_url("https://youtu.be/dQw4w9WgXcQ"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )


if __name__ == "__main__":
    unittest.main()
