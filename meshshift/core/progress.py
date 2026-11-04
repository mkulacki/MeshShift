"""Progress reporting for long conversion steps."""

from __future__ import annotations

from typing import Callable

ProgressCallback = Callable[[float, str], None]


class Progress:
    """Maps a step's own 0..1 progress into a slice of the overall range.

    The callback may raise (e.g. to cancel); the exception propagates out of
    the step that reported.
    """

    def __init__(self, callback: ProgressCallback | None = None,
                 start: float = 0.0, end: float = 1.0):
        self.callback = callback
        self.start = start
        self.end = end

    def __call__(self, fraction: float, message: str) -> None:
        if self.callback is not None:
            fraction = min(max(fraction, 0.0), 1.0)
            self.callback(self.start + (self.end - self.start) * fraction, message)

    def sub(self, start: float, end: float) -> Progress:
        """Progress for a sub-step covering ``start..end`` of this one."""
        span = self.end - self.start
        return Progress(self.callback, self.start + span * start, self.start + span * end)
