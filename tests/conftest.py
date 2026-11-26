from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def search_html() -> str:
    return (FIXTURES / "search_shows_fallout.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def poster_html() -> str:
    return (FIXTURES / "poster_page_fallout.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def set_html() -> str:
    return (FIXTURES / "set_page_fallout.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def collection_set_html() -> str:
    """A collection set: collection artwork plus nine individual films."""
    return (FIXTURES / "set_page_starwars.html").read_text(encoding="utf-8")
