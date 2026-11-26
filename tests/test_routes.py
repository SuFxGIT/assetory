import os
import tempfile

os.environ.setdefault("ASSETMON_CONFIG_DIR", tempfile.mkdtemp())
os.environ.setdefault("CONFIG_PATH", os.path.join(tempfile.mkdtemp(), "config.yml"))

from fastapi.testclient import TestClient  # noqa: E402

from src.app import app  # noqa: E402

client = TestClient(app)


def test_cross_site_post_refused():
    r = client.post("/folders", data={"name": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_foreign_origin_post_refused():
    r = client.post("/folders", data={"name": "x"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_cross_site_sync_refused():
    r = client.post("/assets/api/sync", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403


def test_empty_search_goes_home():
    r = client.get("/search?term=", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    r = client.get("/search?term=", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers.get("HX-Redirect") == "/"


def test_bad_target_folder_refused():
    r = client.post("/download", data={"poster_id": "1", "title": "x", "subfolder": "Movies",
                                       "folder_name": "../escape"})
    assert r.status_code == 400 and "Bad target folder" in r.text
