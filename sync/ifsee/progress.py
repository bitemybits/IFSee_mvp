"""In-memory, per-stage progress. No database writes or dependence on the browser."""
from __future__ import annotations

import json
from threading import Lock
from time import monotonic


class Job:
    """One producer (the worker thread), any number of HTTP readers."""

    def __init__(self, name, capture_seconds=0):
        self.name = name
        self.capture = capture_seconds
        self.start = self.changed = self.updated = monotonic()
        self.lock = Lock()
        self.history = []
        self.stage = self.phase = ""
        self.done = 0
        self.total = self.detail = None

    def _entry(self, now):
        return dict(stage=self.stage, phase=self.phase, done=self.done, total=self.total,
                    seconds=round(now-self.changed, 3))

    def report(self, stage, phase, done=0, total=None, detail=None):
        now = monotonic()
        with self.lock:
            if stage != self.stage:
                if self.stage:
                    self.history.append(self._entry(now))
                self.stage, self.changed = stage, now
            self.phase, self.done = phase, done
            self.total = total if total is not None and total >= done else None
            self.detail, self.updated = detail, now

    def before(self, done, row):
        # Do not lock or format strings for every element of a large model.
        if done and monotonic()-self.updated < .35:
            return
        detail = " · ".join(str(row.get(k) or "")[:96] for k in ("ifcClass", "name"))
        self.report(self.stage, self.phase, done, self.total, detail.strip(" ·"))

    def finish_pass(self, count):
        self.report(self.stage, self.phase, count, count)

    def child_message(self, line):
        """Only accept messages from the dedicated child stream. Ignore native diagnostics."""
        if not line.startswith(b"IFSEE ") or len(line) > 8192:
            return False
        try:
            msg = json.loads(line[6:])
            stage, phase = msg["stage"], msg["phase"]
            done, total, detail = msg["done"], msg["total"], msg.get("detail")
        except (TypeError, KeyError, ValueError, RecursionError):
            return False
        if not (isinstance(stage, str) and stage and isinstance(phase, str) and phase
                and type(done) is int and done >= 0
                and (total is None or type(total) is int and total >= done)
                and (detail is None or isinstance(detail, str))):
            return False
        self.report(stage, phase, done, total, detail)
        return True

    def snapshot(self):
        with self.lock:
            now = monotonic()
            return dict(name=self.name, stage=self.stage, phase=self.phase, done=self.done,
                        total=self.total, remaining=None if self.total is None else self.total-self.done,
                        detail=self.detail, captureSeconds=self.capture,
                        elapsed=round(now-self.start+self.capture, 3),
                        stageSeconds=round(now-self.changed, 3), idleSeconds=round(now-self.updated, 3))

    def timings(self):
        with self.lock:
            return [*self.history, self._entry(monotonic())]
