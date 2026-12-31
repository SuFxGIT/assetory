"""Long-running work in progress (Plex syncs, set saves, rescans), for the UI's progress bar.

In memory only: a job lives from start() to finish(), and the page polls
GET /progress to draw a bar per job. ``total`` 0 means "size unknown yet",
which the page draws as an indeterminate bar.
"""

import itertools
import threading
import time

_lock = threading.Lock()
_jobs = {}
_ids = itertools.count(1)


def start(label, total=0, step=""):
    with _lock:
        job_id = str(next(_ids))
        _jobs[job_id] = {"id": job_id, "label": label, "step": step,
                         "done": 0, "total": int(total), "started": time.time()}
        return job_id


def update(job_id, done=None, total=None, step=None, label=None):
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return
        if total is not None:
            job["total"] = int(total)
        if done is not None:
            job["done"] = int(done)
        if step is not None:
            job["step"] = step
        if label is not None:
            job["label"] = label


def advance(job_id, n=1):
    with _lock:
        job = _jobs.get(job_id)
        if job:
            job["done"] += n


def finish(job_id):
    with _lock:
        _jobs.pop(job_id, None)


def active():
    with _lock:
        return [dict(j) for j in sorted(_jobs.values(), key=lambda j: j["started"])]


class track:
    """``with track("Saving…", total) as job:`` — always finishes, even on errors."""

    def __init__(self, label, total=0, step=""):
        self.label, self.total, self.step = label, total, step
        self.id = None

    def __enter__(self):
        self.id = start(self.label, self.total, self.step)
        return self.id

    def __exit__(self, *exc):
        finish(self.id)
        return False
