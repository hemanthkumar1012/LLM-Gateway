"""The record of a run: one line before every request and one after it.

The first line of the pair is on disk before the request leaves. So after a crash we know which
requests may have been billed, and they are never sent again only because their answer is missing.
"""
import fcntl
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
BASELINE = HERE / "baselines" / "simulation-v1.json"


def baseline(version):
    """One published simulation for each major version of the dataset."""
    return HERE / "baselines" / f"simulation-v{version.split('.')[0]}.json"


RUNS = HERE / "runs"  # raw runs stay out of git
FIXED = ("schema", "source", "dataset", "tasks", "models", "seed", "thinking")  # a run is continued only if these agree


class Mismatch(ValueError):
    pass


def _commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def header(data, tasks, models, source, seed):
    return {"schema": 1, "source": source, "seed": seed,
            "dataset": {"name": data.about["name"], "version": data.about["version"], "sha256": data.digest},
            "tasks": hashlib.sha256("\n".join(t.id for t in tasks).encode()).hexdigest(),
            "models": [{"id": m.id, "input_per_m": m.input_per_m, "output_per_m": m.output_per_m} for m in models],
            "commit": _commit(), "python": platform.python_version()}


class Log:
    def __init__(self, head, file=None):
        self.header, self.file = head, file
        self.cells = {}  # (task, target) -> the last thing we know
        self.open_holds = set()
        self.requests = self.committed_micro = 0

    @classmethod
    def open(cls, path, head):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        file = open(path, "a+b")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            file.close()
            raise Mismatch(f"{path} is already in use by another run") from None
        try:
            if not path.stat().st_size:
                log = cls(head, file)
                log._write(head)
                return log
            log, good_bytes = cls._replay(path)
            for name in FIXED:
                if log.header.get(name) != head.get(name):
                    raise Mismatch(f"this run was started with another value for {name}; use a new file")
            file.truncate(good_bytes)  # half a line, from a crash
            log.file = file
            return log
        except BaseException:
            file.close()
            raise

    @classmethod
    def _replay(cls, path):
        raw = Path(path).read_bytes()
        whole = raw[:raw.rfind(b"\n") + 1]
        try:
            head, *events = [json.loads(line) for line in whole.splitlines()]
        except ValueError as e:
            raise Mismatch(f"{path} is damaged") from e
        log = cls(head)
        for event in events:
            log._apply(event)
        return log, len(whole)

    def _apply(self, event):
        key = event["task"], event["target"]
        if event["event"] == "sent":
            if key in self.open_holds or self.cells.get(key, {}).get("outcome") not in (None, *UNBILLED):
                raise Mismatch(f"{key} was sent twice")
            self.requests += 1
            self.open_holds.add(key)
            self.committed_micro += event["held_micro"]
            # Until the result is written, this is all we know. After a crash it stays like this.
            self.cells[key] = {**event, "outcome": "lost", "cost_micro": None, "ms": None, "text": ""}
            return
        if key not in self.open_holds:
            raise Mismatch(f"the result of {key} was written twice")
        self.open_holds.remove(key)
        held = self.cells[key]["held_micro"]
        if event["cost_micro"] is not None:
            self.committed_micro += event["cost_micro"] - held
        self.cells[key] = {**event, "held_micro": held}

    def _write(self, event):
        self.file.write(json.dumps(event, ensure_ascii=False).encode() + b"\n")
        self.file.flush()
        os.fsync(self.file.fileno())

    def add(self, event):
        self._apply(event)
        self._write(event)

    def close(self):
        self.file.close()


UNBILLED = ("rate_limited", "auth", "bad_request", "refused_request", "http_404")  # the provider said no before any work


def read(path) -> Log:
    return Log._replay(path)[0]
