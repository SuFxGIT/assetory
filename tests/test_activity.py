from src.assetmon import activity


def test_record_and_read_newest_first(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "ACTIVITY_FILE", str(tmp_path / "a.jsonl"))
    first = activity.record("folders", "Created 2 empty asset folders", ["Movies/A (2000)", "Movies/B"])
    second = activity.record("poster", "Saved poster.jpg from ThePosterDB", ["Movies/A (2000)/poster.jpg"])
    got = activity.read()
    assert [e["summary"] for e in got] == [second["summary"], first["summary"]]
    assert got[1]["items"] == ["Movies/A (2000)", "Movies/B"] and got[1]["count"] == 2
    assert [e["kind"] for e in activity.read(kind="folders")] == ["folders"]
    assert activity.read(since=first["ts"]) in ([], [got[0]])   # same-second entries are not "newer"
    assert activity.latest_ts() == second["ts"]


def test_trim_keeps_the_newest(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "ACTIVITY_FILE", str(tmp_path / "a.jsonl"))
    monkeypatch.setattr(activity, "MAX_ENTRIES", 5)
    for i in range(12):
        activity.record("sync", f"entry {i}")
    activity._trim()
    assert [e["summary"] for e in activity.read()] == [f"entry {i}" for i in range(11, 6, -1)]


def test_unwritable_log_never_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(activity, "ACTIVITY_FILE", str(tmp_path / "nope" / "\x00bad"))
    activity.record("sync", "still fine")
