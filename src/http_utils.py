"""HTTP helpers — user-agent rotation, retry policy, shared async client.

Adapted from poster-downloader's src/http_utils.py.
"""
import random

MAX_RETRIES = 5
RETRY_BACKOFF = [1, 2, 4, 8, 16]  # seconds — capped at last value for further attempts

BASE_URL = "https://theposterdb.com"

_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]


def page_headers() -> dict[str, str]:
    """Headers for page scraping requests."""
    return {
        "User-Agent": random.choice(_USER_AGENTS),
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    }


def download_headers() -> dict[str, str]:
    """Headers for poster downloads — Referer satisfies the origin check."""
    return {
        "User-Agent": random.choice(_USER_AGENTS),
        "Referer": BASE_URL,
    }


def backoff_seconds(attempt: int) -> int:
    """Seconds to wait before retrying, capped at the final backoff value."""
    return RETRY_BACKOFF[min(attempt, len(RETRY_BACKOFF) - 1)]
