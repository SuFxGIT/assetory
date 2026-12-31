"""Progress jobs for the UI's progress bar."""
import pytest

from src import progress


def test_track_lists_and_always_finishes():
    with progress.track("Saving 3 posters from a set", total=3) as job:
        progress.update(job, step="Alien (1979)")
        progress.advance(job)
        (j,) = [j for j in progress.active() if j["id"] == job]
        assert (j["label"], j["done"], j["total"], j["step"]) == \
            ("Saving 3 posters from a set", 1, 3, "Alien (1979)")
    assert all(j["id"] != job for j in progress.active())

    with pytest.raises(RuntimeError):
        with progress.track("Fails") as job2:
            raise RuntimeError
    assert all(j["id"] != job2 for j in progress.active())


def test_progress_route(monkeypatch):
    from fastapi.testclient import TestClient
    from src.app import app
    job = progress.start("Syncing with Plex", step="Reading Movies")
    try:
        jobs = TestClient(app).get("/progress").json()["jobs"]
        assert any(j["label"] == "Syncing with Plex" and j["step"] == "Reading Movies" for j in jobs)
    finally:
        progress.finish(job)
