from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse


YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_video_id(url_or_id: str) -> str:
    value = url_or_id.strip()
    if YOUTUBE_ID_RE.match(value):
        return value

    parsed = urlparse(value)
    host = parsed.netloc.lower().removeprefix("www.")

    if host in {"youtube.com", "m.youtube.com", "music.youtube.com"}:
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]
            if YOUTUBE_ID_RE.match(video_id):
                return video_id
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            if YOUTUBE_ID_RE.match(parts[1]):
                return parts[1]

    if host == "youtu.be":
        video_id = parsed.path.strip("/").split("/")[0]
        if YOUTUBE_ID_RE.match(video_id):
            return video_id

    raise ValueError(f"Could not extract a valid YouTube video ID from: {url_or_id}")


def normalize_youtube_url(url_or_id: str) -> str:
    return f"https://www.youtube.com/watch?v={extract_video_id(url_or_id)}"
