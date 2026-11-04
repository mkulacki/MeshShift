"""Run a long mesh operation in a child process.

Most of a mesh edit is NumPy, but enough of it holds the GIL (and the
Python glue between the array calls) that a thread would make the UI
stutter. A spawned process doesn't, and cancelling is a clean kill. The function must be importable at module level and accept a
``progress(fraction, message)`` keyword; its return value is pickled back.

Starting a process and importing NumPy, SciPy and trimesh takes most of a
second, longer than a small edit itself. So a finished worker is kept as a
**warm spare** for the next job (``prewarm`` starts one ahead of time). A
cancelled job's worker is killed, and a failed job's worker is retired, so a
job never inherits a broken process.
"""

from __future__ import annotations

import importlib
import multiprocessing
import os
import threading
import time
import traceback
from typing import Any, Callable

from .progress import ProgressCallback

PROGRESS_INTERVAL_S = 0.05
# Imported by a worker before it waits for jobs.
WARM_MODULES = (f"{__package__}.mesh.jobs",)


class JobCancelled(Exception):
    pass


class JobFailed(Exception):
    def __init__(self, message: str, details: str = ""):
        super().__init__(message)
        self.details = details


def _worker_main(conn) -> None:
    # Native libraries may print to stdout; keep the parent's console clean.
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
    except OSError:
        pass
    for module in WARM_MODULES:
        try:
            importlib.import_module(module)
        except Exception:  # the job will report it
            pass
    while True:
        try:
            module, name, kwargs = conn.recv()
        except (EOFError, OSError):
            return  # the parent is gone or retired this worker
        _run_job(conn, module, name, kwargs)


def _run_job(conn, module: str, name: str, kwargs: dict) -> None:
    last = 0.0

    def progress(fraction: float, message: str) -> None:
        nonlocal last
        now = time.monotonic()
        if now - last >= PROGRESS_INTERVAL_S or fraction >= 1.0:
            last = now
            conn.send(("progress", float(fraction), str(message)))

    try:
        func = getattr(importlib.import_module(module), name)
        result = func(progress=progress, **kwargs)
    except BaseException as exc:  # report everything, including MemoryError
        conn.send(("error", str(exc) or type(exc).__name__, traceback.format_exc()))
    else:
        conn.send(("done", result))


class _Worker:
    """A spawned process that runs jobs sent over its pipe, one at a time."""

    def __init__(self):
        ctx = multiprocessing.get_context("spawn")
        self.conn, child = ctx.Pipe(duplex=True)
        self.process = ctx.Process(target=_worker_main, args=(child,), daemon=True)
        self.process.start()
        child.close()

    def alive(self) -> bool:
        return self.process.is_alive()

    def kill(self) -> None:
        if self.process.is_alive():
            self.process.kill()
        self.process.join(5)
        self.conn.close()

    def retire(self) -> None:
        """Let it exit on its own (closing the pipe ends its loop)."""
        self.conn.close()
        self.process.join(5)
        if self.process.is_alive():
            self.process.kill()
            self.process.join()


_spare: _Worker | None = None
_spare_lock = threading.Lock()


def prewarm() -> None:
    """Start a warm spare worker now, so the next job doesn't wait for it."""
    global _spare
    with _spare_lock:
        if _spare is None or not _spare.alive():
            _spare = _Worker()


def _take_worker() -> _Worker:
    global _spare
    with _spare_lock:
        worker, _spare = _spare, None
    if worker is not None and worker.alive():
        return worker
    return _Worker()


def _give_back(worker: _Worker) -> None:
    global _spare
    with _spare_lock:
        if _spare is None and worker.alive():
            _spare, worker = worker, None
    if worker is not None:  # one spare is enough
        worker.retire()


def shutdown_workers() -> None:
    """Stop the spare worker (application exit)."""
    global _spare
    with _spare_lock:
        worker, _spare = _spare, None
    if worker is not None:
        worker.retire()


class ProcessJob:
    """``run()`` blocks (call it from a worker thread); ``cancel()`` may be
    called from any thread."""

    def __init__(self, func: Callable[..., Any], **kwargs):
        self._target = (func.__module__, func.__qualname__)
        self._kwargs = kwargs
        self._worker: _Worker | None = None
        self._lock = threading.Lock()
        self._cancelled = False

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def run(self, on_progress: ProgressCallback | None = None) -> Any:
        with self._lock:
            if self._cancelled:
                raise JobCancelled()
        worker = _take_worker()
        with self._lock:
            if self._cancelled:
                _give_back(worker)
                raise JobCancelled()
            self._worker = worker
        healthy = False
        try:
            worker.conn.send((*self._target, self._kwargs))
            while True:
                try:
                    kind, *payload = worker.conn.recv()
                except (EOFError, OSError):
                    if self._cancelled:
                        raise JobCancelled() from None
                    worker.process.join(5)
                    raise JobFailed("The worker process stopped unexpectedly "
                                    f"(exit code {worker.process.exitcode})") from None
                if self._cancelled:
                    raise JobCancelled()
                if kind == "progress":
                    if on_progress is not None:
                        on_progress(*payload)
                elif kind == "done":
                    healthy = True
                    return payload[0]
                else:
                    raise JobFailed(*payload)
        finally:
            with self._lock:
                self._worker = None
            if healthy and not self._cancelled:
                _give_back(worker)
            else:
                worker.kill()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
            if self._worker is not None:
                self._worker.process.kill()
