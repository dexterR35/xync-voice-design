"""Bounded FIFO for one studio server. Jobs and cancellation belong to a browser."""
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from fastapi import HTTPException


class Cancelled(Exception):
    pass


@dataclass
class Job:
    owner: str
    settings: object
    voice: dict
    directory: object
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "queued"
    phase: str = "Waiting for the studio"
    device: str | None = None
    started: float | None = None
    finished: float | None = None
    error: str | None = None
    error_code: int = 500
    take: dict | None = None
    progress: object = None
    stop: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)

    def check(self):
        if self.stop.is_set():
            raise Cancelled()

    def current_phase(self):
        progress = self.progress
        if progress and self.status == "running" and not self.stop.is_set():
            try:
                return progress.read_text(encoding="utf8")[:160].strip() or self.phase
            except (OSError, UnicodeError):
                pass
        return self.phase


class RenderQueue:
    def __init__(self, render):
        self.render = render
        self.changed = threading.Condition()
        self.jobs = {}
        self.pending = deque()
        self.active = None
        self.closing = False

    def start(self):
        self.closing = False
        self.worker = threading.Thread(target=self._run, name="studio-render", daemon=True)
        self.worker.start()

    def close(self):
        with self.changed:
            self.closing = True
            for key in list(self.pending):
                self.cancel(self.jobs[key])
            if self.active:
                self.active.stop.set()
            self.changed.notify_all()
        self.worker.join()

    def submit(self, job):
        with self.changed:
            if self.closing:
                raise HTTPException(503, "Studio is shutting down.")
            if len(self.pending) + bool(self.active) >= 16:
                raise HTTPException(429, "The render queue is full. Try again after a take finishes.")
            outstanding = [j for j in self.jobs.values() if not j.done.is_set()]
            if sum(j.owner == job.owner for j in outstanding) >= 2:
                raise HTTPException(429, "Finish or cancel one of your two pending takes first.")
            completed = sorted((j for j in self.jobs.values() if j.finished), key=lambda j: j.finished)
            for i, old in enumerate(completed):
                if len(completed) - i > 127 or time.time() - old.finished > 86400:
                    del self.jobs[old.id]
            self.jobs[job.id] = job
            self.pending.append(job.id)
            self.changed.notify()
            return job

    def owned(self, owner, key):
        with self.changed:
            job = self.jobs.get(key)
            if not job or job.owner != owner:
                raise HTTPException(404, "Job no longer available.")
            return job

    def snapshot(self, job):
        with self.changed:
            return dict(id=job.id, status=job.status, phase=job.current_phase(),
                        position=self.pending.index(job.id) + 1 if job.status == "queued" else 0,
                        device=job.device, started=job.started, error=job.error, take=job.take)

    def cancel(self, job):
        with self.changed:
            if job.status == "queued":
                self.pending.remove(job.id)
                self._finish(job, "cancelled", "Cancelled")
            elif job.status == "running":
                job.stop.set()
                job.phase = "Stopping generation"
            return self.snapshot(job)

    def publish(self, job, take, metadata, destination, register=None):
        with self.changed:
            job.check()
            metadata.replace(destination)
            if register:
                try:
                    register()
                except Exception:
                    destination.unlink(missing_ok=True)
                    raise
            job.take = take
            self._finish(job, "completed", "Take ready")

    @staticmethod
    def _finish(job, status, phase):
        job.status, job.phase, job.finished = status, phase, time.time()
        job.done.set()

    def prepared(self, job):
        with self.changed:
            job.check()
            self._finish(job, "completed", "Pack ready")

    def _run(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.pending or self.closing)
                if self.closing:
                    return
                job = self.active = self.jobs[self.pending.popleft()]
                job.status, job.started, job.phase = "running", time.time(), "Preparing render"
            try:
                self.render(job)
            except Exception as exc:
                with self.changed:
                    if isinstance(exc, Cancelled) or job.stop.is_set():
                        self._finish(job, "cancelled", "Cancelled")
                    else:
                        if isinstance(exc, HTTPException):
                            job.error, job.error_code = exc.detail, exc.status_code
                        else:
                            logging.exception("Render %s failed", job.id)
                            job.error = "Generation failed. See the studio host log."
                        self._finish(job, "failed", "Generation failed")
            finally:
                with self.changed:
                    self.active = None
