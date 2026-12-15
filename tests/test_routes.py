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
    r = client.get("/tpdb/search?term=", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    r = client.get("/tpdb/search?term=", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers.get("HX-Redirect") == "/"


def test_bad_target_folder_refused():
    r = client.post("/tpdb/download", data={"poster_id": "1", "title": "x", "subfolder": "Movies",
                                       "folder_name": "../escape"})
    assert r.status_code == 400 and "Bad target folder" in r.text


def test_old_urls_redirect_to_theposterdb():
    r = client.get("/title/401216?term=Fallout&section=shows", follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["location"] == "/tpdb/title/401216?term=Fallout&section=shows"


def test_providers_listed_in_health():
    assert "tpdb" in client.get("/healthz").json()["sources"]


def test_unknown_page_gets_a_page_and_the_api_gets_json():
    r = client.get("/no-such-page", headers={"Accept": "text/html"})
    assert r.status_code == 404 and "Page not found" in r.text and 'href="/"' in r.text
    r = client.get("/no-such-page", headers={"Accept": "application/json"})
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}
    r = client.get("/assets/api/no-such-thing", headers={"Accept": "text/html"})
    assert r.status_code == 404 and "Page not found" not in r.text


def test_asset_folder_cannot_be_moved_from_the_web():
    """Saves always go to the container mount, so Libraries and Cleanup must
    not be pointed somewhere else through the settings API."""
    before = client.get("/assets/api/settings").json()["values"]["assets_dir"]
    r = client.put("/assets/api/settings", json={"assets_dir": "/etc"})
    assert r.status_code == 200 and r.json()["values"]["assets_dir"] == before
